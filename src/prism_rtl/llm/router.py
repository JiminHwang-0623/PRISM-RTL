from __future__ import annotations

import json
from typing import TypeVar

from prism_rtl.config import RunConfig
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.llm.anthropic_provider import AnthropicProvider
from prism_rtl.llm.openai_compatible_provider import OpenAICompatibleProvider
from prism_rtl.llm.openai_provider import OpenAIProvider
from prism_rtl.llm.prompt_profiles import profile_for
from prism_rtl.llm.types import ModelCallResultIR, StructuredPromptIR, TokenUsageIR

T = TypeVar("T", bound=PrismBaseModel)


class FakeStructuredProvider:
    provider = "fake"

    def __init__(self, model: str = "deterministic") -> None:
        self.model = model

    def call_structured(self, prompt: StructuredPromptIR, schema: type[T]) -> ModelCallResultIR[T]:
        parsed = schema.model_validate_json(prompt.metadata["fake_json"])
        return ModelCallResultIR[T](
            provider=self.provider,
            model=self.model,
            prompt_profile_version=prompt.prompt_profile_version,
            schema_name=prompt.schema_name,
            latency_ms=0,
            usage=TokenUsageIR(input_tokens=0, output_tokens=0, total_tokens=0),
            parsed=parsed,
            raw_summary="fake structured provider",
        )


class ProviderRouter:
    def __init__(self, config: RunConfig) -> None:
        self.config = config
        self.provider = self._make_provider()

    def call_structured(
        self,
        *,
        role: str,
        user_payload: dict[str, object],
        schema: type[T],
        fake_value: T | None = None,
    ) -> ModelCallResultIR[T]:
        profile = profile_for(self.config.provider, role)
        fake_json = fake_value.model_dump_json() if fake_value is not None else "{}"
        prompt = StructuredPromptIR(
            role=role,
            system=profile.system,
            user=json.dumps(user_payload, indent=2, sort_keys=True),
            schema_name=schema.__name__,
            prompt_profile_version=profile.version,
            metadata={"fake_json": fake_json},
        )
        return self.provider.call_structured(prompt, schema)

    def _make_provider(
        self,
    ) -> FakeStructuredProvider | OpenAIProvider | AnthropicProvider | OpenAICompatibleProvider:
        if self.config.provider == "openai":
            return OpenAIProvider(self.config.model)
        if self.config.provider == "anthropic":
            return AnthropicProvider(self.config.model)
        if self.config.provider == "local":
            if self.config.base_url is None:
                raise ValueError("local provider requires --base-url or PRISM_LOCAL_BASE_URL")
            return OpenAICompatibleProvider(self.config.model, self.config.base_url)
        return FakeStructuredProvider(self.config.model)
