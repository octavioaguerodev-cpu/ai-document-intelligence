from __future__ import annotations

from datetime import date
from decimal import Decimal

import pymupdf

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


def test_locator_does_not_highlight_the_address_for_an_invoice_number():
    """Regression: merged columns made the locator match the address.

    With ``get_text(sort=True)`` the Domicilio and Comprobante columns share a
    line. A 20-character prefix of that merged excerpt used to match the
    address; the number must be located instead.
    """
    excerpt = "Domicilio: Av. Corrientes 1234, CABA Comprobante Nro: 0001-00000123"
    invoice = Invoice(
        invoice_number="0001-00000123",
        supplier_name="ACME Servicios S.A.",
        field_evidence={"invoice_number": {"page": None, "excerpt": excerpt}},
    )
    data = make_pdf()

    with EvidenceLocator(data) as locator:
        locator.locate(invoice)

    evidence = invoice.field_evidence["invoice_number"]
    assert evidence.bbox is not None
    # The stored excerpt is the precise value, not the merged multi-column line.
    assert "Domicilio" not in (evidence.excerpt or "")
    assert evidence.excerpt == "0001-00000123"

    document = pymupdf.open(stream=data, filetype="pdf")
    try:
        expected = document[0].search_for("0001-00000123")[0]
        stored = pymupdf.Rect(evidence.bbox)
        assert abs(stored.x0 - expected.x0) < 1
        assert abs(stored.y0 - expected.y0) < 1
        assert "Domicilio" not in document[0].get_textbox(stored)
    finally:
        document.close()
