from __future__ import annotations

from typing import Literal, cast

from prism_rtl.ir.episode import CandidateEpisodeIR, MemoryProposalIR
from prism_rtl.memory.models import MemoryWriteDecisionIR


class MemoryWriteGate:
    def allow(self, proposal: MemoryProposalIR, episodes: list[CandidateEpisodeIR]) -> bool:
        return self.decide(proposal, episodes).allowed

    def decide(
        self, proposal: MemoryProposalIR, episodes: list[CandidateEpisodeIR]
    ) -> MemoryWriteDecisionIR:
        supporting = {f"{episode.run_id}:{episode.candidate_id}" for episode in episodes}
        if proposal.source_episode_id not in supporting:
            return _decision(proposal, allowed=False, reason="missing_source_episode")
        episode = next(
            ep for ep in episodes if f"{ep.run_id}:{ep.candidate_id}" == proposal.source_episode_id
        )
        if episode.review is None:
            return _decision(proposal, allowed=False, reason="missing_review")
        if episode.review.verdict != "pass":
            return _decision(
                proposal,
                allowed=False,
                reason="source_episode_did_not_pass",
                review_verdict=episode.review.verdict,
                evidence_confidence=episode.review.evidence_confidence,
            )
        if episode.review.evidence_confidence != "paper-claimable":
            return _decision(
                proposal,
                allowed=False,
                reason="evidence_is_not_paper_claimable",
                review_verdict=episode.review.verdict,
                evidence_confidence=episode.review.evidence_confidence,
            )
        evidence_ids = {item.log_digest for item in episode.evidence}
        if not proposal.supporting_evidence:
            return _decision(
                proposal,
                allowed=False,
                reason="missing_supporting_evidence",
                review_verdict=episode.review.verdict,
                evidence_confidence=episode.review.evidence_confidence,
            )
        if not set(proposal.supporting_evidence).issubset(evidence_ids):
            return _decision(
                proposal,
                allowed=False,
                reason="supporting_evidence_not_in_episode",
                review_verdict=episode.review.verdict,
                evidence_confidence=episode.review.evidence_confidence,
            )
        return _decision(
            proposal,
            allowed=True,
            reason="accepted_paper_claimable_train_evidence",
            review_verdict=episode.review.verdict,
            evidence_confidence=episode.review.evidence_confidence,
        )


def _decision(
    proposal: MemoryProposalIR,
    *,
    allowed: bool,
    reason: str,
    review_verdict: str | None = None,
    evidence_confidence: str | None = None,
) -> MemoryWriteDecisionIR:
    typed_verdict = cast(Literal["pass", "fail", "skip"] | None, review_verdict)
    typed_confidence = cast(
        Literal["none", "fake-only", "weak", "paper-claimable"] | None, evidence_confidence
    )
    return MemoryWriteDecisionIR(
        proposal_id=proposal.proposal_id,
        source_episode_id=proposal.source_episode_id,
        allowed=allowed,
        reason=reason,
        review_verdict=typed_verdict,
        evidence_confidence=typed_confidence,
        supporting_evidence=proposal.supporting_evidence,
    )
