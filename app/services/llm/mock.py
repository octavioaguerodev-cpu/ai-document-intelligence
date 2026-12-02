"""Deterministic rule-based extractor used as the default provider.

Why a mock provider is not a toy:

* It lets the whole system (pipeline, validation, review, export, evaluation)
  run and be tested offline, in CI, with zero API cost.
* It exercises the exact same interface as a real provider, so switching is one
  environment variable.
* Its accuracy is intentionally imperfect on edge-case layouts, which is what
  the validation layer and the evaluation report are there to expose.

Test hooks: documents containing ``[[mock:timeout]]``, ``[[mock:unavailable]]``,
``[[mock:invalid_json]]`` or ``[[mock:truncated]]`` trigger those failures so
the retry and fallback paths can be exercised end to end.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from app.services.llm.base import (
    ExtractionRequest,
    LLMInvalidOutput,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
)

_AMOUNT_TOKEN = r"-?\$?\s*\d[\d.,]*"
_NUM_TOKEN = r"-?\d+(?:[.,]\d+)?"


def _line_at(text: str, position: int, max_length: int = 160) -> str:
    start = text.rfind("\n", 0, position) + 1
    end = text.find("\n", position)
    if end == -1:
        end = len(text)
    line = re.sub(r"\s+", " ", text[start:end]).strip(" |")
    return line[:max_length]


def _search(
    text: str, patterns: list[str], *, columns: bool = False
) -> tuple[str, str] | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if not match:
            continue
        value = (match.group(1) or "").strip()
        if columns:
            # With sort=True, PyMuPDF merges same-line columns using runs of
            # spaces. Free-text fields must stop at the column boundary.
            value = re.split(r"\s{2,}", value)[0].strip()
        if value:
            return value, _line_at(text, match.start())
    return None


def _search_amount(text: str, labels: str) -> tuple[str, str] | None:
    pattern = rf"(?im)^[^\S\n]*(?:{labels})[^\d\n\-]{{0,24}}({_AMOUNT_TOKEN})[^\S\n]*$"
    match = re.search(pattern, text)
    if not match:
        return None
    return match.group(1).strip(), _line_at(text, match.start())


def _all_tax_lines(text: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    pattern = re.compile(
        r"(?im)^[^\S\n]*(?P<label>IVA|IVA\s+\d+(?:[.,]\d+)?\s*%|PERCEPCI[OÓ]N[^:\n]*|PERC\.?[^:\n]*|"
        r"IMPUESTO[^:\n]*|IIBB|INGRESOS\s+BRUTOS)[^\S\n]*(?P<rest>[^\n]*)$"
    )
    for match in pattern.finditer(text):
        label = re.sub(r"\s+", " ", match.group("label")).strip(" :")
        rest = re.sub(rf"{_NUM_TOKEN}\s*%", "", match.group("rest"))
        rate_match = re.search(rf"({_NUM_TOKEN})\s*%", match.group("rest"))
        amounts = re.findall(_AMOUNT_TOKEN, rest)
        amounts = [value.replace("$", "").strip() for value in amounts]
        if not amounts:
            continue
        amount = amounts[-1]
        tax_type = re.sub(rf"{_NUM_TOKEN}\s*%", "", label).strip(" :")
        results.append(
            {
                "tax_type": tax_type or "IVA",
                "rate": rate_match.group(1) if rate_match else None,
                "amount": amount,
                "_excerpt": _line_at(text, match.start()),
            }
        )
    return results


def _all_discounts(text: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    pattern = re.compile(
        r"(?im)^[^\S\n]*(?P<label>DESCUENTO|BONIFICACI[OÓ]N)[^\n]*$"
    )
    for match in pattern.finditer(text):
        line = match.group(0)
        without_rate = re.sub(rf"{_NUM_TOKEN}\s*%", "", line)
        amounts = [
            value.replace("$", "").strip()
            for value in re.findall(_AMOUNT_TOKEN, without_rate)
        ]
        if not amounts:
            continue
        results.append(
            {
                "description": re.sub(r"\s+", " ", line.split(":")[0]).strip().title(),
                "amount": amounts[-1],
                "_excerpt": _line_at(text, match.start()),
            }
        )
    return results


_ROW = re.compile(
    r"(?m)^[^\S\n]*(?P<desc>.{3,60}?)[^\S\n]{2,}"
    rf"(?P<qty>{_NUM_TOKEN})[^\S\n]+(?P<price>{_AMOUNT_TOKEN})[^\S\n]+(?P<amount>{_AMOUNT_TOKEN})[^\S\n]*$"
)
_ROW_PIPE = re.compile(
    r"(?m)^[^\S\n]*\|?\s*(?P<desc>[^|\n]{3,60}?)\s*\|\s*"
    rf"(?P<qty>{_NUM_TOKEN})\s*\|\s*(?P<price>{_AMOUNT_TOKEN})\s*\|\s*(?P<amount>{_AMOUNT_TOKEN})\s*\|?[^\S\n]*$"
)
_STOP_LABELS = re.compile(
    r"(?i)^\s*(subtotal|neto|importe\s+neto|iva|percepci|impuesto|descuento|bonificaci|"
    r"total|observaciones|condiciones|cae|cuit|vencimiento|moneda)\b"
)


def _line_items(text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    lines = text.splitlines()
    in_table = False
    for line in lines:
        if not in_table:
            lowered = line.lower()
            if ("descrip" in lowered or "detalle" in lowered) and (
                "cant" in lowered or "importe" in lowered
            ):
                in_table = True
            continue

        if not line.strip():
            continue
        if _STOP_LABELS.match(line):
            in_table = False
            continue

        match = _ROW.match(line) or _ROW_PIPE.match(line)
        if not match:
            continue
        description = re.sub(r"\s+", " ", match.group("desc")).strip(" |")
        items.append(
            {
                "description": description,
                "quantity": match.group("qty"),
                "unit_price": match.group("price").replace("$", "").strip(),
                "amount": match.group("amount").replace("$", "").strip(),
                "_excerpt": re.sub(r"\s+", " ", line).strip()[:160],
            }
        )
        if len(items) >= 30:
            break
    return items


class MockProvider:
    name = "mock"

    def __init__(self, model: str = "mock-rules-v1") -> None:
        self.model = model

    def extract(self, request: ExtractionRequest) -> LLMResponse:
        started = time.perf_counter()
        text = request.text
        lowered = text.lower()

        if "[[mock:timeout]]" in lowered:
            raise LLMTimeout("simulated provider timeout")
        if "[[mock:unavailable]]" in lowered:
            raise LLMUnavailable("simulated provider outage")
        if "[[mock:invalid_json]]" in lowered:
            raise LLMInvalidOutput("simulated invalid JSON")
        if "[[mock:truncated]]" in lowered:
            raw = '{"supplier_name": "ACME", "total_amount": "100'
            return self._response(raw, text, started)

        payload = self._payload(text)
        raw = json.dumps(payload, ensure_ascii=False)
        return self._response(raw, text, started)

    def _response(self, raw: str, text: str, started: float) -> LLMResponse:
        return LLMResponse(
            text=raw,
            provider=self.name,
            model=self.model,
            latency_ms=int((time.perf_counter() - started) * 1000),
            prompt_tokens=max(len(text) // 4, 1),
            completion_tokens=max(len(raw) // 4, 1),
        )

    # ------------------------------------------------------------------
    def _payload(self, text: str) -> dict[str, Any]:
        evidence: dict[str, dict[str, Any]] = {}
        confidence: dict[str, float] = {}
        flags: list[str] = []

        def found(field: str, result: tuple[str, str] | None, score: float) -> str | None:
            if not result:
                return None
            value, excerpt = result
            evidence[field] = {"page": None, "excerpt": excerpt}
            confidence[field] = score
            return value

        supplier = found(
            "supplier_name",
            _search(
                text,
                [
                    r"(?im)^[^\S\n]*(?:proveedor|raz[oó]n\s+social|emisor|vendedor)[^\S\n]*[:\-][^\S\n]*(.+)$",
                    r"(?m)^[^\S\n]*([A-Z][\w&.,'\- ]{3,60}?\s+(?:S\.?A\.?|S\.?R\.?L\.?|SAS|LTDA|INC|LLC))[^\S\n]*$",
                ],
                columns=True,
            ),
            0.95,
        )
        tax_id = found(
            "supplier_tax_id",
            _search(
                text,
                [
                    r"(?i)\bCUIT[^\S\n]*[:#]?[^\S\n]*([0-9]{2}-?[0-9]{8}-?[0-9])",
                    r"(?i)\bCUIT[^\S\n]*[:#]?[^\S\n]*([0-9]{11})",
                    r"(?i)\bCUIT[^\S\n]*[:#]?[^\S\n]*([A-Z0-9][A-Z0-9\-]{4,19})",
                    r"(?i)\b(?:VAT|TAX\s*ID|RUT)[^\S\n]*[:#]?[^\S\n]*([A-Z0-9\-]{5,20})",
                ],
            ),
            0.95,
        )
        invoice_number = found(
            "invoice_number",
            _search(
                text,
                [
                    r"(?i)\bcomp(?:robante)?\.?[^\S\n]*(?:nro\.?|n[°ºo]\.?|n[uú]mero)[^\S\n]*[:#]?[^\S\n]*([A-Za-z0-9\-]{3,24})",
                    r"(?i)\bfactura[^\S\n]*(?:n[°ºo]|nro\.?)?[^\S\n]*[:#]?[^\S\n]*([0-9]{4,8}-[0-9]{4,8})",
                    r"(?i)\b(?:punto\s+de\s+venta)[^\S\n]*[:#]?[^\S\n]*([0-9]{4,5})",
                ],
            ),
            0.9,
        )
        invoice_type = found(
            "invoice_type",
            _search(
                text,
                [
                    r"(?im)^[^\S\n]*(?:tipo(?:\s+de\s+comprobante)?)[^\S\n]*[:=][^\S\n]*(.+)$",
                    r"(?im)^[^\S\n]*((?:FACTURA|NOTA\s+DE\s+CR[EÉ]DITO|NOTA\s+DE\s+D[EÉ]BITO)[^\S\n]*[ABCME]?)[^\S\n]*$",
                ],
            ),
            0.85,
        )
        issue_date = found(
            "issue_date",
            _search(
                text,
                [
                    r"(?im)^[^\S\n]*fecha\s+de\s+emisi[oó]n[^\S\n]*[:\-][^\S\n]*(\S+)",
                    r"(?im)^[^\S\n]*fecha[^\S\n]*[:\-][^\S\n]*(\S+)",
                ],
            ),
            0.95,
        )
        due_date = found(
            "due_date",
            _search(
                text,
                [
                    r"(?im)^[^\S\n]*(?:fecha\s+de\s+)?vencimiento[^\S\n]*[:\-][^\S\n]*(\S+)",
                    r"(?im)^[^\S\n]*(?:vence)[^\S\n]*[:\-][^\S\n]*(\S+)",
                ],
            ),
            0.9,
        )
        currency = found(
            "currency",
            _search(
                text,
                [
                    r"(?im)^[^\S\n]*moneda[^\S\n]*[:\-][^\S\n]*(U\$S|US\$|[A-Z]{3}|\$)",
                    r"(?i)\b(ARS|USD|EUR|BRL|CLP|UYU)\b",
                ],
            ),
            0.9,
        )

        net_amount = found(
            "net_amount",
            _search_amount(
                text,
                r"subtotal|neto(?:\s+gravado)?|importe\s+neto|base\s+imponible|gravado",
            ),
            0.9,
        )
        total_amount = found(
            "total_amount",
            _search_amount(
                text,
                r"importe\s+total|total(?:\s+(?:a\s+pagar|factura|general|final|comprobante))?|monto\s+total",
            ),
            0.95,
        )
        if total_amount is None:
            flags.append("total_not_found")

        taxes = []
        for tax in _all_tax_lines(text):
            excerpt = tax.pop("_excerpt")
            taxes.append(tax)
            evidence.setdefault(
                f"taxes[{len(taxes) - 1}]", {"page": None, "excerpt": excerpt}
            )
        discounts = []
        for discount in _all_discounts(text):
            excerpt = discount.pop("_excerpt")
            discounts.append(discount)
            evidence.setdefault(
                f"discounts[{len(discounts) - 1}]", {"page": None, "excerpt": excerpt}
            )
        line_items = []
        for item in _line_items(text):
            excerpt = item.pop("_excerpt")
            line_items.append(item)
            evidence.setdefault(
                f"line_items[{len(line_items) - 1}]", {"page": None, "excerpt": excerpt}
            )

        if not supplier and not invoice_number:
            flags.append("not_an_invoice")
        if re.search(r"(?i)nota\s+de\s+cr[eé]dito", text):
            flags.append("credit_note")

        return {
            "supplier_name": supplier,
            "supplier_tax_id": tax_id,
            "invoice_number": invoice_number,
            "invoice_type": invoice_type,
            "issue_date": issue_date,
            "due_date": due_date,
            "currency": currency,
            "net_amount": net_amount,
            "taxes": taxes,
            "discounts": discounts,
            "total_amount": total_amount,
            "line_items": line_items,
            "field_evidence": evidence,
            "confidence": confidence,
            "review_flags": flags,
        }
