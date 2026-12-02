"""Adapter for any OpenAI-compatible chat completions API.

Tested against the documented ``/chat/completions`` contract (OpenAI, and
compatible gateways). It deliberately knows nothing about invoices: it sends
messages and returns text.
"""

from __future__ import annotations

import time

import httpx

from app.services.llm.base import (
    ExtractionRequest,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
)
from app.services.llm.prompts import build_messages


class OpenAICompatibleProvider:
    name = "openai"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
        temperature: float = 0.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("An API key is required for the OpenAI-compatible provider.")
        self.model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._timeout = timeout_seconds
        self._temperature = temperature
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            headers={"Authorization": f"Bearer {api_key}"},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def extract(self, request: ExtractionRequest) -> LLMResponse:
        started = time.perf_counter()
        payload = {
            "model": self.model,
            "temperature": self._temperature,
            "messages": build_messages(request),
            "response_format": {"type": "json_object"},
        }
        try:
            response = self._client.post(self._url, json=payload)
        except httpx.TimeoutException as exc:
            raise LLMTimeout("The provider did not answer in time.") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"Provider request failed: {exc}") from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise LLMUnavailable(f"Provider returned HTTP {response.status_code}.")
        if response.status_code >= 400:
            raise LLMUnavailable(
                f"Provider rejected the request (HTTP {response.status_code}): "
                f"{response.text[:200]}"
            )

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailable("Provider returned an unexpected response shape.") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMUnavailable("Provider returned an empty message.")

        usage = body.get("usage") or {}
        return LLMResponse(
            text=content,
            provider=self.name,
            model=body.get("model") or self.model,
            latency_ms=int((time.perf_counter() - started) * 1000),
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        )
