from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(slots=True)
class ExtractionRequest:
    document_id: str
    pages: list[str]
    text: str
    truncated: bool


@dataclass(slots=True)
class LLMResponse:
    text: str
    provider: str
    model: str
    latency_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0


class LLMError(Exception):
    """Base class for provider failures."""

    code = "llm_error"


class LLMTimeout(LLMError):
    code = "llm_timeout"


class LLMUnavailable(LLMError):
    code = "llm_unavailable"


class LLMInvalidOutput(LLMError):
    """The provider replied, but not with a usable extraction."""

    code = "llm_invalid_output"


class LLMProvider(Protocol):
    name: str
    model: str

    def extract(self, request: ExtractionRequest) -> LLMResponse: ...
