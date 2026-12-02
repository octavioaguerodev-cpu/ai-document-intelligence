"""Background job entry point.

FastAPI's ``BackgroundTasks`` runs this in a worker thread after the response
is sent. Any unexpected exception is contained here: the document is marked
``failed`` instead of being left stuck in ``processing``.
"""

from __future__ import annotations

import logging
import uuid

from app.config import Settings
from app.db import Database, utcnow
from app.enums import DocumentStatus
from app.models import Document
from app.repository import get_document
from app.services import audit
from app.services.extraction import ExtractionPipeline
from app.services.llm.base import LLMProvider
from app.services.storage import LocalStorage

logger = logging.getLogger("app.jobs")


def process_document_job(
    *,
    db: Database,
    settings: Settings,
    storage: LocalStorage,
    provider: LLMProvider,
    document_id: str,
    trace_id: str | None = None,
    actor: str = "system",
) -> None:
    trace_id = trace_id or uuid.uuid4().hex
    try:
        with db.session() as session:
            document = get_document(session, document_id)
            if document is None:
                logger.warning("document %s vanished before processing", document_id)
                return
            pipeline = ExtractionPipeline(
                session=session, settings=settings, storage=storage, provider=provider
            )
            pipeline.process(document, actor=actor, trace_id=trace_id)
    except Exception:
        logger.exception("pipeline crashed for document %s", document_id)
        _mark_failed(db, document_id, trace_id)


def _mark_failed(db: Database, document_id: str, trace_id: str) -> None:
    try:
        with db.session() as session:
            document = get_document(session, document_id)
            if document is None:
                return
            if document.status in {DocumentStatus.APPROVED.value, DocumentStatus.REJECTED.value}:
                return
            document.status = DocumentStatus.FAILED.value
            document.error_code = "internal_error"
            document.error_message = "Unexpected error while processing the document."
            document.processed_at = utcnow()
            audit.record(
                session,
                event_type="extraction_failed",
                document_id=document.id,
                actor="system",
                details={"code": "internal_error"},
                trace_id=trace_id,
            )
    except Exception:
        logger.exception("could not mark document %s as failed", document_id)


__all__ = ["Document", "process_document_job"]
