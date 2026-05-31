from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel

T = TypeVar("T", bound=PrismBaseModel)


class TokenUsageIR(PrismBaseModel):
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    cached_tokens: int | None = Field(default=None, ge=0)
    cache_creation_input_tokens: int | None = Field(default=None, ge=0)
    cache_read_input_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)

    @property
    def billable_input_tokens(self) -> int | None:
        if self.input_tokens is None:
            return None
        cached = self.cached_tokens or 0
        return max(self.input_tokens - cached, 0)


class StructuredPromptIR(PrismBaseModel):
    role: str
    system: str
    user: str
    schema_name: str
    prompt_profile_version: str
    prompt_cache_key: str | None = None
    cache_control: dict[str, str] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModelCallResultIR(PrismBaseModel, Generic[T]):
    provider: str
    model: str
    prompt_profile_version: str
    schema_name: str
    latency_ms: int
    request_id: str | None = None
    prompt_cache_key: str | None = None
    cache_control: dict[str, str] | None = None
    prompt_metadata: dict[str, Any] = Field(default_factory=dict)
    usage: TokenUsageIR = Field(default_factory=TokenUsageIR)
    parsed: T
    raw_summary: str = ""

    def telemetry_payload(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "model": self.model,
            "prompt_profile_version": self.prompt_profile_version,
            "schema_name": self.schema_name,
            "latency_ms": self.latency_ms,
            "request_id": self.request_id,
            "prompt_cache_key": self.prompt_cache_key,
            "cache_control": self.cache_control,
            "prompt_metadata": _telemetry_metadata(self.prompt_metadata),
            "usage": self.usage.model_dump(mode="json"),
        }


def _telemetry_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in metadata.items() if key != "fake_json"}
