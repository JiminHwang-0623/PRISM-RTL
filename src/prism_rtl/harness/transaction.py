from __future__ import annotations

import uuid
from typing import Literal

from prism_rtl.harness.run_state import RunState
from prism_rtl.ir.anchors import ArtifactAnchorIR
from prism_rtl.ir.transaction import ConflictCardIR, ProposalEnvelopeIR


class TransactionRejected(Exception):
    def __init__(self, conflict: ConflictCardIR) -> None:
        super().__init__(conflict.summary)
        self.conflict = conflict


class TransactionManager:
    def __init__(self, run_state: RunState) -> None:
        self.run_state = run_state

    def commit(self, proposal: ProposalEnvelopeIR) -> str:
        state = self.run_state.state
        if proposal.base_state_hash != state.state_hash:
            self._reject(
                proposal,
                "stale_read",
                "Proposal base_state_hash does not match current HarnessStateIR hash.",
            )
        self._validate_read_set(proposal)
        self._validate_write_set(proposal)

        if proposal.program_analysis is not None:
            state.accepted_analysis = proposal.program_analysis
        if proposal.microarchitecture_plans:
            existing = {plan.candidate_id: plan for plan in state.candidate_plans}
            for plan in proposal.microarchitecture_plans:
                existing[plan.candidate_id] = plan
            state.candidate_plans = list(existing.values())
        for evidence in proposal.evidence:
            state.evidence.append(evidence)
        for failure in proposal.failures:
            state.failures.append(failure.model_dump(mode="json"))
        for repair in proposal.repair_attempts:
            state.repairs.append(repair.model_dump(mode="json"))
        for artifact in proposal.patch_bundle.generated_artifacts:
            state.artifacts.append(artifact)
        state.anchors.extend(proposal.write_set)
        state.accepted_proposals.append(proposal.proposal_id)
        self.run_state.touch()
        return state.state_hash

    def _validate_read_set(self, proposal: ProposalEnvelopeIR) -> None:
        known = _anchor_index(self.run_state.state.anchors)
        for anchor in proposal.read_set:
            current = known.get((anchor.kind, anchor.anchor))
            if current is None:
                continue
            if current.hash != anchor.hash:
                self._reject(
                    proposal,
                    "stale_read",
                    f"Read anchor {anchor.anchor} is stale.",
                    anchors=[anchor.anchor],
                )

    def _validate_write_set(self, proposal: ProposalEnvelopeIR) -> None:
        known = _anchor_index(self.run_state.state.anchors)
        replace = bool(proposal.metadata.get("replace_existing_anchor", False))
        for anchor in proposal.write_set:
            current = known.get((anchor.kind, anchor.anchor))
            if current is not None and current.hash != anchor.hash and not replace:
                self._reject(
                    proposal,
                    "incompatible_write",
                    f"Write anchor {anchor.anchor} already has a committed version.",
                    anchors=[anchor.anchor],
                )

    def _reject(
        self,
        proposal: ProposalEnvelopeIR,
        conflict_class: Literal[
            "stale_read",
            "incompatible_write",
            "invalid_schema",
            "duplicate_dispatch",
            "evidence_drift",
            "validator_failure",
        ],
        summary: str,
        anchors: list[str] | None = None,
    ) -> None:
        conflict = self.record_conflict(
            proposal,
            conflict_class,
            summary,
            anchors=anchors,
        )
        raise TransactionRejected(conflict)

    def record_conflict(
        self,
        proposal: ProposalEnvelopeIR,
        conflict_class: Literal[
            "stale_read",
            "incompatible_write",
            "invalid_schema",
            "duplicate_dispatch",
            "evidence_drift",
            "validator_failure",
        ],
        summary: str,
        anchors: list[str] | None = None,
    ) -> ConflictCardIR:
        conflict = self._conflict(
            proposal,
            conflict_class,
            summary,
            anchors=anchors,
        )
        self.run_state.state.conflicts.append(conflict)
        return conflict

    def _conflict(
        self,
        proposal: ProposalEnvelopeIR,
        conflict_class: Literal[
            "stale_read",
            "incompatible_write",
            "invalid_schema",
            "duplicate_dispatch",
            "evidence_drift",
            "validator_failure",
        ],
        summary: str,
        anchors: list[str] | None = None,
    ) -> ConflictCardIR:
        return ConflictCardIR(
            conflict_id=uuid.uuid4().hex,
            run_id=proposal.run_id,
            proposal_id=proposal.proposal_id,
            conflict_class=conflict_class,
            anchors=anchors or [],
            summary=summary,
        )


def _anchor_index(anchors: list[ArtifactAnchorIR]) -> dict[tuple[str, str], ArtifactAnchorIR]:
    return {(anchor.kind, anchor.anchor): anchor for anchor in anchors}
