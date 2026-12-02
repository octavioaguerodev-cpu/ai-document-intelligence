"""Locate field evidence in the source PDF.

The model returns an excerpt; the model does *not* get to decide coordinates.
Searching the real page text keeps the "show me where" promise honest: if the
excerpt is not in the document, no highlight is produced and the field is
flagged for missing evidence.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

import pymupdf

from app.domain import Evidence, Invoice

_STANDARD_FIELDS = (
    "supplier_name",
    "supplier_tax_id",
    "invoice_number",
    "invoice_type",
    "issue_date",
    "due_date",
    "currency",
    "net_amount",
    "total_amount",
)

_AMOUNT_FIELDS = frozenset({"net_amount", "total_amount"})


def _scrub_candidate(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip(" \t\r\n:;|")


def _amount_variants(value: Decimal) -> list[str]:
    plain = f"{value:.2f}"
    thousands_dot = f"{value:,.2f}"
    plain_comma = plain.replace(".", ",")
    thousands_comma = thousands_dot.replace(",", "\u00a0").replace(".", ",").replace("\u00a0", ".")
    without_decimals = f"{value:,.0f}".replace(",", ".")
    return [thousands_comma, thousands_dot, plain_comma, plain, without_decimals]


def _date_variants(value: date) -> list[str]:
    return [value.strftime("%d/%m/%Y"), value.strftime("%d-%m-%Y"), value.isoformat()]


def _candidates_for(field: str, invoice: Invoice) -> list[str]:
    candidates: list[str] = []

    evidence = invoice.field_evidence.get(field)
    if evidence and evidence.excerpt:
        candidates.append(evidence.excerpt)

    raw = invoice.raw_values.get(field)
    if raw:
        candidates.append(raw)

    value = getattr(invoice, field, None)
    if isinstance(value, Decimal):
        candidates.extend(_amount_variants(value))
    elif isinstance(value, date):
        candidates.extend(_date_variants(value))
    elif isinstance(value, str):
        candidates.append(value)
        if field in {"supplier_tax_id", "invoice_number"}:
            digits = re.sub(r"\D", "", value)
            if digits:
                candidates.append(digits)

    seen: set[str] = set()
    unique: list[str] = []
    for candidate in candidates:
        cleaned = _scrub_candidate(candidate)
        if len(cleaned) < 3 or cleaned in seen:
            continue
        seen.add(cleaned)
        unique.append(cleaned[:120])
    return unique


class EvidenceLocator:
    def __init__(self, pdf_bytes: bytes) -> None:
        self._document = pymupdf.open(stream=pdf_bytes, filetype="pdf")

    def close(self) -> None:
        self._document.close()

    def __enter__(self) -> EvidenceLocator:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def locate(self, invoice: Invoice) -> Invoice:
        fields = list(dict.fromkeys([*invoice.field_evidence.keys(), *_STANDARD_FIELDS]))
        for field in fields:
            existing = invoice.field_evidence.get(field)
            preferred_page = existing.page if existing and existing.page else None
            candidates = _candidates_for(field, invoice)
            if not candidates:
                continue
            found = self._search(candidates, preferred_page)
            if found is None:
                continue
            page_number, rect = found
            invoice.field_evidence[field] = Evidence(
                page=page_number,
                excerpt=(existing.excerpt if existing and existing.excerpt else candidates[0])[:300],
                bbox=[round(rect.x0, 2), round(rect.y0, 2), round(rect.x1, 2), round(rect.y1, 2)],
            )
        return invoice

    def _search(
        self, candidates: list[str], preferred_page: int | None
    ) -> tuple[int, pymupdf.Rect] | None:
        pages = list(self._document)
        if preferred_page and 1 <= preferred_page <= len(pages):
            ordered = [pages[preferred_page - 1], *pages[: preferred_page - 1], *pages[preferred_page:]]
        else:
            ordered = pages

        for candidate in candidates:
            for attempt in (candidate, candidate[:40], candidate[:20]):
                if len(attempt) < 3:
                    continue
                for page in ordered:
                    try:
                        rects = page.search_for(attempt)
                    except Exception:
                        continue
                    if rects:
                        return page.number + 1, rects[0]
        return None
