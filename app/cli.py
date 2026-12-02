"""Command line helpers: database bootstrap and a demo dataset.

    python -m app.cli init-db
    python -m app.cli seed-demo --count 5
    python -m app.cli process-pending
"""

from __future__ import annotations

import argparse
import random
import sys

from app.config import Settings
from app.db import Base, Database
from app.repository import list_documents
from app.services.extraction import ExtractionPipeline
from app.services.ingest import ingest_upload
from app.services.llm.factory import build_provider
from app.services.storage import LocalStorage


def _database(settings: Settings) -> Database:
    settings.ensure_directories()
    database = Database(settings.database_url)
    Base.metadata.create_all(database.engine)
    return database


def init_db(settings: Settings) -> int:
    database = _database(settings)
    database.dispose()
    print(f"Schema ready at {settings.database_url}")
    return 0


def seed_demo(settings: Settings, *, count: int = 4) -> int:
    # Imported lazily so the CLI stays cheap for init-db.
    from scripts.generate_dataset import build_document
    from scripts.invoice_pdf import render_invoice

    variants = [
        "classic_iva21",
        "inconsistent",
        "no_text",
        "credit",
        "pipe",
        "missing_total",
        "usd",
        "receipt",
        "injection",
        "discount",
    ]
    variants = variants[: max(1, min(count, len(variants)))]

    database = _database(settings)
    storage = LocalStorage(settings.storage_dir)
    provider = build_provider(settings)
    rng = random.Random(2025)

    with database.session() as session:
        for index, variant in enumerate(variants, start=1):
            spec, _expected, _tags = build_document(rng, variant, index)
            document, duplicate = ingest_upload(
                session,
                filename=f"demo-{index:02d}-{variant}.pdf",
                content_type="application/pdf",
                data=render_invoice(spec),
                settings=settings,
                storage=storage,
                actor="demo-seed",
            )
            if duplicate:
                print(f"[{index}] duplicate -> {document.id}")
                continue
            pipeline = ExtractionPipeline(
                session=session, settings=settings, storage=storage, provider=provider
            )
            outcome = pipeline.process(document, actor="demo-seed")
            print(f"[{index}] {document.id}  {variant:16} -> {outcome.status.value}")
    database.dispose()
    return 0


def process_pending(settings: Settings) -> int:
    database = _database(settings)
    storage = LocalStorage(settings.storage_dir)
    provider = build_provider(settings)
    processed = 0
    with database.session() as session:
        for document in list_documents(session, status="uploaded", limit=200):
            pipeline = ExtractionPipeline(
                session=session, settings=settings, storage=storage, provider=provider
            )
            outcome = pipeline.process(document, actor="cli")
            processed += 1
            print(f"{document.id} -> {outcome.status.value}")
    database.dispose()
    print(f"Processed {processed} document(s).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="di", description="AI Document Intelligence CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init-db", help="Create the database schema (SQLAlchemy metadata).")
    seed = subparsers.add_parser("seed-demo", help="Create synthetic documents and process them.")
    seed.add_argument("--count", type=int, default=4)
    subparsers.add_parser("process-pending", help="Process documents left in 'uploaded'.")

    args = parser.parse_args(argv)
    settings = Settings()

    if args.command == "init-db":
        return init_db(settings)
    if args.command == "seed-demo":
        return seed_demo(settings, count=args.count)
    if args.command == "process-pending":
        return process_pending(settings)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
