from __future__ import annotations

from fastapi.testclient import TestClient

from app.factory import create_app
from tests.conftest import build_settings


def test_seed_demo_on_start(tmp_path):
    settings = build_settings(tmp_path, seed_demo_on_start=True)
    app = create_app(settings)

    with TestClient(app) as client:
        listing = client.get("/api/documents", params={"limit": 50}).json()
        assert listing["total"] == 4
        statuses = {item["status"] for item in listing["items"]}
        assert statuses == {"needs_review"}
        assert any(item["needs_ocr"] for item in listing["items"])


def test_seed_demo_does_not_duplicate_on_restart(tmp_path):
    settings = build_settings(tmp_path, seed_demo_on_start=True)
    first = create_app(settings)
    with TestClient(first) as client:
        assert client.get("/api/documents").json()["total"] == 4

    # A new app against the same database must not seed again.
    second = create_app(settings)
    with TestClient(second) as client:
        assert client.get("/api/documents").json()["total"] == 4
