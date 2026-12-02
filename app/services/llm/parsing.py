"""Robust parsing of model output.

Models wrap JSON in fences, add prose, or emit trailing commas. We accept the
common recoverable cases and fail loudly (``LLMInvalidOutput``) otherwise so
the orchestrator can retry once and then route to human review.
"""

from __future__ import annotations

import json
import re

from pydantic import ValidationError

from app.domain import ModelExtraction
from app.services.llm.base import LLMInvalidOutput

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json_object(text: str) -> dict[str, object]:
    if text is None:
        raise LLMInvalidOutput("empty response")

    candidate = text.strip()
    if not candidate:
        raise LLMInvalidOutput("empty response")

    fence = _FENCE.search(candidate)
    if fence:
        candidate = fence.group(1).strip()

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start == -1 or end <= start:
            raise LLMInvalidOutput("response does not contain a JSON object") from None
        snippet = candidate[start : end + 1]
        try:
            parsed = json.loads(snippet)
        except json.JSONDecodeError as exc:
            # One retry after removing the most common model defect.
            repaired = re.sub(r",\s*([}\]])", r"\1", snippet)
            try:
                parsed = json.loads(repaired)
            except json.JSONDecodeError:
                raise LLMInvalidOutput(f"malformed JSON: {exc.msg} at position {exc.pos}") from None
    if not isinstance(parsed, dict):
        raise LLMInvalidOutput("response JSON is not an object")
    return parsed


def parse_extraction(text: str) -> ModelExtraction:
    payload = extract_json_object(text)
    try:
        return ModelExtraction.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {"msg": "invalid payload", "loc": ()}
        location = ".".join(str(part) for part in first.get("loc", ()))
        raise LLMInvalidOutput(
            f"schema validation failed at {location or '<root>'}: {first['msg']}"
        ) from None
