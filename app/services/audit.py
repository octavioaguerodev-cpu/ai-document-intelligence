"""Audit trail helpers.

Audit rows never store document content, secrets or full model output.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db import utcnow
from app.enums import AuditEventType
from app.models import AuditEvent

_SENSITIVE_KEYS = {"token", "password", "secret", "api_key", "authorization"}


def _scrub(details: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in details.items():
        if key.lower() in _SENSITIVE_KEYS:
            continue
        if isinstance(value, str) and len(value) > 400:
            value = value[:400] + "..."
        clean[key] = value
    return clean


def record(
    session: Session,
    *,
    event_type: AuditEventType | str,
    document_id: str | None,
    actor: str,
    details: dict[str, Any] | None = None,
    trace_id: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        id=_new_id(),
        document_id=document_id,
        event_type=str(event_type),
        actor=actor,
        details=_scrub(details or {}),
        trace_id=trace_id,
        created_at=utcnow(),
    )
    session.add(event)
    return event


def _new_id() -> str:
    import uuid

    return uuid.uuid4().hex
