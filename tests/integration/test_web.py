from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient

from tests.conftest import make_pdf


def upload_via_form(client: TestClient, pdf: bytes) -> str:
    response = client.post(
        "/documents",
        files={"file": ("factura.pdf", pdf, "application/pdf")},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    return response.headers["location"]


def test_index_renders_upload_form(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Subir y procesar" in response.text
    assert 'enctype="multipart/form-data"' in response.text


def test_web_upload_and_review_page(client):
    location = upload_via_form(client, make_pdf())
    page = client.get(location)
    assert page.status_code == 200
    assert "ACME Servicios S.A." in page.text
    assert "Guardar correcciones" in page.text


def test_review_page_shows_blocking_flags_and_totals(client):
    location = upload_via_form(client, make_pdf(total=Decimal("36305.00")))
    page = client.get(location)
    assert "Hallazgos de validación" in page.text
    assert "bloqueante" in page.text
    assert "total_mismatch" in page.text
    assert "Control de totales" in page.text


def test_web_correction_and_approval_flow(client):
    location = upload_via_form(client, make_pdf(total=Decimal("36305.00")))
    doc_id = location.split("/documents/")[1].split("?")[0]

    form = {
        "supplier_name": "ACME Servicios S.A.",
        "supplier_tax_id": "30-71234568-9",
        "invoice_number": "0001-00000123",
        "invoice_type": "Factura A",
        "issue_date": "2025-03-12",
        "due_date": "2025-03-26",
        "currency": "ARS",
        "net_amount": "30000.00",
        "total_amount": "36300.00",
        "notes": "",
    }
    saved = client.post(f"/documents/{doc_id}/review", data=form, follow_redirects=False)
    assert saved.status_code == 303

    approved = client.post(f"/documents/{doc_id}/approve", data=form, follow_redirects=False)
    assert approved.status_code == 303

    page = client.get(f"/documents/{doc_id}")
    assert "Aprobado" in page.text
    assert "class=\"pill status-approved\"" in page.text


def test_web_reject_flow(client):
    location = upload_via_form(client, make_pdf())
    doc_id = location.split("/documents/")[1].split("?")[0]

    rejected = client.post(
        f"/documents/{doc_id}/reject",
        data={"reason": "El comprobante no corresponde."},
        follow_redirects=False,
    )
    assert rejected.status_code == 303
    assert "Rechazado" in client.get(f"/documents/{doc_id}").text


def test_web_retry_flow(client):
    location = upload_via_form(client, make_pdf())
    doc_id = location.split("/documents/")[1].split("?")[0]
    retried = client.post(f"/documents/{doc_id}/retry", follow_redirects=False)
    assert retried.status_code == 303
    page = client.get(f"/documents/{doc_id}")
    assert page.status_code == 200


def test_metrics_page(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "Métricas y evaluación" in response.text
    assert "Sin reporte de evaluación" in response.text


def test_not_found_page(client):
    response = client.get("/documents/nope")
    assert response.status_code == 404
    assert "404" in response.text


def test_status_filter(client):
    upload_via_form(client, make_pdf())
    response = client.get("/?status=needs_review")
    assert response.status_code == 200
    assert "factura.pdf" in response.text
