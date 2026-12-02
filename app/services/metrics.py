"""Operational metrics and the latest evaluation report."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, Extraction
from app.repository import status_counts


def operational_snapshot(session: Session) -> dict[str, Any]:
    counts = status_counts(session)
    active = list(
        session.scalars(
            select(Extraction)
            .join(Document, Document.id == Extraction.document_id)
            .where(Extraction.is_active.is_(True), Document.deleted_at.is_(None))
        )
    )
    latencies = sorted(extraction.latency_ms for extraction in active if extraction.latency_ms > 0)
    total_cost_micros = sum(extraction.cost_micros for extraction in active)
    flag_counter: Counter[str] = Counter()
    schema_valid = 0
    corrected = 0
    for extraction in active:
        if extraction.schema_valid:
            schema_valid += 1
        for flag in (extraction.validation_result or {}).get("flags", []):
            flag_counter[flag.get("code", "unknown")] += 1
    for document in session.scalars(select(Document).where(Document.deleted_at.is_(None))):
        if document.review and document.review.corrected_fields:
            corrected += 1

    def percentile(values: list[int], fraction: float) -> int:
        if not values:
            return 0
        index = min(int(len(values) * fraction), len(values) - 1)
        return values[index]

    return {
        "documents_by_status": counts,
        "documents_total": sum(counts.values()),
        "extractions_total": len(active),
        "schema_valid_rate": round(schema_valid / len(active), 4) if active else None,
        "documents_with_corrections": corrected,
        "latency_ms_p50": percentile(latencies, 0.5),
        "latency_ms_p95": percentile(latencies, 0.95),
        "cost_usd_total": round(total_cost_micros / 1_000_000, 6),
        "flags_by_code": dict(flag_counter.most_common(15)),
    }


def load_eval_report(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None
