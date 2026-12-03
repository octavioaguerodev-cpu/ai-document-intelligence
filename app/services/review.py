"""Human review: corrections, approval, rejection and retry.

Invariants enforced here, not in the UI:

* The extracted record is immutable once written; corrections live in ``reviews``.
* Nothing becomes ``approved`` without an explicit reviewer action.
* Approval re-runs the deterministic rules on the *corrected* data, so a human
  cannot accidentally approve a total that does not add up. They can force it,
  but only with a written reason, and the override is audited.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import utcnow
from app.domain import Flag, Invoice, ValidationReport
from app.enums import DocumentStatus, FlagCode, ReviewStatus, Severity
from app.models import Document, Review
from app.repository import find_duplicate, upsert_review
from app.services import audit
from app.services.extraction import ExtractionPipeline, PipelineOutcome
from app.services.normalization import (
    canonical_amount,
    canonical_quantity,
    clean_text,
    normalize_currency,
    normalize_invoice_number,
    normalize_invoice_type,
    normalize_tax_id,
    parse_amount,
    parse_date,
    parse_rate,
)
from app.services.status import InvalidTransition, transition
from app.services.validation import ValidationContext, validate_invoice


class ReviewError(Exception):
    """User-facing review failure (HTTP 409/422)."""


class ApprovalBlocked(ReviewError):
    def __init__(self, report: ValidationReport) -> None:
        super().__init__("Approval blocked by validation errors.")
        self.report = report


def effective_invoice(document: Document) -> Invoice | None:
    """Corrected data wins over the original extraction."""
    if document.review and document.review.corrected_data:
        return Invoice.model_validate(document.review.corrected_data)
    extraction = document.active_extraction
    if extraction and extraction.normalized_data:
        return Invoice.model_validate(extraction.normalized_data)
    return None


def _validation_context(
    session: Session, document: Document, settings: Settings, invoice: Invoice
) -> ValidationContext:
    return ValidationContext(
        today=date.today(),
        total_tolerance=settings.total_tolerance,
        line_tolerance=settings.line_tolerance,
        low_confidence_threshold=settings.low_confidence_threshold,
        duplicate=find_duplicate(
            session,
            document_id=document.id,
            supplier_name=invoice.supplier_name,
            supplier_tax_id=invoice.supplier_tax_id,
            invoice_number=invoice.invoice_number,
        ),
        block_on_invalid_tax_id=settings.block_on_invalid_tax_id,
    )


def revalidate(
    session: Session, document: Document, settings: Settings, invoice: Invoice
) -> ValidationReport:
    report = validate_invoice(invoice, _validation_context(session, document, settings, invoice))
    report.checked_at = utcnow()
    return report


def _coerce_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Accept partial corrections; keep only known keys."""
    allowed = {
        "supplier_name",
        "supplier_tax_id",
        "invoice_number",
        "invoice_type",
        "issue_date",
        "due_date",
        "currency",
        "net_amount",
        "taxes",
        "discounts",
        "total_amount",
        "line_items",
        "field_evidence",
        "confidence",
    }
    unknown = set(payload) - allowed
    if unknown:
        raise ReviewError(f"Unknown correction fields: {', '.join(sorted(unknown))}")
    return {key: value for key, value in payload.items() if key in allowed}


TEXT_FIELDS = {
    "supplier_name": lambda value: clean_text(value),
    "invoice_number": normalize_invoice_number,
    "invoice_type": normalize_invoice_type,
}
DATE_FIELDS = {"issue_date", "due_date"}
MONEY_FIELDS = {"net_amount", "total_amount"}


def _normalize_taxes(value: Any) -> list[dict[str, Any]]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ReviewError("'taxes' must be a list.")
    taxes: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ReviewError(f"taxes[{index}] must be an object.")
        rate_raw, amount_raw = item.get("rate"), item.get("amount")
        rate = parse_rate(rate_raw) if rate_raw not in (None, "") else None
        amount = parse_amount(amount_raw) if amount_raw not in (None, "") else None
        if rate_raw not in (None, "") and rate is None:
            raise ReviewError(f"taxes[{index}].rate is not a valid rate.")
        if amount_raw not in (None, "") and amount is None:
            raise ReviewError(f"taxes[{index}].amount is not a valid amount.")
        taxes.append(
            {
                "tax_type": clean_text(item.get("tax_type"), max_length=60),
                "rate": f"{rate:f}" if rate is not None else None,
                "amount": canonical_amount(amount),
            }
        )
    return taxes


def _normalize_discounts(value: Any) -> list[dict[str, Any]]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ReviewError("'discounts' must be a list.")
    discounts: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ReviewError(f"discounts[{index}] must be an object.")
        amount_raw = item.get("amount")
        amount = parse_amount(amount_raw) if amount_raw not in (None, "") else None
        if amount_raw not in (None, "") and amount is None:
            raise ReviewError(f"discounts[{index}].amount is not a valid amount.")
        discounts.append(
            {
                "description": clean_text(item.get("description"), max_length=120),
                "amount": canonical_amount(amount),
            }
        )
    return discounts


def _normalize_line_items(value: Any) -> list[dict[str, Any]]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ReviewError("'line_items' must be a list.")
    items: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ReviewError(f"line_items[{index}] must be an object.")
        description = clean_text(item.get("description"), max_length=200)
        quantity = parse_amount(item.get("quantity")) if item.get("quantity") not in (None, "") else None
        unit_price = (
            parse_amount(item.get("unit_price")) if item.get("unit_price") not in (None, "") else None
        )
        amount = parse_amount(item.get("amount")) if item.get("amount") not in (None, "") else None
        if not description and amount is None:
            continue
        items.append(
            {
                "description": description or f"Item {index + 1}",
                "quantity": canonical_quantity(quantity),
                "unit_price": canonical_amount(unit_price),
                "amount": canonical_amount(amount),
            }
        )
    return items


def _normalize_patch(patch: dict[str, Any]) -> dict[str, Any]:
    """Normalize human input so the API accepts ``36.300,00`` and ``12/03/2025``.

    The HTML form used to do this in the web layer. Moving it here keeps one
    implementation for every client (SPA, curl, integrations).
    """
    normalized: dict[str, Any] = {}
    for key, value in _coerce_payload(patch).items():
        if key in TEXT_FIELDS:
            normalized[key] = TEXT_FIELDS[key](value)
        elif key == "supplier_tax_id":
            normalized[key] = normalize_tax_id(value).value
        elif key == "currency":
            code, _recognized = normalize_currency(value)
            normalized[key] = code
        elif key in DATE_FIELDS:
            if value in (None, ""):
                normalized[key] = None
                continue
            parsed = parse_date(value)
            if parsed is None:
                raise ReviewError(f"{key} is not a valid date (use dd/mm/yyyy or yyyy-mm-dd).")
            normalized[key] = parsed.isoformat()
        elif key in MONEY_FIELDS:
            if value in (None, ""):
                normalized[key] = None
                continue
            amount = parse_amount(value)
            if amount is None:
                raise ReviewError(f"{key} is not a valid amount.")
            normalized[key] = canonical_amount(amount)
        elif key == "taxes":
            normalized[key] = _normalize_taxes(value)
        elif key == "discounts":
            normalized[key] = _normalize_discounts(value)
        elif key == "line_items":
            normalized[key] = _normalize_line_items(value)
        else:  # field_evidence, confidence
            normalized[key] = value
    return normalized


def _parse_invoice(payload: dict[str, Any]) -> Invoice:
    try:
        return Invoice.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {"msg": "invalid payload", "loc": ()}
        location = ".".join(str(part) for part in first.get("loc", ()))
        raise ReviewError(f"Invalid value at {location or '<root>'}: {first['msg']}") from None


def _flatten_diff(original: dict[str, Any], corrected: dict[str, Any]) -> list[str]:
    changed: list[str] = []
    for key, value in corrected.items():
        if key in {"field_evidence", "confidence"}:
            continue
        before = original.get(key)
        if isinstance(value, list) or isinstance(before, list):
            if (value or []) != (before or []):
                changed.append(key)
        elif ("" if value is None else value) != ("" if before is None else before):
            changed.append(key)
    return changed


def apply_corrections(
    session: Session,
    document: Document,
    *,
    settings: Settings,
    reviewer: str,
    payload: dict[str, Any],
    notes: str | None = None,
    trace_id: str | None = None,
) -> tuple[Review, Invoice, ValidationReport]:
    if document.status != DocumentStatus.NEEDS_REVIEW.value:
        raise ReviewError(f"Cannot edit a document in status {document.status!r}.")

    extraction = document.active_extraction
    base = dict(extraction.normalized_data or {}) if extraction else {}
    merged = {**base, **_normalize_patch(payload)}
    invoice = _parse_invoice(merged)

    corrected_data = Invoice.model_validate(invoice).to_record()
    corrected_fields = _flatten_diff(base, corrected_data)

    review = upsert_review(
        session,
        document_id=document.id,
        extraction_id=extraction.id if extraction else None,
        reviewer=reviewer,
        review_status=ReviewStatus.PENDING.value,
        corrected_data=corrected_data,
        corrected_fields=corrected_fields,
        notes=notes,
    )
    # Keep the in-session relationship in sync so a same-session approve sees
    # the corrections without an extra reload.
    document.review = review
    report = revalidate(session, document, settings, invoice)
    audit.record(
        session,
        event_type="review_saved",
        document_id=document.id,
        actor=reviewer,
        details={"changed_fields": corrected_fields, "errors": len(report.errors)},
        trace_id=trace_id,
    )
    session.flush()
    return review, invoice, report


def approve(
    session: Session,
    document: Document,
    *,
    settings: Settings,
    reviewer: str,
    force: bool = False,
    force_reason: str | None = None,
    notes: str | None = None,
    trace_id: str | None = None,
) -> tuple[Review, ValidationReport]:
    if document.status != DocumentStatus.NEEDS_REVIEW.value:
        raise ReviewError(f"Cannot approve a document in status {document.status!r}.")

    extraction = document.active_extraction
    invoice = effective_invoice(document)
    if invoice is None:
        raise ReviewError("There is no extracted data to approve.")

    report = revalidate(session, document, settings, invoice)
    blocked = report.blocking
    if blocked:
        if not force:
            raise ApprovalBlocked(report)
        if not force_reason or len(force_reason.strip()) < 10:
            raise ReviewError("A written reason (10+ characters) is required to force approval.")
        for flag in blocked:
            flag.blocking = False
            flag.meta = {**flag.meta, "overridden": True, "override_reason": force_reason[:200]}

    review = upsert_review(
        session,
        document_id=document.id,
        extraction_id=extraction.id if extraction else None,
        reviewer=reviewer,
        review_status=ReviewStatus.APPROVED.value,
        corrected_data=(document.review.corrected_data if document.review else None),
        corrected_fields=(document.review.corrected_fields if document.review else []),
        notes=notes or (document.review.notes if document.review else None),
        reviewed_at=utcnow(),
    )
    document.review = review
    try:
        transition(document, DocumentStatus.APPROVED)
    except InvalidTransition as exc:
        raise ReviewError(str(exc)) from exc
    document.error_code = None
    document.error_message = None

    if force and blocked:
        audit.record(
            session,
            event_type="forced_approval",
            document_id=document.id,
            actor=reviewer,
            details={
                "reason": force_reason,
                "overridden_flags": [flag.code.value for flag in blocked],
            },
            trace_id=trace_id,
        )
    audit.record(
        session,
        event_type="approved",
        document_id=document.id,
        actor=reviewer,
        details={
            "extraction_id": extraction.id if extraction else None,
            "corrected_fields": review.corrected_fields,
            "flags": len(report.flags),
        },
        trace_id=trace_id,
    )
    session.flush()
    return review, report


def reject(
    session: Session,
    document: Document,
    *,
    reviewer: str,
    reason: str,
    trace_id: str | None = None,
) -> Review:
    if document.status not in {
        DocumentStatus.NEEDS_REVIEW.value,
        DocumentStatus.FAILED.value,
    }:
        raise ReviewError(f"Cannot reject a document in status {document.status!r}.")
    if not reason or len(reason.strip()) < 4:
        raise ReviewError("A rejection reason is required.")

    extraction = document.active_extraction
    review = upsert_review(
        session,
        document_id=document.id,
        extraction_id=extraction.id if extraction else None,
        reviewer=reviewer,
        review_status=ReviewStatus.REJECTED.value,
        corrected_data=document.review.corrected_data if document.review else None,
        corrected_fields=document.review.corrected_fields if document.review else [],
        notes=reason,
        reviewed_at=utcnow(),
    )
    document.review = review
    try:
        transition(document, DocumentStatus.REJECTED)
    except InvalidTransition as exc:
        raise ReviewError(str(exc)) from exc
    audit.record(
        session,
        event_type="rejected",
        document_id=document.id,
        actor=reviewer,
        details={"reason": reason, "extraction_id": extraction.id if extraction else None},
        trace_id=trace_id,
    )
    session.flush()
    return review


def retry(
    session: Session,
    document: Document,
    *,
    pipeline: ExtractionPipeline,
    reviewer: str,
    trace_id: str | None = None,
) -> PipelineOutcome:
    if document.status not in {
        DocumentStatus.NEEDS_REVIEW.value,
        DocumentStatus.FAILED.value,
        DocumentStatus.REJECTED.value,
    }:
        raise ReviewError(f"Cannot retry a document in status {document.status!r}.")
    audit.record(
        session,
        event_type="retry_requested",
        document_id=document.id,
        actor=reviewer,
        details={"attempts_so_far": len(document.extractions)},
        trace_id=trace_id,
    )
    session.flush()
    return pipeline.process(document, actor=reviewer, trace_id=trace_id)


def annotate_missing_fields(report: ValidationReport) -> list[Flag]:
    """Convenience for the UI: required fields with no value."""
    return [
        flag
        for flag in report.flags
        if flag.code is FlagCode.MISSING_REQUIRED and flag.severity is Severity.ERROR
    ]
