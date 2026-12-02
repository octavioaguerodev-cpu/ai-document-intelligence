"""Persistence queries. No business rules live here."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.enums import DocumentStatus
from app.models import AuditEvent, Document, Extraction, Review
from app.services.validation import DuplicateMatch


def new_id() -> str:
    return uuid.uuid4().hex


def create_document(
    session: Session,
    *,
    original_filename: str,
    storage_key: str,
    sha256: str,
    mime_type: str,
    size_bytes: int,
) -> Document:
    document = Document(
        id=new_id(),
        original_filename=original_filename,
        storage_key=storage_key,
        sha256=sha256,
        mime_type=mime_type,
        size_bytes=size_bytes,
        status=DocumentStatus.UPLOADED.value,
    )
    session.add(document)
    session.flush()
    return document


def get_document(
    session: Session, document_id: str, *, include_deleted: bool = False
) -> Document | None:
    stmt = (
        select(Document)
        .options(selectinload(Document.extractions), selectinload(Document.review))
        .where(Document.id == document_id)
    )
    if not include_deleted:
        stmt = stmt.where(Document.deleted_at.is_(None))
    return session.scalars(stmt).first()


def get_document_by_sha(session: Session, sha256: str) -> Document | None:
    stmt = (
        select(Document)
        .options(selectinload(Document.extractions), selectinload(Document.review))
        .where(Document.sha256 == sha256, Document.deleted_at.is_(None))
    )
    return session.scalars(stmt).first()


def list_documents(
    session: Session,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Document]:
    stmt = (
        select(Document)
        .options(selectinload(Document.extractions), selectinload(Document.review))
        .where(Document.deleted_at.is_(None))
        .order_by(Document.uploaded_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if status:
        stmt = stmt.where(Document.status == status)
    return list(session.scalars(stmt).unique())


def count_documents(session: Session, *, status: str | None = None) -> int:
    stmt = select(func.count(Document.id)).where(Document.deleted_at.is_(None))
    if status:
        stmt = stmt.where(Document.status == status)
    return int(session.scalar(stmt) or 0)


def status_counts(session: Session) -> dict[str, int]:
    stmt = (
        select(Document.status, func.count(Document.id))
        .where(Document.deleted_at.is_(None))
        .group_by(Document.status)
    )
    counts = {status.value: 0 for status in DocumentStatus}
    for status, total in session.execute(stmt):
        counts[str(status)] = int(total)
    return counts


def next_attempt_no(session: Session, document_id: str) -> int:
    stmt = select(func.coalesce(func.max(Extraction.attempt_no), 0)).where(
        Extraction.document_id == document_id
    )
    return int(session.scalar(stmt) or 0) + 1


def deactivate_extractions(session: Session, document_id: str) -> None:
    for extraction in session.scalars(
        select(Extraction).where(Extraction.document_id == document_id, Extraction.is_active.is_(True))
    ):
        extraction.is_active = False


def add_extraction(session: Session, extraction: Extraction) -> Extraction:
    session.add(extraction)
    session.flush()
    return extraction


def get_active_extraction(session: Session, document_id: str) -> Extraction | None:
    stmt = select(Extraction).where(
        Extraction.document_id == document_id, Extraction.is_active.is_(True)
    )
    return session.scalars(stmt).first()


def upsert_review(
    session: Session,
    *,
    document_id: str,
    extraction_id: str | None,
    reviewer: str,
    review_status: str,
    corrected_data: dict[str, Any] | None = None,
    corrected_fields: list[str] | None = None,
    notes: str | None = None,
    reviewed_at: datetime | None = None,
) -> Review:
    review = session.scalars(select(Review).where(Review.document_id == document_id)).first()
    if review is None:
        review = Review(
            id=new_id(),
            document_id=document_id,
            extraction_id=extraction_id,
            reviewer=reviewer,
            review_status=review_status,
        )
        session.add(review)
    review.extraction_id = extraction_id or review.extraction_id
    review.reviewer = reviewer
    review.review_status = review_status
    review.corrected_data = corrected_data
    review.corrected_fields = corrected_fields or []
    review.notes = notes
    if reviewed_at is not None:
        review.reviewed_at = reviewed_at
    session.flush()
    return review


def audit_events(session: Session, document_id: str, *, limit: int = 100) -> list[AuditEvent]:
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.document_id == document_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
    )
    return list(session.scalars(stmt))


def _normalize_key(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"[\s\-_.]", "", value).casefold()


def find_duplicate(
    session: Session,
    *,
    document_id: str,
    supplier_name: str | None,
    supplier_tax_id: str | None,
    invoice_number: str | None,
) -> DuplicateMatch | None:
    """Look for the same invoice in any non-rejected document.

    JSON path queries are dialect-specific, so this scans active extractions in
    Python. Fine for MVP volumes; documented as a scaling limit.
    """
    number_key = _normalize_key(invoice_number)
    if not number_key:
        return None
    name_key = _normalize_key(supplier_name)
    tax_key = _normalize_key(supplier_tax_id)

    stmt = (
        select(Extraction.document_id, Extraction.normalized_data)
        .join(Document, Document.id == Extraction.document_id)
        .where(
            Extraction.is_active.is_(True),
            Extraction.document_id != document_id,
            Document.deleted_at.is_(None),
            Document.status != DocumentStatus.REJECTED.value,
        )
        .limit(2000)
    )
    for other_id, data in session.execute(stmt):
        if not data:
            continue
        if _normalize_key(data.get("invoice_number")) != number_key:
            continue
        same_supplier = bool(name_key) and _normalize_key(data.get("supplier_name")) == name_key
        same_tax_id = bool(tax_key) and _normalize_key(data.get("supplier_tax_id")) == tax_key
        if same_supplier or same_tax_id:
            return DuplicateMatch(
                document_id=str(other_id),
                invoice_number=data.get("invoice_number"),
                supplier_name=data.get("supplier_name"),
            )
    return None
