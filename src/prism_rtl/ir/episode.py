from __future__ import annotations

from typing import Literal

from pydantic import Field

from prism_rtl.ir.artifacts import ArtifactReferenceIR, RTLArtifactIR
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.evidence import FailureCardIR, ToolRunEvidenceIR
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanIR
from prism_rtl.ir.program import ProgramAnalysisIR
from prism_rtl.ir.repair import RepairAttemptIR
from prism_rtl.ir.verification import VerificationPlanIR


class CandidateReviewIR(PrismBaseModel):
    candidate_id: str
    verdict: Literal["pass", "fail", "skip"]
    evidence_confidence: Literal["none", "fake-only", "weak", "paper-claimable"]
    notes: list[str] = Field(default_factory=list)


class CandidateEpisodeIR(PrismBaseModel):
    run_id: str
    candidate_id: str
    analysis: ProgramAnalysisIR
    plan: MicroarchitecturePlanIR
    rtl: RTLArtifactIR | None = None
    verification_plan: VerificationPlanIR | None = None
    evidence: list[ToolRunEvidenceIR] = Field(default_factory=list)
    failures: list[FailureCardIR] = Field(default_factory=list)
    repair_attempts: list[RepairAttemptIR] = Field(default_factory=list)
    review: CandidateReviewIR | None = None


class MemoryProposalIR(PrismBaseModel):
    proposal_id: str
    source_episode_id: str
    pattern_kind: str
    summary: str
    supporting_evidence: list[str] = Field(default_factory=list)
    promotion_gate: Literal["manual_review", "regression_suite"] = "manual_review"


class ArtifactManifestIR(PrismBaseModel):
    run_id: str
    artifacts: list[ArtifactReferenceIR] = Field(default_factory=list)
