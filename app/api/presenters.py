"""Serialization of ORM objects for the API and the web UI."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.config import Settings
from app.domain import Flag, Invoice
from app.models import Document
from app.repository import audit_events
from app.services.review import effective_invoice, revalidate
from app.services.security import build_signed_path
from app.services.status import available_actions


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat(timespec="seconds") + "Z"


PIPELINE_FLAG_CODES = frozenset(
    {"schema_invalid", "suspicious_content", "no_text_layer", "truncated_input", "provider_error"}
)


def _stored_flags(document: Document) -> list[dict[str, Any]]:
    extraction = document.active_extraction
    if not extraction or not extraction.validation_result:
        return []
    return list(extraction.validation_result.get("flags") or [])


def _count_severity(flags: list[dict[str, Any]], severity: str) -> int:
    return sum(1 for flag in flags if flag.get("severity") == severity)


def summary(document: Document) -> dict[str, Any]:
    extraction = document.active_extraction
    flags = _stored_flags(document)
    data: dict[str, Any] = {}
    if document.review and document.review.corrected_data:
        data = document.review.corrected_data
    elif extraction and extraction.normalized_data:
        data = extraction.normalized_data
    return {
        "id": document.id,
        "original_filename": document.original_filename,
        "status": document.status,
        "uploaded_at": _iso(document.uploaded_at),
        "page_count": document.page_count,
        "needs_ocr": document.needs_ocr,
        "supplier_name": data.get("supplier_name"),
        "invoice_number": data.get("invoice_number"),
        "total_amount": data.get("total_amount"),
        "currency": data.get("currency"),
        "errors": _count_severity(flags, "error"),
        "warnings": _count_severity(flags, "warning"),
        "error_code": document.error_code,
        "error_message": document.error_message,
    }


def _flag_dict(flag: Flag) -> dict[str, Any]:
    payload = flag.model_dump(mode="json")
    payload["blocking"] = flag.blocking
    return payload


def detail(
    session: Session, document: Document, settings: Settings, *, include_audit: bool = True
) -> dict[str, Any]:
    extraction = document.active_extraction
    invoice: Invoice | None = effective_invoice(document)
    stored = (extraction.validation_result if extraction else None) or {}
    corrected = bool(document.review and document.review.corrected_data)

    if corrected and invoice is not None:
        # Data changed by a human: re-run the deterministic rules on the new
        # values, but keep pipeline-level findings (schema, injection, OCR).
        report = revalidate(session, document, settings, invoice)
        flags = [_flag_dict(flag) for flag in report.flags]
        seen = {flag["code"] for flag in flags}
        for flag in stored.get("flags") or []:
            if flag.get("code") in PIPELINE_FLAG_CODES and flag.get("code") not in seen:
                flags.append(flag)
        validation: dict[str, Any] = {**report.to_record(), "flags": flags}
        errors = len(report.errors)
        warnings = len(report.warnings)
        approvable = report.is_approvable
    else:
        validation = stored
        stored_flags = stored.get("flags") or []
        errors = _count_severity(stored_flags, "error")
        warnings = _count_severity(stored_flags, "warning")
        approvable = not any(flag.get("blocking") for flag in stored_flags)

    data = invoice.to_record() if invoice else None
    page_links: dict[str, str] = {}
    if data:
        for field, evidence in (data.get("field_evidence") or {}).items():
            page = evidence.get("page")
            if not page:
                continue
            path = build_signed_path(
                settings.secret_key,
                document.id,
                f"pages/{page}.png",
                ttl_seconds=settings.signed_url_ttl_seconds,
            )
            page_links[field] = f"{path}&fields={quote(field)}"

    payload: dict[str, Any] = {
        **summary(document),
        "errors": errors,
        "warnings": warnings,
        "effective_data": data,
        "validation": validation,
        "actions": available_actions(document),
        "pdf_url": build_signed_path(
            settings.secret_key,
            document.id,
            "file",
            ttl_seconds=settings.signed_url_ttl_seconds,
        ),
        "page_links": page_links,
    }
    if extraction:
        payload["extraction"] = {
            "id": extraction.id,
            "attempt_no": extraction.attempt_no,
            "provider": extraction.provider,
            "model": extraction.model,
            "prompt_version": extraction.prompt_version,
            "schema_version": extraction.schema_version,
            "schema_valid": extraction.schema_valid,
            "data": extraction.normalized_data or {},
            "validation": extraction.validation_result or {},
            "latency_ms": extraction.latency_ms,
            "prompt_tokens": extraction.prompt_tokens,
            "completion_tokens": extraction.completion_tokens,
            "cost_usd": round(extraction.cost_micros / 1_000_000, 6),
            "attempts": extraction.attempts,
            "created_at": _iso(extraction.created_at),
        }
    else:
        payload["extraction"] = None

    if document.review:
        payload["review"] = {
            "reviewer": document.review.reviewer,
            "status": document.review.review_status,
            "corrected_data": document.review.corrected_data,
            "corrected_fields": document.review.corrected_fields or [],
            "notes": document.review.notes,
            "reviewed_at": _iso(document.review.reviewed_at),
        }
    else:
        payload["review"] = None

    if include_audit:
        payload["audit"] = [
            {
                "event_type": event.event_type,
                "actor": event.actor,
                "details": event.details,
                "created_at": _iso(event.created_at),
            }
            for event in audit_events(session, document.id)
        ]
    payload["approvable"] = approvable
    return payload
