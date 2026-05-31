from __future__ import annotations

import json
import os
import time
from typing import Any, TypeVar

import httpx

from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.llm.types import ModelCallResultIR, StructuredPromptIR, TokenUsageIR

T = TypeVar("T", bound=PrismBaseModel)


class OpenAICompatibleProvider:
    provider = "local"

    def __init__(self, model: str, base_url: str) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")

    def call_structured(self, prompt: StructuredPromptIR, schema: type[T]) -> ModelCallResultIR[T]:
        started = time.perf_counter()
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": prompt.system},
                {
                    "role": "user",
                    "content": (
                        f"{prompt.user}\n\nReturn JSON matching schema {prompt.schema_name}."
                    ),
                },
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {os.getenv('PRISM_LOCAL_API_KEY', 'local')}"}
        with httpx.Client(timeout=120) as client:
            response = client.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            )
            response.raise_for_status()
        body: dict[str, Any] = response.json()
        content = body["choices"][0]["message"]["content"]
        parsed = schema.model_validate(json.loads(content))
        return ModelCallResultIR[T](
            provider=self.provider,
            model=self.model,
            prompt_profile_version=prompt.prompt_profile_version,
            schema_name=prompt.schema_name,
            latency_ms=int((time.perf_counter() - started) * 1000),
            request_id=body.get("id"),
            prompt_cache_key=prompt.prompt_cache_key,
            cache_control=prompt.cache_control,
            prompt_metadata=prompt.metadata,
            usage=_usage_from_openai_compatible(body),
            parsed=parsed,
            raw_summary="chat.completions json_object",
        )


def _usage_from_openai_compatible(body: dict[str, Any]) -> TokenUsageIR:
    raw_usage = body.get("usage")
    usage = raw_usage if isinstance(raw_usage, dict) else {}
    details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    completion_details = (
        usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
    )
    return TokenUsageIR(
        input_tokens=_first_int(usage.get("prompt_tokens"), usage.get("input_tokens")),
        output_tokens=_first_int(usage.get("completion_tokens"), usage.get("output_tokens")),
        total_tokens=_first_int(usage.get("total_tokens")),
        cached_tokens=details.get("cached_tokens") if isinstance(details, dict) else None,
        reasoning_tokens=completion_details.get("reasoning_tokens")
        if isinstance(completion_details, dict)
        else None,
    )


def _first_int(*values: object) -> int | None:
    for value in values:
        if isinstance(value, int):
            return value
    return None
