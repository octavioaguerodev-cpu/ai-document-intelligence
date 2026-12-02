from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.domain import ModelExtraction, ModelTaxLine
from app.enums import FlagCode
from app.services.normalization import (
    canonical_amount,
    canonical_quantity,
    cuit_check_digit,
    normalize_currency,
    normalize_invoice,
    normalize_invoice_number,
    normalize_invoice_type,
    normalize_tax_id,
    parse_amount,
    parse_date,
    parse_rate,
)
from scripts.generate_dataset import make_cuit


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1.234,56", Decimal("1234.56")),
        ("1,234.56", Decimal("1234.56")),
        ("$ 1.234,56", Decimal("1234.56")),
        ("-1.234,56", Decimal("-1234.56")),
        ("(1.234,56)", Decimal("-1234.56")),
        ("1234", Decimal("1234")),
        ("1.234.567,89", Decimal("1234567.89")),
        ("1234,5", Decimal("1234.5")),
        ("0.500", Decimal("0.5")),
        ("  12,00 ARS ", Decimal("12.00")),
        (1234, Decimal("1234")),
        (1234.56, Decimal("1234.56")),
        (None, None),
        ("", None),
        ("no es un numero", None),
        (True, None),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


def test_parse_amount_single_separator_heuristic():
    # Documented ambiguity: 1.234 is treated as thousands, not 1.234.
    assert parse_amount("1.234") == Decimal("1234")
    assert parse_amount("1234.567") == Decimal("1234.567")


def test_canonical_amount_half_up_and_negative_zero():
    assert canonical_amount(Decimal("1")) == "1.00"
    assert canonical_amount(Decimal("0.005")) == "0.01"
    assert canonical_amount(Decimal("-0.004")) == "0.00"
    assert canonical_amount(None) is None
    assert canonical_quantity(Decimal("2.500")) == "2.5"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("21%", Decimal("21.0000")),
        ("21", Decimal("21.0000")),
        ("0.21", Decimal("21.0000")),
        ("10,5%", Decimal("10.5000")),
        ("1", Decimal("1.0000")),
        (None, None),
    ],
)
def test_parse_rate(raw, expected):
    assert parse_rate(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12/03/2025", date(2025, 3, 12)),
        ("12-03-2025", date(2025, 3, 12)),
        ("2025-03-12", date(2025, 3, 12)),
        ("12/03/25", date(2025, 3, 12)),
        ("12 de marzo de 2025", date(2025, 3, 12)),
        ("31/02/2025", None),
        ("ayer", None),
        (None, None),
    ],
)
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


def test_tax_id_checksum():
    valid = make_cuit("30", "71234568")
    result = normalize_tax_id(valid)
    assert result.value == valid
    assert result.checked and result.valid

    digits = valid.replace("-", "")
    wrong_last = str((int(digits[-1]) + 1) % 10)
    broken = f"{digits[:2]}-{digits[2:10]}-{wrong_last}"
    result = normalize_tax_id(broken)
    assert result.checked and not result.valid

    assert cuit_check_digit(digits[:10]) == int(digits[-1])


def test_tax_id_foreign_is_kept_but_unchecked():
    result = normalize_tax_id("ATU12345678")
    assert result.value == "ATU12345678"
    assert not result.checked
    assert not result.valid
    assert normalize_tax_id(None).value is None


@pytest.mark.parametrize(
    ("raw", "code", "recognized"),
    [
        ("usd", "USD", True),
        ("U$S", "USD", True),
        ("euro", "EUR", True),
        ("$", "ARS", False),
        ("XYZ", "XYZ", False),
        (None, None, False),
    ],
)
def test_normalize_currency(raw, code, recognized):
    assert normalize_currency(raw) == (code, recognized)


def test_normalize_invoice_number_and_type():
    assert normalize_invoice_number("N° 0001-00000123") == "0001-00000123"
    assert normalize_invoice_type("factura b") == "Factura B"
    assert normalize_invoice_type("NOTA DE CREDITO A") == "Nota de Crédito A"
    assert normalize_invoice_type("otro comprobante") == "otro comprobante"


def test_normalize_invoice_full_payload():
    model = ModelExtraction(
        supplier_name="  ACME   Servicios S.A. ",
        supplier_tax_id=make_cuit("30", "71234568"),
        invoice_number="N° 0001-00000123",
        invoice_type="factura a",
        issue_date="12/03/2025",
        due_date="2025-03-26",
        currency="usd",
        net_amount="30.000,00",
        taxes=[ModelTaxLine(tax_type="IVA", rate="21%", amount="6.300,00")],
        discounts=[],
        total_amount="36.300,00",
        line_items=[],
        field_evidence={"total_amount": {"page": 1, "excerpt": "Total: 36.300,00"}},
        confidence={"total_amount": 1.5, "net_amount": -0.2},
        review_flags=["looks_fine"],
        unexpected_key="ignored",
    )
    invoice, flags = normalize_invoice(model)

    assert invoice.supplier_name == "ACME Servicios S.A."
    assert invoice.issue_date == date(2025, 3, 12)
    assert invoice.currency == "USD"
    assert invoice.net_amount == Decimal("30000.00")
    assert invoice.total_amount == Decimal("36300.00")
    assert invoice.taxes[0].rate == Decimal("21.0000")
    assert invoice.confidence["total_amount"] == 1.0
    assert invoice.confidence["net_amount"] == 0.0
    assert invoice.field_evidence["total_amount"].page == 1

    codes = {flag.code for flag in flags}
    assert FlagCode.UNSUPPORTED_FIELD in codes
    assert FlagCode.MODEL_FLAG in codes


def test_normalize_invoice_reports_unparseable_values():
    model = ModelExtraction(issue_date="31/02/2025", total_amount="mil pesos", currency="$")
    invoice, flags = normalize_invoice(model)

    assert invoice.issue_date is None
    assert invoice.total_amount is None
    codes = {flag.code for flag in flags}
    assert FlagCode.INVALID_DATE in codes
    assert FlagCode.INVALID_FORMAT in codes
    assert FlagCode.UNKNOWN_CURRENCY in codes
