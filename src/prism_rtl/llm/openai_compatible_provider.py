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
            usage=_usage_from_openai_compatible(body),
            parsed=parsed,
            raw_summary="chat.completions json_object",
        )


def _usage_from_openai_compatible(body: dict[str, Any]) -> TokenUsageIR:
    usage = body.get("usage") or {}
    return TokenUsageIR(
        input_tokens=usage.get("prompt_tokens"),
        output_tokens=usage.get("completion_tokens"),
        total_tokens=usage.get("total_tokens"),
    )
