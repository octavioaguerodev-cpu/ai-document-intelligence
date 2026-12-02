"""Normalization of raw model output into strict domain types.

Every function is pure and unit-tested. The guiding rule is: never invent data.
When a value cannot be parsed, it becomes ``None`` and a flag explains why.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.domain import (
    DiscountLine,
    Evidence,
    Flag,
    Invoice,
    LineItem,
    ModelExtraction,
    TaxLine,
)
from app.enums import FlagCode, Severity

# --------------------------------------------------------------------------
# Amounts
# --------------------------------------------------------------------------

_AMOUNT_CLEAN = re.compile(r"[^\d,.\-+]")


def parse_amount(value: object) -> Decimal | None:
    """Parse an amount written in either ``1,234.56`` or ``1.234,56`` notation.

    Ambiguous single-separator values with exactly three trailing digits
    (``1.234``) are treated as thousands, which matches invoice usage. This is
    documented as a deliberate heuristic in docs/DECISIONS.md.
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))

    text = str(value).strip()
    if not text:
        return None

    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]

    text = text.replace("\u00a0", " ").replace("\u202f", " ").strip()
    text = _AMOUNT_CLEAN.sub("", text)
    if text.startswith("-"):
        negative = True
        text = text[1:]
    text = text.lstrip("+")
    if not text or text in {".", ","}:
        return None

    dots, commas = text.count("."), text.count(",")
    if dots and commas:
        decimal_sep = "." if text.rfind(".") > text.rfind(",") else ","
        thousands_sep = "," if decimal_sep == "." else "."
        text = text.replace(thousands_sep, "").replace(decimal_sep, ".")
    elif dots or commas:
        sep = "." if dots else ","
        parts = text.split(sep)
        if len(parts) > 2:
            # 1.234.567 -> thousands separators only
            text = "".join(parts)
        else:
            int_part, frac = parts
            if len(frac) == 3 and 1 <= len(int_part) <= 3 and int_part != "0":
                text = int_part + frac
            else:
                text = f"{int_part}.{frac}" if frac else int_part

    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite():
        return None
    return -amount if negative else amount


def canonical_amount(value: Decimal | None, scale: int = 2) -> str | None:
    """Fixed-scale string used in exports, JSON and comparisons."""
    if value is None:
        return None
    quantum = Decimal(1).scaleb(-scale)
    normalized = value.quantize(quantum, rounding=ROUND_HALF_UP)
    if normalized == 0:
        normalized = abs(normalized)
    return f"{normalized:.{scale}f}"


def canonical_quantity(value: Decimal | None) -> str | None:
    if value is None:
        return None
    text = f"{value.normalize():f}"
    return text


# --------------------------------------------------------------------------
# Rates
# --------------------------------------------------------------------------

_RATE_CLEAN = re.compile(r"[^\d,.\-+]")


def parse_rate(value: object) -> Decimal | None:
    """Parse a tax rate into percentage points (``21`` means 21%).

    Models sometimes return fractions (``0.21``). Values in ``(0, 1]`` written
    without a percent sign are converted to percentage points.
    """
    if value is None:
        return None
    raw = str(value)
    had_percent = "%" in raw
    cleaned = _RATE_CLEAN.sub("", raw)
    rate = parse_amount(cleaned)
    if rate is None:
        return None
    if not had_percent and Decimal("0") < rate < Decimal("1"):
        rate = rate * 100
    return rate.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------

_DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%y", "%Y%m%d")

_SPANISH_MONTHS = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

_SPANISH_DATE = re.compile(r"(\d{1,2})\s*(?:de\s+)?([a-záéíóú]+)\s*(?:de\s+)?(\d{4})", re.IGNORECASE)


def parse_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    text = re.sub(r"\s+", " ", text)

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    match = _SPANISH_DATE.search(text)
    if match:
        day, month_name, year = match.groups()
        month = _SPANISH_MONTHS.get(month_name.lower())
        if month:
            try:
                return date(int(year), month, int(day))
            except ValueError:
                return None
    return None


def parse_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


# --------------------------------------------------------------------------
# Currency
# --------------------------------------------------------------------------

KNOWN_CURRENCIES = frozenset(
    {
        "ARS", "USD", "EUR", "BRL", "CLP", "UYU", "PYG", "BOB", "PEN", "COP", "MXN",
        "GBP", "CHF", "JPY", "CNY", "CAD", "AUD", "NZD", "SEK", "NOK", "DKK", "ZAR",
        "INR", "TRY", "ILS", "AED", "SAR", "KRW", "SGD", "HKD", "PLN", "CZK", "HUF",
        "RON", "RUB", "THB", "IDR", "MYR", "PHP", "VND",
    }
)

_CURRENCY_ALIASES = {
    "U$S": "USD",
    "US$": "USD",
    "USD$": "USD",
    "U$$": "USD",
    "EURO": "EUR",
    "EUROS": "EUR",
    "DOLAR": "USD",
    "DÓLAR": "USD",
    "DOLARES": "USD",
    "DÓLARES": "USD",
    "PESOS": "ARS",
}


def normalize_currency(value: object) -> tuple[str | None, bool]:
    """Return ``(code, recognized)``. Unknown 3-letter codes are kept as-is."""
    if value is None:
        return None, False
    text = str(value).strip().upper()
    if not text:
        return None, False
    text = _CURRENCY_ALIASES.get(text, text)
    if text in {"$", "ARS$", "PESO", "PESO ARGENTINO"}:
        # "$" is ambiguous; inferring a country would be inventing data.
        return "ARS", False
    match = re.fullmatch(r"([A-Z]{3})", text)
    if match:
        return text, text in KNOWN_CURRENCIES
    return text, False


# --------------------------------------------------------------------------
# Tax identifiers
# --------------------------------------------------------------------------

_DIGITS = re.compile(r"\D")


@dataclass(frozen=True, slots=True)
class TaxIdResult:
    value: str | None
    checked: bool
    valid: bool


def cuit_check_digit(first_ten: str) -> int:
    weights = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    total = sum(int(digit) * weight for digit, weight in zip(first_ten, weights, strict=True))
    remainder = total % 11
    if remainder == 0:
        return 0
    if remainder == 1:
        return 9
    return 11 - remainder


def normalize_tax_id(value: object) -> TaxIdResult:
    """Normalize an Argentine CUIT/CUIL when possible, otherwise clean the text.

    Non-11-digit identifiers are kept (foreign suppliers exist) but reported as
    unchecked so the reviewer sees them flagged.
    """
    if value is None:
        return TaxIdResult(None, False, False)
    text = str(value).strip().upper()
    if not text:
        return TaxIdResult(None, False, False)

    digits = _DIGITS.sub("", text)
    if len(digits) == 11:
        expected = cuit_check_digit(digits[:10])
        formatted = f"{digits[:2]}-{digits[2:10]}-{digits[10]}"
        return TaxIdResult(formatted, True, expected == int(digits[10]))

    # Keep alphanumeric identifiers (e.g. foreign VAT) but mark them unchecked.
    cleaned = re.sub(r"[^A-Z0-9\-]", "", text)
    return TaxIdResult(cleaned or None, False, False)


# --------------------------------------------------------------------------
# Text fields
# --------------------------------------------------------------------------


def clean_text(value: object, max_length: int = 300) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip(" \t\r\n-–—|")
    if not text:
        return None
    return text[:max_length]


def normalize_invoice_number(value: object) -> str | None:
    text = clean_text(value, max_length=60)
    if not text:
        return None
    text = re.sub(r"^(n[°ºo]\.?|nro\.?|numero|número)\s*:?\s*", "", text, flags=re.IGNORECASE)
    return text.strip() or None


_INVOICE_TYPE_RE = re.compile(
    r"\b(nota\s+de\s+cr[eé]dito|nota\s+de\s+d[eé]bito|factura)\b[^A-Za-z]*(?:clase\s*)?([ABCME])?\b",
    re.IGNORECASE,
)


def normalize_invoice_type(value: object) -> str | None:
    text = clean_text(value, max_length=60)
    if not text:
        return None
    match = _INVOICE_TYPE_RE.search(text)
    if not match:
        return text
    kind, letter = match.groups()
    kind = re.sub(r"\s+", " ", kind).strip().title()
    kind = re.sub(r"\bDe\b", "de", kind)
    kind = kind.replace("Credito", "Crédito").replace("Debito", "Débito")
    return f"{kind} {letter.upper()}" if letter else kind


# --------------------------------------------------------------------------
# Full normalization
# --------------------------------------------------------------------------


def _amount_flag(field: str, raw: object) -> Flag:
    return Flag(
        code=FlagCode.INVALID_FORMAT,
        severity=Severity.WARNING,
        field=field,
        message=f"Value {raw!r} could not be parsed as an amount; set to null.",
        meta={"raw": str(raw)[:100]},
    )


def normalize_invoice(model: ModelExtraction) -> tuple[Invoice, list[Flag]]:
    flags: list[Flag] = []
    raw_values: dict[str, str] = {}

    def take_amount(field: str, raw: object) -> Decimal | None:
        parsed = parse_amount(raw)
        if raw not in (None, "") and parsed is None:
            flags.append(_amount_flag(field, raw))
        if raw not in (None, ""):
            raw_values[field] = str(raw)
        return parsed

    def take_date(field: str, raw: object) -> date | None:
        parsed = parse_date(raw)
        if raw not in (None, "") and parsed is None:
            flags.append(
                Flag(
                    code=FlagCode.INVALID_DATE,
                    severity=Severity.WARNING,
                    field=field,
                    message=f"Value {raw!r} could not be parsed as a date; set to null.",
                    meta={"raw": str(raw)[:100]},
                )
            )
        if raw not in (None, ""):
            raw_values[field] = str(raw)
        return parsed

    invoice = Invoice(
        supplier_name=clean_text(model.supplier_name),
        invoice_number=normalize_invoice_number(model.invoice_number),
        invoice_type=normalize_invoice_type(model.invoice_type),
        issue_date=take_date("issue_date", model.issue_date),
        due_date=take_date("due_date", model.due_date),
        net_amount=take_amount("net_amount", model.net_amount),
        total_amount=take_amount("total_amount", model.total_amount),
        model_flags=[str(flag)[:120] for flag in model.review_flags][:20],
    )

    tax_id = normalize_tax_id(model.supplier_tax_id)
    invoice.supplier_tax_id = tax_id.value
    if tax_id.value:
        raw_values["supplier_tax_id"] = str(model.supplier_tax_id)
    if tax_id.checked and not tax_id.valid:
        flags.append(
            Flag(
                code=FlagCode.INVALID_TAX_ID,
                severity=Severity.ERROR,
                field="supplier_tax_id",
                message="Tax identifier checksum is invalid.",
                meta={"value": tax_id.value},
            )
        )

    currency, recognized = normalize_currency(model.currency)
    invoice.currency = currency
    if currency:
        raw_values["currency"] = str(model.currency)
    if currency and not recognized:
        flags.append(
            Flag(
                code=FlagCode.UNKNOWN_CURRENCY,
                severity=Severity.WARNING,
                field="currency",
                message=f"Currency {currency!r} is not a recognized ISO-4217 code.",
            )
        )

    for index, tax in enumerate(model.taxes):
        rate = parse_rate(tax.rate)
        amount = parse_amount(tax.amount)
        if tax.rate not in (None, "") and rate is None:
            flags.append(_amount_flag(f"taxes[{index}].rate", tax.rate))
        if tax.amount not in (None, "") and amount is None:
            flags.append(_amount_flag(f"taxes[{index}].amount", tax.amount))
        if rate is None and amount is None and not tax.tax_type:
            continue
        invoice.taxes.append(
            TaxLine(
                tax_type=clean_text(tax.tax_type, max_length=60),
                rate=rate,
                amount=amount,
            )
        )

    for discount in model.discounts:
        amount = parse_amount(discount.amount)
        if discount.amount not in (None, "") and amount is None:
            flags.append(_amount_flag("discounts", discount.amount))
        if amount is None and not discount.description:
            continue
        invoice.discounts.append(
            DiscountLine(description=clean_text(discount.description, max_length=120), amount=amount)
        )

    for index, item in enumerate(model.line_items):
        description = clean_text(item.description, max_length=200)
        quantity = parse_amount(item.quantity)
        unit_price = parse_amount(item.unit_price)
        amount = parse_amount(item.amount)
        if not description and amount is None:
            continue
        invoice.line_items.append(
            LineItem(
                description=description or f"Item {index + 1}",
                quantity=quantity,
                unit_price=unit_price,
                amount=amount,
            )
        )

    for field, evidence in model.field_evidence.items():
        page = evidence.page if isinstance(evidence.page, int) and evidence.page > 0 else None
        excerpt = clean_text(evidence.excerpt, max_length=300)
        if page is None and excerpt is None:
            continue
        invoice.field_evidence[field] = Evidence(page=page, excerpt=excerpt)

    for field, confidence in model.confidence.items():
        try:
            value = float(confidence)
        except (TypeError, ValueError):
            continue
        invoice.confidence[field] = min(max(value, 0.0), 1.0)

    for key in (model.model_extra or {}):
        if key in {"notes", "explanation"}:
            continue
        flags.append(
            Flag(
                code=FlagCode.UNSUPPORTED_FIELD,
                severity=Severity.INFO,
                field=key,
                message=f"Model returned an unexpected field {key!r}; it was ignored.",
            )
        )

    for model_flag in invoice.model_flags:
        flags.append(
            Flag(
                code=FlagCode.MODEL_FLAG,
                severity=Severity.INFO,
                field=None,
                message=f"Model reported: {model_flag}",
            )
        )

    invoice.raw_values = raw_values
    return invoice, flags
