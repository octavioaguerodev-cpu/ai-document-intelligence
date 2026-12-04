"""Capture synthetic fixtures for the static demo (Cloudflare Pages).

The demo build has no backend: it reads this JSON from the browser and simulates
the API in memory. Run this while the local app is running with the seeded demo
documents.

    python -m scripts.make_demo_fixtures
"""

from __future__ import annotations

import argparse
import base64
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

PREFERRED = [
    "demo-01-classic_iva21.pdf",
    "demo-02-inconsistent.pdf",
    "demo-03-no_text.pdf",
    "demo-04-credit.pdf",
    "spa-e2e.pdf",
    "demo-05-pipe.pdf",
]

MAX_IMAGES_PER_DOC = 2
IMAGE_FIELDS = ("invoice_number", "total_amount", "supplier_name")


def _b64(payload: bytes) -> str:
    return base64.b64encode(payload).decode("ascii")


def capture(base: str, output: Path, evaluation_path: Path | None) -> dict:
    with httpx.Client(base_url=base, timeout=30) as client:
        listing = client.get("/api/documents", params={"limit": 100}).json()
        by_name = {item["original_filename"]: item for item in listing["items"]}
        selected = [by_name[name] for name in PREFERRED if name in by_name]
        if not selected:
            raise SystemExit("No demo documents found. Run `python -m app.cli seed-demo` first.")

        documents = []
        total_bytes = 0
        for item in selected:
            detail = client.get(f"/api/documents/{item['id']}").json()
            pdf = client.get(detail["pdf_url"]).content
            page_images: dict[str, str] = {}
            links = detail.get("page_links") or {}
            fields = [field for field in IMAGE_FIELDS if field in links]
            for field in fields[:MAX_IMAGES_PER_DOC]:
                png = client.get(links[field]).content
                page_images[field] = "data:image/png;base64," + _b64(png)
            detail.pop("pdf_url", None)
            detail.pop("page_links", None)
            documents.append(
                {
                    "detail": detail,
                    "pdf_base64": _b64(pdf),
                    "page_images": page_images,
                }
            )
            total_bytes += len(pdf) + sum(len(value) for value in page_images.values())
            print(f"  {item['original_filename']}: pdf={len(pdf)}B images={len(page_images)}")

        metrics = client.get("/api/metrics").json()

    if not metrics.get("evaluation") and evaluation_path and evaluation_path.is_file():
        metrics["evaluation"] = json.loads(evaluation_path.read_text(encoding="utf-8"))

    fixture = {
        "generated_at": datetime.now(UTC).isoformat(),
        "notice": (
            "Datos sintéticos. Demo estática: la extracción y la validación reales corren en el "
            "backend; acá las acciones se simulan en el navegador."
        ),
        "documents": documents,
        "metrics": metrics,
    }
    output.write_text(json.dumps(fixture, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {output} ({output.stat().st_size / 1024:.0f} KB, source assets ~{total_bytes / 1024:.0f} KB)")
    return fixture


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Capture demo fixtures from a running app.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--output", type=Path, default=Path("frontend/public/demo/fixtures.json"))
    parser.add_argument("--evaluation", type=Path, default=Path("eval/report.json"))
    args = parser.parse_args(argv)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    capture(args.base_url.rstrip("/"), args.output, args.evaluation)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
