from __future__ import annotations

import uuid
from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.state import AppState


def get_state(request: Request) -> AppState:
    return request.app.state.ctx


def get_session(state: AppState = Depends(get_state)) -> Iterator[Session]:
    with state.db.session() as session:
        yield session


def get_reviewer(request: Request) -> str:
    state: AppState = request.app.state.ctx
    return state.settings.reviewer_name


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def trace_id(request: Request) -> str:
    existing = getattr(request.state, "trace_id", None)
    if existing:
        return existing
    generated = uuid.uuid4().hex
    request.state.trace_id = generated
    return generated
