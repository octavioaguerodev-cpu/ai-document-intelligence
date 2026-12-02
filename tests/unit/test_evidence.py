from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.domain import Invoice
from app.services.evidence import EvidenceLocator
from tests.conftest import make_pdf


def test_locator_finds_amounts_dates_and_supplier():
    invoice = Invoice(
        supplier_name="ACME Servicios S.A.",
        invoice_number="0001-00000123",
        issue_date=date(2025, 3, 12),
        total_amount=Decimal("36300.00"),
        currency="ARS",
    )
    with EvidenceLocator(make_pdf()) as locator:
        locator.locate(invoice)

    assert invoice.field_evidence["supplier_name"].page == 1
    assert invoice.field_evidence["total_amount"].page == 1
    total = invoice.field_evidence["total_amount"]
    assert total.bbox and len(total.bbox) == 4
    assert invoice.field_evidence["issue_date"].page == 1


def test_locator_ignores_values_not_in_the_document():
    invoice = Invoice(supplier_name="Proveedor Inexistente S.A.", total_amount=Decimal("999999.00"))
    with EvidenceLocator(make_pdf()) as locator:
        locator.locate(invoice)

    assert "supplier_name" not in invoice.field_evidence
    assert "total_amount" not in invoice.field_evidence


def test_locator_prefers_the_model_page_when_searching():
    invoice = Invoice(
        total_amount=Decimal("36300.00"),
        field_evidence={"total_amount": {"page": 1, "excerpt": "Total a pagar: 36.300,00"}},
    )
    with EvidenceLocator(make_pdf()) as locator:
        locator.locate(invoice)
    assert invoice.field_evidence["total_amount"].page == 1
    assert invoice.field_evidence["total_amount"].bbox
