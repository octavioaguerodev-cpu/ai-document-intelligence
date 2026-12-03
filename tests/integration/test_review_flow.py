from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient

from tests.conftest import make_pdf, upload

INCONSISTENT = Decimal("36305.00")


def create_doc(client: TestClient, pdf: bytes | None = None, **kwargs) -> str:
    response = upload(client, pdf if pdf is not None else make_pdf(), **kwargs)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def get(client: TestClient, doc_id: str) -> dict:
    response = client.get(f"/api/documents/{doc_id}")
    assert response.status_code == 200
    return response.json()


def test_blocking_error_prevents_approval(client):
    doc_id = create_doc(client, make_pdf(total=INCONSISTENT))
    detail = get(client, doc_id)
    assert detail["approvable"] is False
    assert any(flag["blocking"] for flag in detail["validation"]["flags"])

    response = client.post(f"/api/documents/{doc_id}/approve", json={})
    assert response.status_code == 422
    assert response.json()["detail"]["flags"]
    assert get(client, doc_id)["status"] == "needs_review"


def test_correction_then_approval(client):
    doc_id = create_doc(client, make_pdf(total=INCONSISTENT))

    saved = client.put(
        f"/api/documents/{doc_id}/review",
        json={"data": {"total_amount": "36300.00"}, "notes": "Se corrigió el total según el PDF."},
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["review"]["status"] == "pending"
    assert "total_amount" in body["review"]["corrected_fields"]
    assert body["effective_data"]["total_amount"] == "36300.00"
    assert body["approvable"] is True

    approved = client.post(f"/api/documents/{doc_id}/approve", json={"notes": "OK"})
    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "approved"
    assert body["review"]["status"] == "approved"
    assert body["review"]["reviewed_at"]
    events = [event["event_type"] for event in body["audit"]]
    assert "review_saved" in events and "approved" in events


def test_forced_approval_requires_a_written_reason(client):
    doc_id = create_doc(client, make_pdf(total=INCONSISTENT))

    missing = client.post(f"/api/documents/{doc_id}/approve", json={"force": True})
    assert missing.status_code == 409

    too_short = client.post(
        f"/api/documents/{doc_id}/approve",
        json={"force": True, "force_reason": "ok"},
    )
    assert too_short.status_code == 409

    forced = client.post(
        f"/api/documents/{doc_id}/approve",
        json={
            "force": True,
            "force_reason": "Diferencia de 5 pesos verificada contra el papel del proveedor.",
        },
    )
    assert forced.status_code == 200
    body = forced.json()
    assert body["status"] == "approved"
    events = {event["event_type"] for event in body["audit"]}
    assert "forced_approval" in events


def test_reject_flow(client):
    doc_id = create_doc(client)
    assert client.post(f"/api/documents/{doc_id}/reject", json={"reason": ""}).status_code == 409

    rejected = client.post(
        f"/api/documents/{doc_id}/reject", json={"reason": "No es una factura válida."}
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    assert client.post(f"/api/documents/{doc_id}/approve", json={}).status_code == 409


def test_retry_creates_a_new_attempt(client):
    doc_id = create_doc(client, make_pdf(total=INCONSISTENT))
    assert get(client, doc_id)["extraction"]["attempt_no"] == 1

    retried = client.post(f"/api/documents/{doc_id}/retry")
    assert retried.status_code == 202
    assert retried.json()["accepted"] is True

    detail = get(client, doc_id)
    assert detail["status"] == "needs_review"
    assert detail["extraction"]["attempt_no"] == 2
    events = {event["event_type"] for event in detail["audit"]}
    assert "retry_requested" in events


def test_retry_is_rejected_after_approval(client):
    doc_id = create_doc(client)
    assert client.post(f"/api/documents/{doc_id}/approve", json={}).status_code == 200
    assert client.post(f"/api/documents/{doc_id}/retry").status_code == 409


def test_corrections_validate_input(client):
    doc_id = create_doc(client)

    unknown = client.put(f"/api/documents/{doc_id}/review", json={"data": {"nope": 1}})
    assert unknown.status_code == 409

    invalid = client.put(
        f"/api/documents/{doc_id}/review", json={"data": {"total_amount": "mucho dinero"}}
    )
    assert invalid.status_code == 409


def test_corrections_are_blocked_after_approval(client):
    doc_id = create_doc(client)
    assert client.post(f"/api/documents/{doc_id}/approve", json={}).status_code == 200
    response = client.put(
        f"/api/documents/{doc_id}/review", json={"data": {"total_amount": "100.00"}}
    )
    assert response.status_code == 409


def test_export_contains_only_approved_and_escapes_formulas(client):
    approved_id = create_doc(client, make_pdf(number="0001-00000001"))
    pending_id = create_doc(client, make_pdf(number="0001-00000002"))

    client.put(
        f"/api/documents/{approved_id}/review",
        json={"data": {"supplier_name": '=HYPERLINK("http://evil.example")'}},
    )
    assert client.post(f"/api/documents/{approved_id}/approve", json={}).status_code == 200

    csv_response = client.get("/api/export.csv")
    assert csv_response.status_code == 200
    assert approved_id in csv_response.text
    assert pending_id not in csv_response.text
    assert "'=HYPERLINK" in csv_response.text

    payload = client.get("/api/export.json").json()
    assert payload["count"] == 1
    assert payload["records"][0]["document_id"] == approved_id


def test_api_normalizes_human_formatted_values(client):
    doc_id = create_doc(client, make_pdf(total=INCONSISTENT))

    response = client.put(
        f"/api/documents/{doc_id}/review",
        json={
            "data": {
                "total_amount": "36.300,00",
                "issue_date": "12/03/2025",
                "supplier_tax_id": "30712345689",
                "currency": "usd",
                "taxes": [{"tax_type": "IVA", "rate": "21", "amount": "6.300,00"}],
            }
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["effective_data"]
    assert data["total_amount"] == "36300.00"
    assert data["issue_date"] == "2025-03-12"
    assert data["supplier_tax_id"] == "30-71234568-9"
    assert data["currency"] == "USD"
    assert data["taxes"][0]["amount"] == "6300.00"


def test_api_rejects_unparseable_corrections(client):
    doc_id = create_doc(client)
    response = client.put(
        f"/api/documents/{doc_id}/review",
        json={"data": {"issue_date": "el martes", "total_amount": "36.300,00"}},
    )
    assert response.status_code == 409
    assert "date" in response.json()["detail"].lower()


def test_approve_with_corrections_is_atomic(client):
    doc_id = create_doc(client, make_pdf(total=INCONSISTENT))
    response = client.post(
        f"/api/documents/{doc_id}/approve",
        json={"data": {"total_amount": "36.300,00"}, "notes": "Corregido en un solo paso."},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "approved"
    assert body["effective_data"]["total_amount"] == "36300.00"
    assert "total_amount" in body["review"]["corrected_fields"]
