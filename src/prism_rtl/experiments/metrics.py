from __future__ import annotations

from prism_rtl.ir.evidence import ToolRunEvidenceIR


def max_gate(evidence: list[ToolRunEvidenceIR]) -> str:
    return evidence[-1].gate_level if evidence else "none"


def pass_rate(evidence: list[ToolRunEvidenceIR]) -> float:
    if not evidence:
        return 0.0
    return sum(1 for item in evidence if item.verdict == "pass") / len(evidence)
