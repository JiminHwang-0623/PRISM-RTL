from __future__ import annotations

from typing import Literal

from prism_rtl.config import RunConfig
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.task import ProgramTaskIR


class BaselineResultIR(PrismBaseModel):
    case_id: str
    baseline: Literal[
        "direct_prompt", "natural_language_spec", "program_to_hls", "prism_without_plan"
    ]
    status: Literal["success", "failure", "weak_success", "not_attempted"]
    max_gate: str = "none"
    evidence_confidence: Literal["none", "fake-only", "weak", "paper-claimable"] = "none"
    notes: str = ""


def run_direct_baseline(task: ProgramTaskIR, config: RunConfig) -> BaselineResultIR:
    if config.dry_run or config.provider == "fake" or config.tool_flow == "fake":
        return BaselineResultIR(
            case_id=task.task_id,
            baseline="direct_prompt",
            status="weak_success",
            max_gate="sim_gold",
            evidence_confidence="fake-only",
            notes=(
                "Dry-run direct baseline records benchmark plumbing only; "
                "run with a real provider and verifier before making claims."
            ),
        )
    return BaselineResultIR(
        case_id=task.task_id,
        baseline="direct_prompt",
        status="not_attempted",
        notes="Direct provider baseline runner is not configured for this run.",
    )
