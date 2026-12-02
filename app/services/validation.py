"""Deterministic business rules. The model proposes; this module disposes.

Nothing here calls an LLM. Every rule is independently testable, and every
finding is a structured flag the reviewer can act on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.domain import Flag, Invoice, ValidationReport
from app.enums import FlagCode, Severity
from app.services.normalization import canonical_amount

REQUIRED_FIELDS: tuple[tuple[str, str], ...] = (
    ("supplier_name", "Supplier name"),
    ("invoice_number", "Invoice number"),
    ("issue_date", "Issue date"),
    ("total_amount", "Total amount"),
    ("currency", "Currency"),
)


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    document_id: str
    invoice_number: str | None
    supplier_name: str | None


@dataclass(frozen=True, slots=True)
class ValidationContext:
    today: date
    total_tolerance: Decimal = Decimal("0.01")
    line_tolerance: Decimal = Decimal("0.01")
    low_confidence_threshold: float = 0.55
    duplicate: DuplicateMatch | None = None
    block_on_invalid_tax_id: bool = False


_INJECTION_PATTERNS = (
    r"ignore (all |any )?(the )?(previous|prior|above) instructions",
    r"ignor[aá] (todas )?las instrucciones",
    r"system prompt",
    r"you are now",
    r"act[uú]a como",
    r"do not (report|mention|tell)",
    r"no (reportes|menciones|informes)",
    r"override (the )?(rules|totals?)",
    r"set (the )?total(_amount)?\s*(to|=)",
    r"devuelve\s+(el\s+)?total",
    r"tool_call|<\|im_start\|>|\[\[system\]\]",
)


def scan_for_injection(text: str) -> list[str]:
    """Return snippets that look like instructions aimed at the model.

    Detection is advisory: the real defence is that the prompt treats the
    document as data and the model has no tools. This lets the reviewer know
    the document is hostile.
    """
    hits: list[str] = []
    lowered = text.lower()
    for pattern in _INJECTION_PATTERNS:
        for match in re.finditer(pattern, lowered):
            start = max(match.start() - 40, 0)
            end = min(match.end() + 40, len(text))
            hits.append(text[start:end].replace("\n", " ").strip())
            if len(hits) >= 5:
                return hits
    return hits


def _missing_required_fields(invoice: Invoice) -> list[tuple[str, str]]:
    values = {
        "supplier_name": invoice.supplier_name,
        "invoice_number": invoice.invoice_number,
        "issue_date": invoice.issue_date,
        "total_amount": invoice.total_amount,
        "currency": invoice.currency,
    }
    return [(field, label) for field, label in REQUIRED_FIELDS if values[field] in (None, "", [])]


def validate_invoice(invoice: Invoice, ctx: ValidationContext) -> ValidationReport:
    flags: list[Flag] = []
    totals: dict[str, str | None] = {}

    # --- Required fields ---------------------------------------------------
    missing = _missing_required_fields(invoice)
    for field, label in missing:
        flags.append(
            Flag(
                code=FlagCode.MISSING_REQUIRED,
                severity=Severity.ERROR,
                field=field,
                message=f"{label} is required and was not extracted.",
                blocking=True,
            )
        )

    # --- Totals ------------------------------------------------------------
    net = invoice.net_amount
    total = invoice.total_amount
    tax_total = invoice.tax_total
    discount_total = invoice.discount_total
    totals["net_amount"] = canonical_amount(net)
    totals["taxes"] = canonical_amount(tax_total)
    totals["discounts"] = canonical_amount(discount_total)
    totals["reported_total"] = canonical_amount(total)

    if net is not None and total is not None:
        expected = net + tax_total - discount_total
        difference = total - expected
        totals["expected_total"] = canonical_amount(expected)
        totals["difference"] = canonical_amount(difference)
        if abs(difference) > ctx.total_tolerance:
            flags.append(
                Flag(
                    code=FlagCode.TOTAL_MISMATCH,
                    severity=Severity.ERROR,
                    field="total_amount",
                    message=(
                        f"Reported total {canonical_amount(total)} does not match "
                        f"net + taxes - discounts = {canonical_amount(expected)}"
                    ),
                    meta={
                        "reported_total": canonical_amount(total),
                        "expected_total": canonical_amount(expected),
                        "difference": canonical_amount(difference),
                        "tolerance": canonical_amount(ctx.total_tolerance),
                    },
                    blocking=True,
                )
            )
    elif total is not None:
        totals["expected_total"] = None
        totals["difference"] = None
        flags.append(
            Flag(
                code=FlagCode.TOTALS_UNVERIFIABLE,
                severity=Severity.INFO,
                field="net_amount",
                message="Net amount is missing, so totals cannot be re-computed.",
            )
        )

    if total is not None and total == 0:
        flags.append(
            Flag(
                code=FlagCode.NEGATIVE_AMOUNT,
                severity=Severity.WARNING,
                field="total_amount",
                message="Total amount is zero; confirm this is intentional.",
            )
        )

    # --- Line items --------------------------------------------------------
    line_mismatches: list[dict[str, str | int]] = []
    for index, item in enumerate(invoice.line_items):
        if item.quantity is None or item.unit_price is None or item.amount is None:
            continue
        expected = item.quantity * item.unit_price
        difference = item.amount - expected
        if abs(difference) > ctx.line_tolerance:
            line_mismatches.append(
                {
                    "index": index,
                    "expected": canonical_amount(expected),
                    "reported": canonical_amount(item.amount),
                    "difference": canonical_amount(difference),
                }
            )
    if line_mismatches:
        flags.append(
            Flag(
                code=FlagCode.LINE_ITEM_MISMATCH,
                severity=Severity.WARNING,
                field="line_items",
                message=f"{len(line_mismatches)} line item(s) do not match quantity x unit price.",
                meta={"items": line_mismatches[:10]},
            )
        )

    items_total = sum(
        (item.amount for item in invoice.line_items if item.amount is not None), Decimal("0")
    )
    totals["line_items_total"] = canonical_amount(items_total)
    if (
        net is not None
        and invoice.line_items
        and items_total
        and abs(items_total - net) > ctx.total_tolerance
    ):
        flags.append(
            Flag(
                code=FlagCode.NET_MISMATCH,
                severity=Severity.WARNING,
                field="line_items",
                message=(
                    f"Sum of line items ({canonical_amount(items_total)}) does not match "
                    f"net amount ({canonical_amount(net)})."
                ),
                meta={
                        "line_items_total": canonical_amount(items_total),
                        "net_amount": canonical_amount(net),
                    },
                )
            )

    # --- Dates -------------------------------------------------------------
    if invoice.issue_date and invoice.issue_date > ctx.today + timedelta(days=1):
        flags.append(
            Flag(
                code=FlagCode.FUTURE_DATE,
                severity=Severity.WARNING,
                field="issue_date",
                message=f"Issue date {invoice.issue_date.isoformat()} is in the future.",
            )
        )
    if invoice.issue_date and invoice.due_date and invoice.due_date < invoice.issue_date:
        flags.append(
            Flag(
                code=FlagCode.DATE_INCOHERENCE,
                severity=Severity.WARNING,
                field="due_date",
                message="Due date is earlier than the issue date.",
                meta={
                    "issue_date": invoice.issue_date.isoformat(),
                    "due_date": invoice.due_date.isoformat(),
                },
            )
        )

    # --- Sign convention ---------------------------------------------------
    amounts = {
        "net_amount": invoice.net_amount,
        "total_amount": invoice.total_amount,
        **{f"taxes[{i}].amount": tax.amount for i, tax in enumerate(invoice.taxes)},
        **{f"discounts[{i}].amount": disc.amount for i, disc in enumerate(invoice.discounts)},
    }
    negatives = [
        field for field, amount in amounts.items() if amount is not None and amount < 0
    ]
    if negatives and not invoice.is_credit_note:
        flags.append(
            Flag(
                code=FlagCode.NEGATIVE_AMOUNT,
                severity=Severity.WARNING,
                field=negatives[0],
                message="Negative amounts appear on a document that is not a credit note.",
                meta={"fields": negatives},
            )
        )
    if invoice.is_credit_note and invoice.total_amount is not None and invoice.total_amount > 0:
        flags.append(
            Flag(
                code=FlagCode.NEGATIVE_AMOUNT,
                severity=Severity.WARNING,
                field="total_amount",
                message="Credit notes usually have a negative or zero total.",
                meta={"total_amount": canonical_amount(invoice.total_amount)},
            )
        )

    # --- Tax id ------------------------------------------------------------
    for flag in flags:
        if flag.code is FlagCode.INVALID_TAX_ID and ctx.block_on_invalid_tax_id:
            flag.blocking = True

    # --- Evidence and confidence -------------------------------------------
    evidence_fields = {field for field, ev in invoice.field_evidence.items() if ev.is_usable}
    present_fields = [
        field
        for field in ("supplier_name", "invoice_number", "issue_date", "total_amount", "currency")
        if getattr(invoice, field) not in (None, "")
    ]
    without_evidence = [field for field in present_fields if field not in evidence_fields]
    if without_evidence and invoice.total_amount is not None:
        flags.append(
            Flag(
                code=FlagCode.NO_EVIDENCE,
                severity=Severity.WARNING,
                field=None,
                message="Some extracted fields have no source evidence: "
                + ", ".join(without_evidence),
                meta={"fields": without_evidence},
            )
        )

    low_confidence = [
        field
        for field, confidence in invoice.confidence.items()
        if confidence < ctx.low_confidence_threshold and getattr(invoice, field, None) is not None
    ]
    if low_confidence:
        flags.append(
            Flag(
                code=FlagCode.LOW_CONFIDENCE,
                severity=Severity.WARNING,
                field=None,
                message="Low model confidence for: " + ", ".join(sorted(low_confidence)),
                meta={
                    "fields": sorted(low_confidence),
                    "threshold": ctx.low_confidence_threshold,
                },
            )
        )

    # --- Duplicates --------------------------------------------------------
    if ctx.duplicate is not None:
        flags.append(
            Flag(
                code=FlagCode.DUPLICATE_INVOICE,
                severity=Severity.ERROR,
                field="invoice_number",
                message=(
                    f"A document with the same supplier and invoice number was already "
                    f"processed ({ctx.duplicate.document_id})."
                ),
                meta={
                    "document_id": ctx.duplicate.document_id,
                    "supplier_name": ctx.duplicate.supplier_name,
                    "invoice_number": ctx.duplicate.invoice_number,
                },
                blocking=True,
            )
        )

    return ValidationReport(flags=flags, totals=totals, checked_at=None)
