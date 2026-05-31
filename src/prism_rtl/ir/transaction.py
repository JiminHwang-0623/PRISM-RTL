from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from prism_rtl.ir.anchors import ArtifactAnchorIR
from prism_rtl.ir.base import PrismBaseModel, stable_json_hash, utc_now
from prism_rtl.ir.evidence import FailureCardIR, ToolRunEvidenceIR
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanIR
from prism_rtl.ir.program import ProgramAnalysisIR
from prism_rtl.ir.repair import RepairAttemptIR
from prism_rtl.ir.routing import RoleRoutingDecisionIR

AgentRole = Literal[
    "team_leader",
    "program_analyzer",
    "contract_resolver",
    "microarchitecture_planner",
    "rtl_generator",
    "verification_planner",
    "eda_driver",
    "eda_triage",
    "failure_router",
    "repair_agent",
    "package_reviewer",
    "reviewer",
    "memory_curator",
]


class WorkOrderIR(PrismBaseModel):
    work_order_id: str
    run_id: str
    agent_role: AgentRole
    inputs: dict[str, Any]
    read_set: list[ArtifactAnchorIR] = Field(default_factory=list)
    allowed_write_set: list[ArtifactAnchorIR] = Field(default_factory=list)
    expected_output_schema: str
    allowed_tools: list[str] = Field(default_factory=list)
    expected_artifacts: list[str] = Field(default_factory=list)
    timeout_seconds: int = Field(default=300, ge=1)
    retry_policy: dict[str, int | float | str] = Field(default_factory=dict)
    merge_policy: Literal["proposal_only", "apply_patch", "readonly"] = "proposal_only"
    budget: dict[str, int | float | str] = Field(default_factory=dict)
    validators: list[str] = Field(default_factory=lambda: ["schema", "anchor_freshness"])


class ProposalIntentIR(PrismBaseModel):
    stage: Literal[
        "program_analysis",
        "microarchitecture_plan",
        "rtl_generation",
        "verification_plan",
        "tool_flow",
        "reasoning",
        "repair",
        "ranking",
        "memory",
    ]
    summary: str


class PatchBundleIR(PrismBaseModel):
    files: list[dict[str, Any]] = Field(default_factory=list)
    ir_updates: list[dict[str, Any]] = Field(default_factory=list)
    generated_artifacts: list[dict[str, Any]] = Field(default_factory=list)


class ProposalEnvelopeIR(PrismBaseModel):
    proposal_id: str
    run_id: str
    candidate_id: str | None = None
    agent_role: AgentRole
    base_state_hash: str
    read_set: list[ArtifactAnchorIR]
    write_set: list[ArtifactAnchorIR]
    intent: ProposalIntentIR
    patch_bundle: PatchBundleIR = Field(default_factory=PatchBundleIR)
    required_validators: list[str] = Field(default_factory=lambda: ["schema", "anchor_freshness"])
    program_analysis: ProgramAnalysisIR | None = None
    microarchitecture_plans: list[MicroarchitecturePlanIR] = Field(default_factory=list)
    evidence: list[ToolRunEvidenceIR] = Field(default_factory=list)
    failures: list[FailureCardIR] = Field(default_factory=list)
    repair_attempts: list[RepairAttemptIR] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ConflictCardIR(PrismBaseModel):
    conflict_id: str
    run_id: str
    proposal_id: str
    conflict_class: Literal[
        "stale_read",
        "incompatible_write",
        "invalid_schema",
        "duplicate_dispatch",
        "evidence_drift",
        "validator_failure",
    ]
    anchors: list[str] = Field(default_factory=list)
    summary: str
    created_at: datetime = Field(default_factory=utc_now)


class HarnessStateIR(PrismBaseModel):
    run_id: str
    task_id: str
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    task_hash: str
    contract_hash: str = ""
    accepted_analysis: ProgramAnalysisIR | None = None
    candidate_plans: list[MicroarchitecturePlanIR] = Field(default_factory=list)
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[ToolRunEvidenceIR] = Field(default_factory=list)
    failures: list[dict[str, Any]] = Field(default_factory=list)
    repairs: list[dict[str, Any]] = Field(default_factory=list)
    rankings: list[dict[str, Any]] = Field(default_factory=list)
    anchors: list[ArtifactAnchorIR] = Field(default_factory=list)
    work_orders: list[WorkOrderIR] = Field(default_factory=list)
    active_work_orders: list[str] = Field(default_factory=list)
    completed_work_orders: list[str] = Field(default_factory=list)
    accepted_proposals: list[str] = Field(default_factory=list)
    conflicts: list[ConflictCardIR] = Field(default_factory=list)
    routing_decisions: list[RoleRoutingDecisionIR] = Field(default_factory=list)

    @property
    def state_hash(self) -> str:
        return stable_json_hash(self.model_dump(mode="json", exclude={"conflicts"}))
