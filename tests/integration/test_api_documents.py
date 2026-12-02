from __future__ import annotations

import re
from decimal import Decimal

import pymupdf
from fastapi.testclient import TestClient

from app.config import Settings
from app.factory import create_app
from tests.conftest import build_settings, make_pdf, upload
from tests.helpers import encrypted_pdf


def create_doc(client: TestClient, pdf: bytes | None = None, **kwargs) -> str:
    response = upload(client, pdf if pdf is not None else make_pdf(), **kwargs)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_upload_processes_synchronously_in_tests(client):
    response = upload(client, make_pdf())
    assert response.status_code == 201
    body = response.json()
    assert body["duplicate"] is False

    detail = client.get(f"/api/documents/{body['id']}").json()
    assert detail["status"] == "needs_review"
    assert detail["effective_data"]["supplier_name"] == "ACME Servicios S.A."
    assert detail["effective_data"]["total_amount"] == "36300.00"
    assert detail["extraction"]["schema_valid"] is True
    assert detail["validation"]["totals"]["difference"] == "0.00"
    assert detail["approvable"] is True
    assert detail["pdf_url"].startswith("/api/documents/")
    assert detail["page_links"]


def test_duplicate_upload_returns_existing_document(client):
    pdf = make_pdf()
    first = upload(client, pdf)
    assert first.status_code == 201

    second = upload(client, pdf, filename="otro-nombre.pdf")
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["id"] == first.json()["id"]


def test_upload_rejects_non_pdf(client):
    response = upload(client, b"<html>not a pdf</html>", filename="x.html", content_type="text/html")
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "invalid_type"


def test_upload_rejects_empty_file(client):
    response = upload(client, b"", filename="empty.pdf")
    assert response.status_code == 400


def test_upload_rejects_oversized_file(client, app):
    app.state.ctx.settings.max_upload_bytes = 500
    response = upload(client, make_pdf())
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "file_too_large"


def test_upload_rejects_corrupt_pdf(client):
    response = upload(client, b"%PDF-1.7\nnot really a pdf", filename="broken.pdf")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "corrupt_pdf"


def test_upload_rejects_encrypted_pdf(client, tmp_path):
    response = upload(client, encrypted_pdf(tmp_path), filename="secret.pdf")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "encrypted_pdf"


def test_upload_rejects_too_many_pages(client, app):
    app.state.ctx.settings.max_pages = 1
    document = pymupdf.open()
    for _ in range(2):
        document.new_page().insert_text((72, 72), "Factura de prueba")
    payload = document.tobytes()
    document.close()

    response = upload(client, payload, filename="two-pages.pdf")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "too_many_pages"


def test_upload_rate_limit(tmp_path):
    settings = build_settings(tmp_path, upload_rate_limit=2)
    app = create_app(settings)
    with TestClient(app) as limited:
        assert upload(limited, make_pdf()).status_code == 201
        assert upload(limited, make_pdf(number="0001-00000002")).status_code == 201
        blocked = upload(limited, make_pdf(number="0001-00000003"))
        assert blocked.status_code == 429


def test_signed_file_and_page_endpoints(client):
    doc_id = create_doc(client)
    detail = client.get(f"/api/documents/{doc_id}").json()

    file_response = client.get(detail["pdf_url"])
    assert file_response.status_code == 200
    assert file_response.headers["content-type"] == "application/pdf"
    assert file_response.content.startswith(b"%PDF")

    tampered = detail["pdf_url"][:-1] + ("0" if detail["pdf_url"][-1] != "0" else "1")
    assert client.get(tampered).status_code == 403

    page_url = next(iter(detail["page_links"].values()))
    page = client.get(page_url)
    assert page.status_code == 200
    assert page.headers["content-type"] == "image/png"
    assert page.content.startswith(b"\x89PNG")

    expired = re.sub(r"exp=\d+", "exp=0", detail["pdf_url"])
    assert client.get(expired).status_code == 403


def test_list_and_filters(client):
    create_doc(client, make_pdf(number="0001-00000001"))
    create_doc(client, make_pdf(number="0001-00000002", total=Decimal("36305.00")))

    listing = client.get("/api/documents").json()
    assert listing["total"] == 2
    assert len(listing["items"]) == 2

    approved = client.get("/api/documents", params={"status": "approved"}).json()
    assert approved["total"] == 0

    assert client.get("/api/documents", params={"status": "bogus"}).status_code == 422
    assert client.get("/api/documents", params={"limit": 500}).json()["limit"] == 200


def test_unknown_document_is_404(client):
    assert client.get("/api/documents/does-not-exist").status_code == 404


def test_metrics_endpoint(client):
    doc_id = create_doc(client)
    body = client.get("/api/metrics").json()
    assert body["operational"]["documents_total"] == 1
    assert body["operational"]["documents_by_status"]["needs_review"] == 1
    assert body["provider"]["name"] == "mock"
    assert body["evaluation"] is None
    assert client.get(f"/api/documents/{doc_id}/audit").json()


def test_healthz(client):
    body = client.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"


def test_export_empty(client):
    response = client.get("/api/export.csv")
    assert response.status_code == 200
    assert response.text.strip().startswith("document_id")


def test_settings_defaults_are_safe():
    settings = Settings()
    assert settings.auth_token is None
    assert settings.max_upload_bytes <= 10 * 1024 * 1024
