from __future__ import annotations

from fastapi.testclient import TestClient

from app.factory import create_app
from tests.conftest import build_settings


def test_spa_is_served_with_history_fallback(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>SPA-BUILD</body></html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('spa')", encoding="utf-8")

    app = create_app(build_settings(tmp_path, spa_dir=dist))
    with TestClient(app) as client:
        root = client.get("/app/")
        assert root.status_code == 200
        assert "SPA-BUILD" in root.text

        deep_link = client.get("/app/documents/abc123")
        assert deep_link.status_code == 200
        assert "SPA-BUILD" in deep_link.text

        asset = client.get("/app/assets/app.js")
        assert asset.status_code == 200
        assert "spa" in asset.text

        redirect = client.get("/app", follow_redirects=False)
        assert redirect.status_code == 307
        assert redirect.headers["location"] == "/app/"


def test_spa_does_not_escape_the_dist_directory(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>SPA</html>", encoding="utf-8")

    app = create_app(build_settings(tmp_path, spa_dir=dist))
    with TestClient(app) as client:
        response = client.get("/app/..%2F..%2Fetc%2Fpasswd")
        assert response.status_code in {200, 404}
        if response.status_code == 200:
            assert "SPA" in response.text


def test_spa_returns_503_when_not_built(tmp_path):
    app = create_app(build_settings(tmp_path, spa_dir=tmp_path / "missing"))
    with TestClient(app) as client:
        response = client.get("/app/")
        assert response.status_code == 503
        assert "not built" in response.text.lower()
