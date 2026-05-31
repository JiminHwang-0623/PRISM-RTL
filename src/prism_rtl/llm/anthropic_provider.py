from __future__ import annotations

import time
from typing import Any, TypeVar

from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.llm.types import ModelCallResultIR, StructuredPromptIR, TokenUsageIR

T = TypeVar("T", bound=PrismBaseModel)


class AnthropicProvider:
    provider = "anthropic"

    def __init__(self, model: str) -> None:
        self.model = model

    def call_structured(self, prompt: StructuredPromptIR, schema: type[T]) -> ModelCallResultIR[T]:
        from anthropic import Anthropic

        client: Any = Anthropic()
        started = time.perf_counter()
        system: str | list[dict[str, object]]
        if prompt.cache_control is None:
            system = prompt.system
        else:
            system = [
                {
                    "type": "text",
                    "text": prompt.system,
                    "cache_control": prompt.cache_control,
                }
            ]
        response: Any = client.messages.parse(
            model=self.model,
            max_tokens=4096,
            system=system,
            messages=[{"role": "user", "content": prompt.user}],
            output_format=schema,
        )
        parsed = getattr(response, "parsed_output", None)
        if parsed is None:
            raise ValueError("Anthropic response did not contain parsed_output")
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
            usage=_usage_from_anthropic(response),
            parsed=schema.model_validate(parsed),
            raw_summary="messages.parse",
        )


def _usage_from_anthropic(response: Any) -> TokenUsageIR:
    usage = getattr(response, "usage", None)
    if usage is None:
        return TokenUsageIR()
    input_tokens = getattr(usage, "input_tokens", None)
    output_tokens = getattr(usage, "output_tokens", None)
    cache_creation_input_tokens = getattr(usage, "cache_creation_input_tokens", None)
    cache_read_input_tokens = getattr(usage, "cache_read_input_tokens", None)
    total = None
    input_total = _sum_known(
        input_tokens,
        cache_creation_input_tokens,
        cache_read_input_tokens,
    )
    if input_total is not None and output_tokens is not None:
        total = input_total + output_tokens
    return TokenUsageIR(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total,
        cached_tokens=cache_read_input_tokens,
        cache_creation_input_tokens=cache_creation_input_tokens,
        cache_read_input_tokens=cache_read_input_tokens,
    )


def _sum_known(*values: int | None) -> int | None:
    if all(value is None for value in values):
        return None
    return sum(value or 0 for value in values)
