"""Export approved records.

Only ``approved`` documents leave the system, and only with the human-corrected
values when they exist. CSV cells are escaped against formula injection because
spreadsheet software executes cells starting with ``=``, ``+``, ``-`` or ``@``.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import utcnow
from app.domain import Invoice
from app.enums import DocumentStatus
from app.models import Document
from app.services.normalization import canonical_amount

COLUMNS = (
    "document_id",
    "original_filename",
    "supplier_name",
    "supplier_tax_id",
    "invoice_number",
    "invoice_type",
    "issue_date",
    "due_date",
    "currency",
    "net_amount",
    "tax_total",
    "discount_total",
    "total_amount",
    "line_items",
    "reviewer",
    "reviewed_at",
    "approved_at",
    "extraction_id",
    "provider",
    "model",
    "prompt_version",
    "corrected_fields",
)

_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    if text.startswith(_DANGEROUS_PREFIXES):
        return "'" + text
    return text


def approved_rows(session: Session) -> list[dict[str, Any]]:
    stmt = (
        select(Document)
        .options(selectinload(Document.extractions), selectinload(Document.review))
        .where(
            Document.status == DocumentStatus.APPROVED.value,
            Document.deleted_at.is_(None),
        )
        .order_by(Document.decided_at.asc())
    )
    rows: list[dict[str, Any]] = []
    for document in session.scalars(stmt).unique():
        extraction = document.active_extraction
        review = document.review
        payload = (review.corrected_data if review and review.corrected_data else None) or (
            extraction.normalized_data if extraction else None
        )
        if not payload:
            continue
        invoice = Invoice.model_validate(payload)
        rows.append(
            {
                "document_id": document.id,
                "original_filename": document.original_filename,
                "supplier_name": invoice.supplier_name,
                "supplier_tax_id": invoice.supplier_tax_id,
                "invoice_number": invoice.invoice_number,
                "invoice_type": invoice.invoice_type,
                "issue_date": invoice.issue_date.isoformat() if invoice.issue_date else None,
                "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
                "currency": invoice.currency,
                "net_amount": canonical_amount(invoice.net_amount),
                "tax_total": canonical_amount(invoice.tax_total),
                "discount_total": canonical_amount(invoice.discount_total),
                "total_amount": canonical_amount(invoice.total_amount),
                "line_items": len(invoice.line_items),
                "reviewer": review.reviewer if review else None,
                "reviewed_at": review.reviewed_at.isoformat() if review and review.reviewed_at else None,
                "approved_at": document.decided_at.isoformat() if document.decided_at else None,
                "extraction_id": extraction.id if extraction else None,
                "provider": extraction.provider if extraction else None,
                "model": extraction.model if extraction else None,
                "prompt_version": extraction.prompt_version if extraction else None,
                "corrected_fields": ",".join(review.corrected_fields or []) if review else "",
            }
        )
    return rows


def to_csv(rows: list[dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({column: _safe_cell(row.get(column)) for column in COLUMNS})
    return buffer.getvalue()


def to_json(rows: list[dict[str, Any]], *, exported_at: datetime | None = None) -> str:
    payload = {
        "exported_at": (exported_at or utcnow()).isoformat() + "Z",
        "count": len(rows),
        "records": [{column: row.get(column) for column in COLUMNS} for row in rows],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
