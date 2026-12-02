from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.factory import create_app
from scripts.generate_dataset import make_cuit
from scripts.invoice_pdf import DiscountSpec, InvoiceSpec, ItemSpec, TaxSpec, render_invoice


@pytest.fixture
def settings(tmp_path):
    return build_settings(tmp_path)


def build_settings(tmp_path, **overrides) -> Settings:
    values = {
        "database_url": f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        "storage_dir": tmp_path / "storage",
        "auto_create_schema": True,
        "secret_key": "test-secret-key",
        "llm_provider": "mock",
        "llm_model": "mock-rules-v1",
        "llm_max_retries": 0,
        "llm_retry_backoff_seconds": 0.0,
        "upload_rate_limit": 0,
        "auth_token": None,
        "environment": "test",
        "eval_report_path": tmp_path / "missing-report.json",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


VALID_CUIT = make_cuit("30", "71234568")


def make_pdf(
    *,
    supplier: str = "ACME Servicios S.A.",
    cuit: str | None = None,
    number: str = "0001-00000123",
    invoice_type: str = "Factura A",
    issue: date | None = date(2025, 3, 12),
    due: date | None = date(2025, 3, 26),
    currency: str = "ARS",
    net: Decimal = Decimal("30000.00"),
    tax_rate: Decimal | None = Decimal("21"),
    tax_amount: Decimal | None = None,
    total: Decimal = Decimal("36300.00"),
    discount: Decimal | None = None,
    items: list[ItemSpec] | None = None,
    notes: list[str] | None = None,
    layout: str = "classic",
    total_label: str = "Total a pagar",
    omit_total: bool = False,
    no_text: bool = False,
) -> bytes:
    if items is None:
        items = [
            ItemSpec(
                description="Servicio de hosting anual",
                quantity=Decimal("2"),
                unit_price=Decimal("15000.00"),
                amount=Decimal("30000.00"),
            )
        ]
    taxes: list[TaxSpec] = []
    if tax_rate is not None:
        taxes.append(
            TaxSpec(
                label="IVA",
                rate=tax_rate,
                amount=tax_amount if tax_amount is not None else (net * tax_rate / 100),
            )
        )
    discounts = [DiscountSpec("Descuento comercial", discount)] if discount is not None else []
    spec = InvoiceSpec(
        supplier=supplier,
        cuit=cuit if cuit is not None else VALID_CUIT,
        number=number,
        invoice_type=invoice_type,
        issue_date=issue,
        due_date=due,
        currency=currency,
        address="Av. Corrientes 1234, CABA",
        items=items,
        taxes=taxes,
        discounts=discounts,
        net=net,
        total=total,
        layout=layout,
        total_label=total_label,
        omit_total=omit_total,
        no_text=no_text,
        notes=notes or [],
    )
    return render_invoice(spec)


def upload(client: TestClient, pdf: bytes, *, filename: str = "invoice.pdf", content_type: str = "application/pdf"):
    return client.post(
        "/api/documents",
        files={"file": (filename, pdf, content_type)},
    )
