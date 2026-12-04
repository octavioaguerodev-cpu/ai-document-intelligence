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


def test_root_redirects_to_spa(tmp_path):
    app = create_app(build_settings(tmp_path))
    with TestClient(app) as client:
        response = client.get("/", follow_redirects=False)
        assert response.status_code == 307
        assert response.headers["location"] == "/app/"


def test_legacy_urls_redirect_to_spa(tmp_path):
    app = create_app(build_settings(tmp_path))
    with TestClient(app) as client:
        document = client.get("/documents/abc123", follow_redirects=False)
        assert document.status_code == 307
        assert document.headers["location"] == "/app/documents/abc123"

        metrics = client.get("/metrics", follow_redirects=False)
        assert metrics.status_code == 307
        assert metrics.headers["location"] == "/app/metrics"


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


def test_spa_session_endpoints(tmp_path):
    app = create_app(build_settings(tmp_path, auth_token="s3cret"))
    with TestClient(app) as client:
        state = client.get("/api/auth/session").json()
        assert state["required"] is True
        assert state["authenticated"] is False
        assert state["reviewer"] == "demo-reviewer"

        assert client.post("/api/auth/session", json={"token": "wrong"}).status_code == 401
        login = client.post("/api/auth/session", json={"token": "s3cret"})
        assert login.status_code == 200
        assert login.json()["authenticated"] is True
        assert "di_auth" in client.cookies

        assert client.get("/api/documents").status_code == 200

        logout = client.delete("/api/auth/session")
        assert logout.status_code == 200
        assert logout.json()["authenticated"] is False
        assert client.get("/api/documents").status_code == 401


def test_spa_shell_is_public_when_auth_is_enabled(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    app = create_app(build_settings(tmp_path, auth_token="s3cret", spa_dir=dist))
    with TestClient(app) as client:
        response = client.get("/app/", follow_redirects=False)
        assert response.status_code == 200
        assert "SPA" in response.text


def test_session_without_auth_configured_is_open(tmp_path):
    app = create_app(build_settings(tmp_path))
    with TestClient(app) as client:
        state = client.get("/api/auth/session").json()
        assert state["required"] is False
        assert state["authenticated"] is True
