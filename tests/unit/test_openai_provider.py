from __future__ import annotations

import httpx
import pytest

from app.services.llm.base import ExtractionRequest, LLMTimeout, LLMUnavailable
from app.services.llm.openai_compat import OpenAICompatibleProvider


def request_for(text: str = "FACTURA A\nTotal: 100,00") -> ExtractionRequest:
    return ExtractionRequest(document_id="doc", pages=[text], text=text, truncated=False)


def provider(handler) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        base_url="https://llm.example/v1",
        api_key="test-key",
        model="test-model",
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),
    )


def test_successful_completion_is_parsed():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(
            200,
            json={
                "model": "test-model-2025",
                "choices": [{"message": {"content": '{"supplier_name": "ACME"}'}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30},
            },
        )

    response = provider(handler).extract(request_for())
    assert response.text == '{"supplier_name": "ACME"}'
    assert response.model == "test-model-2025"
    assert response.prompt_tokens == 120
    assert response.completion_tokens == 30
    assert response.latency_ms >= 0


@pytest.mark.parametrize("status_code", [429, 500, 503])
def test_retriable_statuses_become_unavailable(status_code):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, text="nope")

    with pytest.raises(LLMUnavailable):
        provider(handler).extract(request_for())


def test_client_errors_become_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="bad key")

    with pytest.raises(LLMUnavailable):
        provider(handler).extract(request_for())


def test_timeout_becomes_llm_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(LLMTimeout):
        provider(handler).extract(request_for())


def test_unexpected_shape_becomes_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True})

    with pytest.raises(LLMUnavailable):
        provider(handler).extract(request_for())


def test_empty_content_becomes_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "   "}}]})

    with pytest.raises(LLMUnavailable):
        provider(handler).extract(request_for())


def test_api_key_is_required():
    with pytest.raises(ValueError):
        OpenAICompatibleProvider(base_url="https://x", api_key="", model="m")
