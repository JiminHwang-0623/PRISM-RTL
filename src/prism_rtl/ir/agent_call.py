from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel, stable_json_hash
from prism_rtl.ir.stages import AgentMode, AgentRole

ProviderName = Literal["openai", "anthropic", "local", "fake"]
PromptBlockKind = Literal[
    "identity",
    "provider_profile",
    "role_contract",
    "mode_contract",
    "stage_machine",
    "ir_schema",
    "tool_namespace",
    "tool_schema",
    "runboard_slice",
    "work_order",
    "evidence",
    "conversation",
    "user_request",
]


class PromptBlockIR(PrismBaseModel):
    block_id: str
    kind: PromptBlockKind
    content: str
    stable: bool
    cacheable: bool = True
    provenance: Literal["official_docs", "prism", "project", "runtime", "tool"] = "prism"


class PromptProfileIR(PrismBaseModel):
    profile_id: str
    provider: ProviderName
    model_family: str
    rendering_style: str
    structured_output_strategy: str
    tool_schema_strategy: str
    cache_strategy: str
    known_failure_modes: list[str] = Field(default_factory=list)


class ProviderCapabilityIR(PrismBaseModel):
    provider: ProviderName
    model: str
    supports_tools: bool = True
    supports_structured_outputs: bool = True
    supports_prompt_cache_key: bool = False
    supports_cache_control: bool = False
    supports_previous_response_id: bool = False
    supports_tool_search: bool = False


class AgentCallIR(PrismBaseModel):
    call_id: str
    run_id: str
    role: AgentRole
    mode: AgentMode
    provider: ProviderName
    model: str
    profile: PromptProfileIR
    capabilities: ProviderCapabilityIR
    stable_prefix: list[PromptBlockIR]
    dynamic_suffix: list[PromptBlockIR]
    tool_names: list[str] = Field(default_factory=list)
    output_schema: str
    prompt_cache_key: str | None = None
    previous_response_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def stable_prefix_hash(self) -> str:
        return stable_json_hash([block.model_dump(mode="json") for block in self.stable_prefix])

    @property
    def dynamic_suffix_hash(self) -> str:
        return stable_json_hash([block.model_dump(mode="json") for block in self.dynamic_suffix])

    def provider_request_metadata(self) -> dict[str, str]:
        metadata = {
            "call_id": self.call_id,
            "run_id": self.run_id,
            "role": str(self.role),
            "mode": str(self.mode),
            "stable_prefix_hash": self.stable_prefix_hash,
            "dynamic_suffix_hash": self.dynamic_suffix_hash,
        }
        if self.prompt_cache_key is not None:
            metadata["prompt_cache_key"] = self.prompt_cache_key
        if self.previous_response_id is not None:
            metadata["previous_response_id"] = self.previous_response_id
        return metadata
