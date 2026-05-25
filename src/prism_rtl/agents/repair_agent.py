from __future__ import annotations

from prism_rtl.ir.evidence import FailureCardIR


class DeterministicRepairAgent:
    def propose_actions(self, failure: FailureCardIR) -> list[str]:
        if failure.blamed_stage == "rtl_generation":
            return ["regenerate affected RTL module", "rerun parse and sim_gold gates"]
        if failure.blamed_stage == "microarchitecture_plan":
            return ["relax candidate schedule", "regenerate latency-aware testbench"]
        return ["record failure and request targeted human or provider-backed repair"]
