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
ContextSliceKind = Literal["stable_prefix", "dynamic_suffix", "tool_catalog", "runboard"]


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
    state_strategy: str = ""
    context_layout: list[str] = Field(default_factory=list)
    tool_policy: list[str] = Field(default_factory=list)
    cache_telemetry_fields: list[str] = Field(default_factory=list)
    official_doc_refs: list[str] = Field(default_factory=list)
    known_failure_modes: list[str] = Field(default_factory=list)


class ContextSliceIR(PrismBaseModel):
    slice_id: str
    kind: ContextSliceKind
    block_ids: list[str] = Field(default_factory=list)
    stable: bool
    cacheable: bool
    content_hash: str
    token_estimate: int = Field(default=0, ge=0)
    metadata: dict[str, str] = Field(default_factory=dict)


class PromptCachePlanIR(PrismBaseModel):
    stable_slice_id: str
    dynamic_slice_id: str
    prompt_cache_key: str | None = None
    cache_control_slice_ids: list[str] = Field(default_factory=list)
    cache_strategy: str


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
    context_slices: list[ContextSliceIR] = Field(default_factory=list)
    cache_plan: PromptCachePlanIR | None = None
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

    @property
    def context_slice_ids(self) -> list[str]:
        return [slice_.slice_id for slice_ in self.context_slices]

    def provider_request_metadata(self) -> dict[str, str]:
        metadata = {
            "call_id": self.call_id,
            "run_id": self.run_id,
            "role": str(self.role),
            "mode": str(self.mode),
            "stable_prefix_hash": self.stable_prefix_hash,
            "dynamic_suffix_hash": self.dynamic_suffix_hash,
        }
        if self.context_slices:
            metadata["context_slice_ids"] = ",".join(self.context_slice_ids)
        if self.cache_plan is not None:
            metadata["stable_context_slice_id"] = self.cache_plan.stable_slice_id
            metadata["dynamic_context_slice_id"] = self.cache_plan.dynamic_slice_id
            metadata["cache_strategy"] = self.cache_plan.cache_strategy
        if self.prompt_cache_key is not None:
            metadata["prompt_cache_key"] = self.prompt_cache_key
        if self.previous_response_id is not None:
            metadata["previous_response_id"] = self.previous_response_id
        return metadata
