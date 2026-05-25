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


class StructuredPromptIR(PrismBaseModel):
    role: str
    system: str
    user: str
    schema_name: str
    prompt_profile_version: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModelCallResultIR(PrismBaseModel, Generic[T]):
    provider: str
    model: str
    prompt_profile_version: str
    schema_name: str
    latency_ms: int
    request_id: str | None = None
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
            "usage": self.usage.model_dump(mode="json"),
        }
