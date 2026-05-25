from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from prism_rtl.ir.evidence import ToolRunEvidenceIR

EvidenceConfidence = Literal["none", "fake-only", "weak", "paper-claimable"]


def max_gate(evidence: list[ToolRunEvidenceIR]) -> str:
    return evidence[-1].gate_level if evidence else "none"


def pass_rate(evidence: list[ToolRunEvidenceIR]) -> float:
    if not evidence:
        return 0.0
    return sum(1 for item in evidence if item.verdict == "pass") / len(evidence)


def evidence_confidence_from_statuses(statuses: Iterable[object]) -> EvidenceConfidence:
    active_statuses = {
        str(status)
        for status in statuses
        if status is not None and status not in {"skipped", "stale"}
    }
    if not active_statuses:
        return "none"
    if "paper-claimable" in active_statuses:
        return "paper-claimable"
    if active_statuses <= {"fake-only"}:
        return "fake-only"
    return "weak"
