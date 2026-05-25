from __future__ import annotations

from typing import Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.episode import MemoryProposalIR


class MemoryVersionIR(PrismBaseModel):
    id: int = Field(ge=1)
    label: str
    parent_id: int | None = None
    source_run_id: str | None = None
    created_at: str
    frozen: bool = True
    item_count: int = Field(default=0, ge=0)
    accepted_count: int = Field(default=0, ge=0)
    rejected_count: int = Field(default=0, ge=0)
    notes: list[str] = Field(default_factory=list)


class MemoryItemIR(PrismBaseModel):
    version_id: int = Field(ge=1)
    proposal_id: str
    source_episode_id: str
    pattern_kind: str
    summary: str
    supporting_evidence: list[str] = Field(default_factory=list)
    promotion_gate: Literal["manual_review", "regression_suite"] = "manual_review"


class MemoryWriteDecisionIR(PrismBaseModel):
    proposal_id: str
    source_episode_id: str
    allowed: bool
    reason: str
    review_verdict: Literal["pass", "fail", "skip"] | None = None
    evidence_confidence: Literal["none", "fake-only", "weak", "paper-claimable"] | None = None
    supporting_evidence: list[str] = Field(default_factory=list)


class MemorySnapshotIR(PrismBaseModel):
    version: MemoryVersionIR
    items: list[MemoryItemIR] = Field(default_factory=list)


class MemoryPromotionRunIR(PrismBaseModel):
    run_id: str
    mode: Literal["train", "inference"]
    memory_db_path: str
    parent_version_id: int | None = None
    promoted_version_id: int | None = None
    proposals: list[MemoryProposalIR] = Field(default_factory=list)
    decisions: list[MemoryWriteDecisionIR] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


__all__ = [
    "MemoryItemIR",
    "MemoryPromotionRunIR",
    "MemoryProposalIR",
    "MemorySnapshotIR",
    "MemoryVersionIR",
    "MemoryWriteDecisionIR",
]
