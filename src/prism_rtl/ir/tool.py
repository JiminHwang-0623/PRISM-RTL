from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import ConfigDict, Field

from prism_rtl.ir.base import PrismBaseModel, PrismStrEnum, utc_now


class ToolSideEffect(PrismStrEnum):
    READ = "read"
    WRITE = "write"
    SHELL = "shell"
    NETWORK = "network"
    LICENSED_EDA = "licensed_eda"
    HUMAN = "human"


class ToolConcurrency(PrismStrEnum):
    PARALLEL_SAFE = "parallel_safe"
    SERIAL = "serial"
    EXCLUSIVE = "exclusive"


class ToolSpecIR(PrismBaseModel):
    name: str
    aliases: list[str] = Field(default_factory=list)
    search_hint: str | None = None
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] = Field(default_factory=dict)
    side_effects: list[ToolSideEffect] = Field(default_factory=list)
    concurrency: ToolConcurrency = ToolConcurrency.SERIAL
    read_only: bool = False
    destructive: bool = False
    open_world: bool = False
    requires_permission: bool = False
    timeout_seconds: int | None = Field(default=None, ge=1)
    max_result_chars: int = Field(default=20_000, ge=1)
    artifact_policy: Literal["inline", "persist_large", "always_persist"] = "persist_large"
    prompt_cache_group: str = "builtin"
    defer_loading: bool = False
    always_load: bool = False

    def matches(self, name: str) -> bool:
        return self.name == name or name in self.aliases


class ToolCallIR(PrismBaseModel):
    tool_call_id: str
    tool_name: str
    arguments: dict[str, Any]
    requested_by_call_id: str
    reason: str = ""


ToolExecutionStatus = Literal[
    "succeeded",
    "failed",
    "denied",
    "invalid",
    "unknown_tool",
]


class ToolExecutionIR(PrismBaseModel):
    execution_id: str
    run_id: str
    tool_call_id: str
    requested_tool_name: str
    resolved_tool_name: str | None = None
    status: ToolExecutionStatus
    ok: bool
    input_hash: str
    result_hash: str | None = None
    summary: str
    side_effects: list[str] = Field(default_factory=list)
    concurrency: str | None = None
    read_only: bool = False
    destructive: bool = False
    open_world: bool = False
    requires_permission: bool = False
    permission_decision: dict[str, Any] | None = None
    artifact_policy: str | None = None
    artifact_ids: list[str] = Field(default_factory=list)
    error_kind: str | None = None
    runboard_transaction_id: str | None = None
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime = Field(default_factory=utc_now)


class ToolResultIR(PrismBaseModel):
    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        use_enum_values=True,
        str_strip_whitespace=False,
    )

    tool_call_id: str
    tool_name: str
    ok: bool
    summary: str
    content: str | None = None
    artifact_ids: list[str] = Field(default_factory=list)
    metrics: dict[str, int | float | str] = Field(default_factory=dict)
    error_kind: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
