from __future__ import annotations

from typing import Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class RepairAttemptIR(PrismBaseModel):
    attempt_id: str
    run_id: str
    candidate_id: str
    failure_id: str
    attempt_index: int = Field(ge=1)
    blamed_stage: str
    evidence_id: str
    target_anchors: list[str] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)
    status: Literal["accepted", "skipped"] = "accepted"
    summary: str
