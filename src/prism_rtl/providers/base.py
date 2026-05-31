from __future__ import annotations

from typing import Any, Protocol

from pydantic import Field

from prism_rtl.ir.agent_call import AgentCallIR
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.tool import ToolCallIR


class ProviderResponseIR(PrismBaseModel):
    call_id: str
    response_id: str | None = None
    message: str | None = None
    tool_calls: list[ToolCallIR] = Field(default_factory=list)
    parsed_artifact_json: str | None = None
    cached_input_tokens: int | None = Field(default=None, ge=0)


class ProviderRequestIR(PrismBaseModel):
    provider: str
    model: str
    endpoint: str
    body: dict[str, Any]
    metadata: dict[str, str] = Field(default_factory=dict)


class ProviderAdapter(Protocol):
    provider_name: str

    def build_request(self, call: AgentCallIR) -> ProviderRequestIR:
        """Render a provider-neutral call into a provider-native request body."""

    def create_response(self, call: AgentCallIR) -> ProviderResponseIR:
        """Create a provider response from a provider-neutral agent call."""
