"""Seed a demo dataset on boot.

Free hosting plans usually have an ephemeral disk. Instead of paying for a
persistent volume, the app can recreate a few synthetic documents when the
database is empty (the same pattern as ``DEMO_DATA=1`` in chat-commerce-ai).
"""

from __future__ import annotations

import random

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Document
from app.services.extraction import ExtractionPipeline
from app.services.ingest import ingest_upload
from app.services.llm.base import LLMProvider
from app.services.storage import LocalStorage

DEMO_VARIANTS = (
    "classic_iva21",
    "inconsistent",
    "no_text",
    "credit",
    "pipe",
    "missing_total",
    "usd",
    "receipt",
)


def seed_demo(
    session: Session,
    *,
    settings: Settings,
    storage: LocalStorage,
    provider: LLMProvider,
    count: int = 4,
    actor: str = "demo-seed",
) -> int:
    """Create and process ``count`` synthetic invoices if there are no documents.

    Returns the number of documents created (0 when the database is not empty).
    """
    if session.scalar(select(func.count(Document.id))):
        return 0

    # Imported lazily: the generator pulls PyMuPDF and the whole script module.
    from scripts.generate_dataset import build_document
    from scripts.invoice_pdf import render_invoice

    variants = DEMO_VARIANTS[: max(1, min(count, len(DEMO_VARIANTS)))]
    rng = random.Random(2025)
    created = 0

    for index, variant in enumerate(variants, start=1):
        spec, _expected, _tags = build_document(rng, variant, index)
        document, duplicate = ingest_upload(
            session,
            filename=f"demo-{index:02d}-{variant}.pdf",
            content_type="application/pdf",
            data=render_invoice(spec),
            settings=settings,
            storage=storage,
            actor=actor,
        )
        if duplicate:
            continue
        pipeline = ExtractionPipeline(
            session=session, settings=settings, storage=storage, provider=provider
        )
        pipeline.process(document, actor=actor)
        created += 1

    return created
