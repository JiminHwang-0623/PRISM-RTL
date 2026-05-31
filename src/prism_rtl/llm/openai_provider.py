from __future__ import annotations

import time
from typing import Any, TypeVar

from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.llm.types import ModelCallResultIR, StructuredPromptIR, TokenUsageIR

T = TypeVar("T", bound=PrismBaseModel)


class OpenAIProvider:
    provider = "openai"

    def __init__(self, model: str) -> None:
        self.model = model

    def call_structured(self, prompt: StructuredPromptIR, schema: type[T]) -> ModelCallResultIR[T]:
        from openai import OpenAI

        client: Any = OpenAI()
        started = time.perf_counter()
        request: dict[str, object] = {
            "model": self.model,
            "input": [
                {"role": "system", "content": prompt.system},
                {"role": "user", "content": prompt.user},
            ],
            "text_format": schema,
        }
        if prompt.prompt_cache_key is not None:
            request["prompt_cache_key"] = prompt.prompt_cache_key
        metadata = _string_metadata(prompt.metadata)
        if metadata:
            request["metadata"] = metadata
        response: Any = client.responses.parse(**request)
        parsed = _extract_openai_parsed(response, schema)
        return ModelCallResultIR[T](
            provider=self.provider,
            model=self.model,
            prompt_profile_version=prompt.prompt_profile_version,
            schema_name=prompt.schema_name,
            latency_ms=int((time.perf_counter() - started) * 1000),
            request_id=getattr(response, "id", None),
            prompt_cache_key=prompt.prompt_cache_key,
            cache_control=prompt.cache_control,
            prompt_metadata=prompt.metadata,
            usage=_usage_from_openai(response),
            parsed=parsed,
            raw_summary="responses.parse",
        )


def _extract_openai_parsed(response: Any, schema: type[T]) -> T:
    direct = getattr(response, "output_parsed", None)
    if direct is not None:
        return schema.model_validate(direct)
    for output in getattr(response, "output", []):
        for item in getattr(output, "content", []):
            parsed = getattr(item, "parsed", None)
            if parsed is not None:
                return schema.model_validate(parsed)
    raise ValueError("OpenAI response did not contain a parsed structured output")


def _usage_from_openai(response: Any) -> TokenUsageIR:
    usage = getattr(response, "usage", None)
    if usage is None:
        return TokenUsageIR()
    input_tokens = _first_int(
        getattr(usage, "input_tokens", None),
        getattr(usage, "prompt_tokens", None),
    )
    output_tokens = _first_int(
        getattr(usage, "output_tokens", None),
        getattr(usage, "completion_tokens", None),
    )
    total_tokens = _first_int(getattr(usage, "total_tokens", None))
    details = getattr(usage, "input_tokens_details", None) or getattr(
        usage, "prompt_tokens_details", None
    )
    cached_tokens = getattr(details, "cached_tokens", None) if details is not None else None
    output_details = getattr(usage, "output_tokens_details", None) or getattr(
        usage, "completion_tokens_details", None
    )
    reasoning_tokens = (
        getattr(output_details, "reasoning_tokens", None) if output_details is not None else None
    )
    return TokenUsageIR(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cached_tokens=cached_tokens,
        reasoning_tokens=reasoning_tokens,
    )


def _first_int(*values: object) -> int | None:
    for value in values:
        if isinstance(value, int):
            return value
    return None


def _string_metadata(metadata: dict[str, Any]) -> dict[str, str]:
    compact: dict[str, str] = {}
    for key, value in metadata.items():
        if value is None or key == "fake_json":
            continue
        if isinstance(value, str):
            compact[key] = value[:512]
        else:
            compact[key] = str(value)[:512]
    return compact
