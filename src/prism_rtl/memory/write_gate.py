from __future__ import annotations

from prism_rtl.ir.episode import CandidateEpisodeIR, MemoryProposalIR


class MemoryWriteGate:
    def allow(self, proposal: MemoryProposalIR, episodes: list[CandidateEpisodeIR]) -> bool:
        supporting = {f"{episode.run_id}:{episode.candidate_id}" for episode in episodes}
        if proposal.source_episode_id not in supporting:
            return False
        episode = next(
            ep for ep in episodes if f"{ep.run_id}:{ep.candidate_id}" == proposal.source_episode_id
        )
        return bool(
            episode.review
            and episode.review.verdict == "pass"
            and episode.review.evidence_confidence != "fake-only"
        )
