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
    merged = {**base, **_coerce_payload(payload)}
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
