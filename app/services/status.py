"""Status transitions for ``documents.status``.

Keeping the graph in one place makes illegal states impossible to reach by
accident and gives the UI a single source for "what can I do now?".
"""

from __future__ import annotations

from datetime import datetime

from app.db import utcnow
from app.enums import DocumentStatus
from app.models import Document

ALLOWED_TRANSITIONS: dict[DocumentStatus, frozenset[DocumentStatus]] = {
    DocumentStatus.UPLOADED: frozenset({DocumentStatus.PROCESSING, DocumentStatus.FAILED}),
    DocumentStatus.PROCESSING: frozenset({DocumentStatus.NEEDS_REVIEW, DocumentStatus.FAILED}),
    DocumentStatus.NEEDS_REVIEW: frozenset(
        {DocumentStatus.APPROVED, DocumentStatus.REJECTED, DocumentStatus.PROCESSING}
    ),
    DocumentStatus.FAILED: frozenset({DocumentStatus.PROCESSING, DocumentStatus.REJECTED}),
    DocumentStatus.APPROVED: frozenset(),
    DocumentStatus.REJECTED: frozenset({DocumentStatus.PROCESSING}),
}

TERMINAL_STATUSES = frozenset({DocumentStatus.APPROVED})
DECIDED_STATUSES = frozenset({DocumentStatus.APPROVED, DocumentStatus.REJECTED})


class InvalidTransition(Exception):
    def __init__(self, current: str, target: str) -> None:
        super().__init__(f"Cannot transition from {current!r} to {target!r}")
        self.current = current
        self.target = target


def transition(document: Document, target: DocumentStatus, *, now: datetime | None = None) -> None:
    current = DocumentStatus(document.status)
    if target == current:
        raise InvalidTransition(current.value, target.value)
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransition(current.value, target.value)

    timestamp = now or utcnow()
    document.status = target.value
    document.updated_at = timestamp
    if target is DocumentStatus.PROCESSING:
        document.processing_started_at = timestamp
        document.error_code = None
        document.error_message = None
    if target in DECIDED_STATUSES:
        document.decided_at = timestamp
        document.processed_at = document.processed_at or timestamp
    if target is DocumentStatus.NEEDS_REVIEW:
        document.processed_at = timestamp


def available_actions(document: Document) -> dict[str, bool]:
    status = DocumentStatus(document.status)
    return {
        "can_retry": status in {DocumentStatus.NEEDS_REVIEW, DocumentStatus.FAILED, DocumentStatus.REJECTED},
        "can_review": status is DocumentStatus.NEEDS_REVIEW,
        "can_approve": status is DocumentStatus.NEEDS_REVIEW,
        "can_reject": status in {DocumentStatus.NEEDS_REVIEW, DocumentStatus.FAILED},
        "is_terminal": status in TERMINAL_STATUSES,
    }
