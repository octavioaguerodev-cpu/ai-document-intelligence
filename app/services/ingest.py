"""Upload ingestion: validate, deduplicate, store.

Validation order matters: cheap checks first, then the parser. The declared
Content-Type is advisory; the magic bytes are authoritative.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Document
from app.repository import create_document, get_document_by_sha
from app.services import audit
from app.services.pdf import PdfError, inspect_pdf
from app.services.security import looks_like_pdf, sanitize_filename, sha256_hex
from app.services.storage import LocalStorage


class UploadRejected(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def ingest_upload(
    session: Session,
    *,
    filename: str | None,
    content_type: str | None,
    data: bytes,
    settings: Settings,
    storage: LocalStorage,
    actor: str,
    trace_id: str | None = None,
) -> tuple[Document, bool]:
    if not data:
        raise UploadRejected("empty_file", "The uploaded file is empty.", 400)

    if len(data) > settings.max_upload_bytes:
        raise UploadRejected(
            "file_too_large",
            f"The file exceeds the {settings.max_upload_bytes // (1024 * 1024)} MB limit.",
            413,
        )

    declared = (content_type or "").split(";")[0].strip().lower()
    if declared and declared not in settings.allowed_mime_types and declared != "application/octet-stream":
        raise UploadRejected("invalid_type", f"Unsupported content type: {declared}.", 415)
    if not looks_like_pdf(data):
        raise UploadRejected("invalid_type", "The uploaded file is not a PDF.", 415)

    # Fail fast on corrupt, encrypted, oversized or active-content PDFs.
    try:
        inspect_pdf(data, max_pages=settings.max_pages, min_text_chars=settings.min_text_chars)
    except PdfError as exc:
        raise UploadRejected(exc.code, exc.message, 422) from exc

    digest = sha256_hex(data)
    existing = get_document_by_sha(session, digest)
    if existing is not None:
        audit.record(
            session,
            event_type="duplicate_upload",
            document_id=existing.id,
            actor=actor,
            details={"sha256": digest},
            trace_id=trace_id,
        )
        session.flush()
        return existing, True

    _, storage_key = storage.save(data)
    document = create_document(
        session,
        original_filename=sanitize_filename(filename),
        storage_key=storage_key,
        sha256=digest,
        mime_type="application/pdf",
        size_bytes=len(data),
    )
    audit.record(
        session,
        event_type="uploaded",
        document_id=document.id,
        actor=actor,
        details={"size_bytes": len(data), "sha256": digest},
        trace_id=trace_id,
    )
    session.flush()
    return document, False
