"""Run the evaluation dataset through the pipeline and report metrics.

Usage:
    python -m scripts.generate_dataset
    python -m scripts.run_eval --split holdout
    python -m scripts.run_eval --split all --provider openai --model gpt-4o-mini

The subtle part is *what* is measured:

* per-field exact accuracy over documents where the ground truth has a value,
* missing detection (ground truth null and prediction null),
* hallucinations (ground truth null and the model invented a value),
* schema validity and whether the document ended up fully correct,
* latency and estimated cost.

The split matters: reporting the holdout split is the only honest number.
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from app.config import Settings
from app.db import Database, utcnow
from app.repository import create_document, get_active_extraction
from app.services.extraction import ExtractionPipeline
from app.services.llm.factory import build_provider
from app.services.storage import LocalStorage

MONEY_TOLERANCE = Decimal("0.01")

FIELDS: list[tuple[str, str]] = [
    ("supplier_name", "text"),
    ("supplier_tax_id", "id"),
    ("invoice_number", "id"),
    ("invoice_type", "text"),
    ("issue_date", "date"),
    ("due_date", "date"),
    ("currency", "code"),
    ("net_amount", "money"),
    ("total_amount", "money"),
    ("tax_total", "money"),
    ("discounts_total", "money"),
    ("line_items_count", "int"),
]


@dataclass(slots=True)
class Row:
    path: str
    split: str
    tags: list[str]
    expected: dict[str, Any]
    predicted: dict[str, Any] | None
    schema_valid: bool
    flags: list[dict[str, Any]]
    latency_ms: int
    cost_micros: int
    status: str
    error: str | None = None


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _text(value: Any) -> str | None:
    if value is None:
        return None
    return re.sub(r"\s+", " ", str(value)).strip().casefold()


def _identifier(value: Any) -> str | None:
    if value is None:
        return None
    return re.sub(r"[^0-9a-z]", "", str(value).casefold())


def predicted_value(data: dict[str, Any] | None, name: str) -> Any:
    if not data:
        return None
    if name == "tax_total":
        return sum(
            (_decimal(tax.get("amount")) or Decimal("0") for tax in data.get("taxes") or []),
            Decimal("0"),
        )
    if name == "discounts_total":
        return sum(
            (_decimal(disc.get("amount")) or Decimal("0") for disc in data.get("discounts") or []),
            Decimal("0"),
        )
    if name == "line_items_count":
        return len(data.get("line_items") or [])
    return data.get(name)


def matches(kind: str, expected: Any, predicted: Any) -> bool:
    if kind == "money":
        left, right = _decimal(expected), _decimal(predicted)
        return left is not None and right is not None and abs(left - right) <= MONEY_TOLERANCE
    if kind == "int":
        try:
            return int(expected) == int(predicted)
        except (TypeError, ValueError):
            return False
    if kind == "date":
        return str(expected)[:10] == str(predicted)[:10]
    if kind in {"id", "code"}:
        return _identifier(expected) == _identifier(predicted)
    return _text(expected) == _text(predicted)


def _fmt(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    return str(value)


def run(
    *,
    dataset_dir: Path,
    split: str,
    provider_name: str,
    model_name: str | None,
) -> dict[str, Any]:
    ground_truth = json.loads((dataset_dir / "ground_truth.json").read_text(encoding="utf-8"))
    documents = [
        doc
        for doc in ground_truth["documents"]
        if split == "all" or doc["split"] == split
    ]

    settings = Settings(
        llm_provider=provider_name,
        llm_model=model_name or ("mock-rules-v1" if provider_name == "mock" else "gpt-4o-mini"),
        llm_max_retries=0,
        llm_retry_backoff_seconds=0.0,
        auto_create_schema=False,
        secret_key="evaluation-only",
    )
    provider = build_provider(settings)

    rows: list[Row] = []
    with tempfile.TemporaryDirectory(prefix="di-eval-") as tmp:
        tmp_path = Path(tmp)
        database_url = f"sqlite:///{(tmp_path / 'eval.db').as_posix()}"
        database = Database(database_url)
        database.create_all()
        storage = LocalStorage(tmp_path / "storage")

        for entry in documents:
            pdf_bytes = (dataset_dir / entry["path"]).read_bytes()
            digest, key = storage.save(pdf_bytes)
            try:
                with database.session() as session:
                    document = create_document(
                        session,
                        original_filename=Path(entry["path"]).name,
                        storage_key=key,
                        sha256=digest,
                        mime_type="application/pdf",
                        size_bytes=len(pdf_bytes),
                    )
                    pipeline = ExtractionPipeline(
                        session=session,
                        settings=settings,
                        storage=storage,
                        provider=provider,
                    )
                    pipeline.process(document)
                    extraction = get_active_extraction(session, document.id)
                    rows.append(
                        Row(
                            path=entry["path"],
                            split=entry["split"],
                            tags=list(entry.get("tags") or []),
                            expected=entry["expected"],
                            predicted=(extraction.normalized_data if extraction else None),
                            schema_valid=bool(extraction.schema_valid) if extraction else False,
                            flags=list((extraction.validation_result or {}).get("flags") or [])
                            if extraction
                            else [],
                            latency_ms=extraction.latency_ms if extraction else 0,
                            cost_micros=extraction.cost_micros if extraction else 0,
                            status=document.status,
                        )
                    )
            except Exception as exc:
                rows.append(
                    Row(
                        path=entry["path"],
                        split=entry["split"],
                        tags=list(entry.get("tags") or []),
                        expected=entry["expected"],
                        predicted=None,
                        schema_valid=False,
                        flags=[],
                        latency_ms=0,
                        cost_micros=0,
                        status="error",
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )

        database.dispose()

    return build_report(rows, ground_truth, provider_name, getattr(provider, "model", model_name), split)


def build_report(
    rows: list[Row],
    ground_truth: dict[str, Any],
    provider_name: str,
    model_name: str | None,
    split: str,
) -> dict[str, Any]:
    fields: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    total_correct = 0
    total_expected = 0
    total_missing = 0
    total_missing_correct = 0
    total_hallucinated = 0

    evaluated = [row for row in rows if row.error is None and "no_text_layer" not in row.tags]

    for name, kind in FIELDS:
        expected_present = correct = missing_total = missing_correct = hallucinated = 0
        for row in evaluated:
            expected = row.expected.get(name)
            predicted = predicted_value(row.predicted, name)
            if expected is None:
                missing_total += 1
                if predicted is None:
                    missing_correct += 1
                else:
                    hallucinated += 1
                    failures.append(
                        {
                            "document": row.path,
                            "field": name,
                            "expected": None,
                            "predicted": _fmt(predicted),
                            "tag": row.tags[0] if row.tags else "",
                        }
                    )
                continue
            expected_present += 1
            if predicted is not None and matches(kind, expected, predicted):
                correct += 1
            else:
                failures.append(
                    {
                        "document": row.path,
                        "field": name,
                        "expected": _fmt(expected),
                        "predicted": _fmt(predicted),
                        "tag": row.tags[0] if row.tags else "",
                    }
                )
        accuracy = round(correct / expected_present, 4) if expected_present else 1.0
        fields.append(
            {
                "field": name,
                "kind": kind,
                "expected_present": expected_present,
                "correct": correct,
                "accuracy": accuracy,
                "missing_total": missing_total,
                "missing_correct": missing_correct,
                "hallucinated": hallucinated,
            }
        )
        total_correct += correct
        total_expected += expected_present
        total_missing += missing_total
        total_missing_correct += missing_correct
        total_hallucinated += hallucinated

    fully_correct = 0
    for row in evaluated:
        if row.predicted is None:
            continue
        ok = True
        for name, kind in FIELDS:
            expected = row.expected.get(name)
            predicted = predicted_value(row.predicted, name)
            if expected is None:
                if predicted is not None:
                    ok = False
                    break
            elif predicted is None or not matches(kind, expected, predicted):
                ok = False
                break
        if ok:
            fully_correct += 1

    llm_rows = [row for row in evaluated if row.predicted is not None]
    schema_valid = sum(1 for row in llm_rows if row.schema_valid)
    latencies = sorted(row.latency_ms for row in rows if row.latency_ms > 0)
    blocking = sum(
        1 for row in rows if any(flag.get("blocking") for flag in row.flags)
    )
    clean = sum(
        1
        for row in evaluated
        if not any(flag.get("severity") in {"error", "warning"} for flag in row.flags)
    )

    def percentile(values: list[int], fraction: float) -> int:
        if not values:
            return 0
        return values[min(int(len(values) * fraction), len(values) - 1)]

    by_tag: dict[str, dict[str, Any]] = {}
    for row in evaluated:
        for tag in row.tags:
            bucket = by_tag.setdefault(tag, {"documents": 0, "fields_ok": 0, "fields_total": 0})
            bucket["documents"] += 1
            for name, kind in FIELDS:
                expected = row.expected.get(name)
                if expected is None:
                    continue
                predicted = predicted_value(row.predicted, name)
                bucket["fields_total"] += 1
                if predicted is not None and matches(kind, expected, predicted):
                    bucket["fields_ok"] += 1
    for bucket in by_tag.values():
        bucket["accuracy"] = (
            round(bucket["fields_ok"] / bucket["fields_total"], 4) if bucket["fields_total"] else None
        )

    summary = {
        "documents": len(rows),
        "documents_evaluated": len(evaluated),
        "documents_no_text_layer": sum(1 for row in rows if "no_text_layer" in row.tags),
        "documents_with_pipeline_error": sum(1 for row in rows if row.error),
        "llm_calls": len(llm_rows),
        "schema_valid_rate": round(schema_valid / len(llm_rows), 4) if llm_rows else 0.0,
        "field_accuracy": round(total_correct / total_expected, 4) if total_expected else 0.0,
        "documents_fully_correct": fully_correct,
        "documents_with_blocking_errors": blocking,
        "clean_extractions": clean,
        "hallucination_rate": round(total_hallucinated / total_missing, 4) if total_missing else 0.0,
        "missing_detection_rate": (
            round(total_missing_correct / total_missing, 4) if total_missing else 1.0
        ),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0,
        "p95_latency_ms": percentile(latencies, 0.95),
        "total_cost_usd": round(sum(row.cost_micros for row in rows) / 1_000_000, 6),
        "auto_approved": 0,
    }

    return {
        "generated_at": utcnow().isoformat() + "Z",
        "provider": provider_name,
        "model": model_name,
        "split": split,
        "dataset": {
            "total": ground_truth["total"],
            "dev": ground_truth["dev"],
            "holdout": ground_truth["holdout"],
            "seed": ground_truth.get("seed"),
        },
        "summary": summary,
        "fields": fields,
        "failures": failures[:60],
        "documents": [
            {
                "path": row.path,
                "status": row.status,
                "tags": row.tags,
                "skipped": row.error is not None or "no_text_layer" in row.tags,
                "failed_fields": (
                    []
                    if row.error is not None or "no_text_layer" in row.tags
                    else [
                        name
                        for name, kind in FIELDS
                        if (
                            (row.expected.get(name) is None and predicted_value(row.predicted, name) is not None)
                            or (
                                row.expected.get(name) is not None
                                and (
                                    predicted_value(row.predicted, name) is None
                                    or not matches(kind, row.expected.get(name), predicted_value(row.predicted, name))
                                )
                            )
                        )
                    ]
                ),
                "blocking": any(flag.get("blocking") for flag in row.flags),
                "error": row.error,
            }
            for row in rows
        ],
        "by_tag": by_tag,
        "limitations": [
            "Synthetic documents only; real invoices include scans, unusual layouts "
            "and handwriting.",
            "The holdout split is small, so each error moves the accuracy by several "
            "percentage points.",
            "Amounts are compared with a 0.01 tolerance; currencies are not converted.",
        ],
    }


def to_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# Evaluation report",
        "",
        f"- Generated: `{report['generated_at']}`",
        f"- Provider: `{report['provider']}` / `{report['model']}`",
        f"- Split: **{report['split']}** "
        f"({summary['documents']} documents; dataset {report['dataset']['total']})",
        f"- Schema-valid rate: **{summary['schema_valid_rate'] * 100:.1f}%**",
        f"- Exact field accuracy: **{summary['field_accuracy'] * 100:.1f}%**",
        f"- Fully correct documents: **{summary['documents_fully_correct']}/{summary['documents']}**",
        f"- Hallucination rate (GT null -> value): **{summary['hallucination_rate'] * 100:.1f}%**",
        f"- Missing detection rate: **{summary['missing_detection_rate'] * 100:.1f}%**",
        f"- Documents with blocking errors: **{summary['documents_with_blocking_errors']}**",
        f"- Clean extractions (no error/warning flags): **{summary['clean_extractions']}**",
        f"- Latency: **{summary['avg_latency_ms']} ms avg / {summary['p95_latency_ms']} ms p95**",
        f"- Estimated cost: **${summary['total_cost_usd']:.6f}**",
        "",
        "## Per-field results",
        "",
        "| Field | Present in GT | Correct | Accuracy | Missing OK | Hallucinated |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in report["fields"]:
        lines.append(
            f"| `{row['field']}` | {row['expected_present']} | {row['correct']} "
            f"| {row['accuracy'] * 100:.1f}% | {row['missing_correct']}/{row['missing_total']} "
            f"| {row['hallucinated']} |"
        )
    if report["failures"]:
        lines += ["", "## Representative failures", "", "| Document | Field | Expected | Predicted | Tag |", "|---|---|---|---|---|"]
        for failure in report["failures"][:20]:
            lines.append(
                f"| {failure['document']} | `{failure['field']}` | {failure['expected']} "
                f"| {failure['predicted']} | {failure['tag']} |"
            )
    lines += ["", "## Limitations", ""]
    lines += [f"- {item}" for item in report["limitations"]]
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate extraction against the synthetic dataset.")
    parser.add_argument("--dataset-dir", type=Path, default=Path("eval/dataset"))
    parser.add_argument("--split", choices=["dev", "holdout", "all"], default="holdout")
    parser.add_argument("--provider", default="mock")
    parser.add_argument("--model", default=None)
    parser.add_argument("--output", type=Path, default=Path("eval/report.json"))
    args = parser.parse_args(argv)

    report = run(
        dataset_dir=args.dataset_dir,
        split=args.split,
        provider_name=args.provider,
        model_name=args.model,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown = args.output.with_suffix(".md")
    markdown.write_text(to_markdown(report), encoding="utf-8")

    summary = report["summary"]
    print(f"Split: {args.split} ({summary['documents']} documents)")
    print(f"Schema valid: {summary['schema_valid_rate'] * 100:.1f}%")
    print(f"Field accuracy: {summary['field_accuracy'] * 100:.1f}%")
    print(f"Fully correct: {summary['documents_fully_correct']}/{summary['documents']}")
    print(f"Hallucination rate: {summary['hallucination_rate'] * 100:.1f}%")
    print(f"Blocking errors: {summary['documents_with_blocking_errors']}")
    print(f"Report: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
