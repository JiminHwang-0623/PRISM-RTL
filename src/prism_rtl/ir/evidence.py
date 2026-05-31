from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel, utc_now

GateLevel = Literal[
    "parse",
    "compile",
    "elaborate",
    "sim_gold",
    "assert",
    "synth",
    "equiv",
    "timing",
    "ppa_target",
]
EvidenceStatus = Literal["current", "stale", "skipped", "fake-only", "paper-claimable"]
EvidenceVerdict = Literal["pass", "fail", "skip", "unknown"]


class ToolRunEvidenceIR(PrismBaseModel):
    run_id: str
    candidate_id: str
    tool_flow: Literal["fake", "commercial", "open"]
    tool_name: str
    gate_level: GateLevel
    command: list[str]
    cwd: str
    redacted_env: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: int = Field(ge=1)
    return_code: int | None = None
    verdict: EvidenceVerdict
    status: EvidenceStatus
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime = Field(default_factory=utc_now)
    tool_version: str | None = None
    contract_hash: str = ""
    tool_config_hash: str = ""
    environment_fingerprint: dict[str, str] = Field(default_factory=dict)
    input_artifact_hashes: dict[str, str] = Field(default_factory=dict)
    output_artifact_hashes: dict[str, str] = Field(default_factory=dict)
    metrics: dict[str, int | float | str] = Field(default_factory=dict)
    log_digest: str
    failure_summary: str | None = None


class FailureCardIR(PrismBaseModel):
    failure_id: str
    run_id: str
    candidate_id: str
    failure_class: str
    blamed_stage: str
    recurrence_signature: str
    blamed_anchors: list[str] = Field(default_factory=list)
    evidence_id: str
    repair_actions: list[str] = Field(default_factory=list)
    summary: str


class PriorEvidenceIR(PrismBaseModel):
    case_id: str
    status: Literal["reported_success", "reported_failure", "mixed", "not_reported"]
    evidence_kind: Literal["paper_table", "upstream_script", "reproduced_run", "unavailable"]
    cited_artifact: str | None = None
