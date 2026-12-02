from __future__ import annotations

from fastapi.testclient import TestClient

from app.factory import create_app
from tests.conftest import build_settings, make_pdf


def test_api_requires_bearer_token(tmp_path):
    app = create_app(build_settings(tmp_path, auth_token="s3cret"))
    with TestClient(app) as client:
        assert client.get("/api/documents").status_code == 401
        assert client.get("/api/documents", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert (
            client.get("/api/documents", headers={"Authorization": "Bearer s3cret"}).status_code
            == 200
        )
        assert client.get("/healthz").status_code == 200
        assert client.get("/api/docs").status_code == 200


def test_web_redirects_to_login_and_sets_cookie(tmp_path):
    app = create_app(build_settings(tmp_path, auth_token="s3cret"))
    with TestClient(app) as client:
        redirect = client.get("/", follow_redirects=False)
        assert redirect.status_code == 303
        assert "/login" in redirect.headers["location"]

        bad = client.post("/login", data={"token": "nope", "next": "/"})
        assert bad.status_code == 401

        login = client.post(
            "/login", data={"token": "s3cret", "next": "/"}, follow_redirects=False
        )
        assert login.status_code == 303
        assert client.get("/").status_code == 200


def test_authenticated_upload_works(tmp_path):
    app = create_app(build_settings(tmp_path, auth_token="s3cret"))
    with TestClient(app) as client:
        headers = {"Authorization": "Bearer s3cret"}
        response = client.post(
            "/api/documents",
            files={"file": ("factura.pdf", make_pdf(), "application/pdf")},
            headers=headers,
        )
        assert response.status_code == 201
        doc_id = response.json()["id"]
        detail = client.get(f"/api/documents/{doc_id}", headers=headers).json()
        assert client.get(detail["pdf_url"], headers=headers).status_code == 200
