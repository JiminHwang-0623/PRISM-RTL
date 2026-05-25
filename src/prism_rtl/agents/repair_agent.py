from __future__ import annotations

import uuid

from prism_rtl.ir.evidence import FailureCardIR
from prism_rtl.ir.repair import RepairAttemptIR


class DeterministicRepairAgent:
    def propose_repair(self, failure: FailureCardIR, *, attempt_index: int) -> RepairAttemptIR:
        actions = self.propose_actions(failure)
        return RepairAttemptIR(
            attempt_id=uuid.uuid4().hex,
            run_id=failure.run_id,
            candidate_id=failure.candidate_id,
            failure_id=failure.failure_id,
            attempt_index=attempt_index,
            blamed_stage=failure.blamed_stage,
            evidence_id=failure.evidence_id,
            target_anchors=failure.blamed_anchors,
            actions=actions,
            summary=(
                f"Repair attempt {attempt_index} targets {failure.blamed_stage} "
                f"after {failure.failure_class} failure."
            ),
        )

    def propose_actions(self, failure: FailureCardIR) -> list[str]:
        if failure.blamed_stage == "rtl_generation":
            return ["regenerate affected RTL module", "rerun parse and sim_gold gates"]
        if failure.blamed_stage == "microarchitecture_plan":
            return ["relax candidate schedule", "regenerate latency-aware testbench"]
        return ["record failure and request targeted human or provider-backed repair"]
