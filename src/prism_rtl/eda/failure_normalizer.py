from __future__ import annotations

import uuid

from prism_rtl.ir.base import sha256_text
from prism_rtl.ir.evidence import FailureCardIR, ToolRunEvidenceIR


class FailureNormalizer:
    def normalize(self, evidence: ToolRunEvidenceIR) -> FailureCardIR:
        blamed_stage = _blame(evidence)
        failure_marker = evidence.failure_summary or evidence.return_code
        signature = sha256_text(f"{evidence.gate_level}:{evidence.tool_name}:{failure_marker}")
        return FailureCardIR(
            failure_id=uuid.uuid4().hex,
            run_id=evidence.run_id,
            candidate_id=evidence.candidate_id,
            failure_class=evidence.gate_level,
            blamed_stage=blamed_stage,
            recurrence_signature=signature,
            blamed_anchors=list(evidence.input_artifact_hashes),
            evidence_id=evidence.log_digest,
            repair_actions=_repair_actions(blamed_stage),
            summary=evidence.failure_summary or f"{evidence.gate_level} gate failed",
        )


def _blame(evidence: ToolRunEvidenceIR) -> str:
    if evidence.gate_level in {"parse", "compile", "elaborate"}:
        return "rtl_generation"
    if evidence.gate_level in {"sim_gold", "assert"}:
        return "rtl_generation"
    if evidence.gate_level in {"synth", "timing", "ppa_target"}:
        return "microarchitecture_plan"
    return "tool_flow"


def _repair_actions(stage: str) -> list[str]:
    if stage == "rtl_generation":
        return ["regenerate RTL for blamed anchors", "rerun fake/open/commercial parse gate"]
    if stage == "microarchitecture_plan":
        return ["revise pipeline stage/resource binding", "mark dependent evidence stale"]
    return ["inspect tool configuration and rerun"]
