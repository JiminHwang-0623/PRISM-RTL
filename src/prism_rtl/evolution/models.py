from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel, utc_now

EvolutionSignal = Literal[
    "tool_failure",
    "repair_attempt",
    "fake_only_evidence",
    "memory_rejection",
    "no_signal",
]
HarnessMutationType = Literal[
    "tool_flow",
    "validator",
    "retry_policy",
    "memory_gate",
    "no_op",
]


class TelemetryClusterIR(PrismBaseModel):
    cluster_id: str
    signal: EvolutionSignal
    summary: str
    count: int = Field(ge=0)
    run_ids: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class HarnessMutationProposalIR(PrismBaseModel):
    proposal_id: str
    created_at: datetime = Field(default_factory=utc_now)
    mutation_type: HarnessMutationType
    title: str
    summary: str
    source_run_dirs: list[str] = Field(default_factory=list)
    telemetry_clusters: list[TelemetryClusterIR] = Field(default_factory=list)
    target_files: list[str] = Field(default_factory=list)
    change_contract: list[str] = Field(default_factory=list)
    regression_commands: list[list[str]] = Field(default_factory=list)
    rollback_plan: list[str] = Field(default_factory=list)
    human_approval_required: bool = True


class EvolutionProposeResultIR(PrismBaseModel):
    runs_dir: str
    output_dir: str
    source_run_count: int = Field(ge=0)
    clusters: list[TelemetryClusterIR] = Field(default_factory=list)
    proposal_paths: list[str] = Field(default_factory=list)
    proposals: list[HarnessMutationProposalIR] = Field(default_factory=list)


class RegressionCommandResultIR(PrismBaseModel):
    command: list[str]
    cwd: str
    return_code: int
    stdout_tail: str = ""
    stderr_tail: str = ""


class EvolutionEvaluationIR(PrismBaseModel):
    proposal_id: str
    proposal_path: str
    evaluation_path: str | None = None
    passed: bool
    skipped_regression: bool = False
    regression_results: list[RegressionCommandResultIR] = Field(default_factory=list)
    rollback_plan: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
