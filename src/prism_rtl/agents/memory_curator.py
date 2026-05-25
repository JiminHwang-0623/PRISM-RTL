from __future__ import annotations

from prism_rtl.ir.episode import CandidateEpisodeIR, MemoryProposalIR


class MemoryCurator:
    def propose(self, episodes: list[CandidateEpisodeIR]) -> list[MemoryProposalIR]:
        proposals: list[MemoryProposalIR] = []
        for episode in episodes:
            if episode.review is None or episode.review.verdict != "pass":
                continue
            if episode.review.evidence_confidence == "fake-only":
                continue
            proposals.append(
                MemoryProposalIR(
                    proposal_id=f"memory-{episode.run_id}-{episode.candidate_id}",
                    source_episode_id=f"{episode.run_id}:{episode.candidate_id}",
                    pattern_kind="microarchitecture",
                    summary=episode.plan.summary,
                    supporting_evidence=[evidence.log_digest for evidence in episode.evidence],
                )
            )
        return proposals
