from __future__ import annotations

from datetime import datetime

import pytest

from app.enums import DocumentStatus
from app.models import Document
from app.services.status import InvalidTransition, available_actions, transition


def test_document_lifecycle_happy_path():
    document = Document(id="d1", status=DocumentStatus.UPLOADED.value)
    transition(document, DocumentStatus.PROCESSING)
    assert document.processing_started_at is not None

    transition(document, DocumentStatus.NEEDS_REVIEW)
    assert document.processed_at is not None

    transition(document, DocumentStatus.APPROVED)
    assert document.status == "approved"
    assert document.decided_at is not None


def test_illegal_transitions_are_rejected():
    document = Document(id="d1", status=DocumentStatus.UPLOADED.value)
    with pytest.raises(InvalidTransition):
        transition(document, DocumentStatus.APPROVED)

    approved = Document(id="d2", status=DocumentStatus.APPROVED.value)
    with pytest.raises(InvalidTransition):
        transition(approved, DocumentStatus.PROCESSING)


def test_retry_paths_from_failed_and_rejected():
    failed = Document(id="d1", status=DocumentStatus.FAILED.value)
    transition(failed, DocumentStatus.PROCESSING)
    assert failed.error_code is None and failed.error_message is None

    rejected = Document(id="d2", status=DocumentStatus.REJECTED.value)
    transition(rejected, DocumentStatus.PROCESSING)
    assert rejected.status == "processing"


def test_same_status_is_not_a_transition():
    document = Document(id="d1", status=DocumentStatus.NEEDS_REVIEW.value)
    with pytest.raises(InvalidTransition):
        transition(document, DocumentStatus.NEEDS_REVIEW)


def test_transition_accepts_explicit_timestamp():
    moment = datetime(2025, 1, 1, 12, 0, 0)
    document = Document(id="d1", status=DocumentStatus.UPLOADED.value)
    transition(document, DocumentStatus.PROCESSING, now=moment)
    assert document.updated_at == moment
    assert document.processing_started_at == moment


def test_available_actions():
    needs_review = Document(id="d1", status=DocumentStatus.NEEDS_REVIEW.value)
    actions = available_actions(needs_review)
    assert actions["can_approve"] and actions["can_retry"] and actions["can_reject"]

    approved = Document(id="d2", status=DocumentStatus.APPROVED.value)
    actions = available_actions(approved)
    assert not actions["can_approve"] and actions["is_terminal"]
