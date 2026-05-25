from __future__ import annotations

import subprocess
from pathlib import Path

from prism_rtl.evolution.models import (
    EvolutionEvaluationIR,
    HarnessMutationProposalIR,
    RegressionCommandResultIR,
)

ALLOWED_REGRESSION_COMMANDS = {
    ("uv", "run", "ruff", "check", "."),
    ("uv", "run", "mypy", "src", "tests"),
    ("uv", "run", "pytest"),
}


def evaluate_harness_evolution_proposal(
    proposal_path: str | Path,
    *,
    output_path: str | Path | None = None,
    run_regression: bool = True,
    cwd: str | Path | None = None,
) -> EvolutionEvaluationIR:
    """Validate a harness-evolution proposal and optionally run its regressions."""

    proposal_file = Path(proposal_path)
    proposal = HarnessMutationProposalIR.model_validate_json(
        proposal_file.read_text(encoding="utf-8")
    )
    evaluation_file = Path(output_path) if output_path else proposal_file.with_suffix(".eval.json")
    run_cwd = Path(cwd) if cwd else Path.cwd()

    notes: list[str] = []
    regression_results: list[RegressionCommandResultIR] = []
    if run_regression:
        for command in proposal.regression_commands:
            regression_results.append(_run_regression_command(command, run_cwd))
    else:
        notes.append("Regression commands skipped by caller.")

    if not proposal.change_contract:
        notes.append("Proposal is missing a change contract.")
    if not proposal.rollback_plan:
        notes.append("Proposal is missing a rollback plan.")
    if not proposal.human_approval_required:
        notes.append("Proposal must require human approval before mutation.")
    if run_regression and not proposal.regression_commands:
        notes.append("Proposal is missing regression commands.")

    regressions_passed = all(result.return_code == 0 for result in regression_results)
    passed = (
        bool(proposal.change_contract)
        and bool(proposal.rollback_plan)
        and proposal.human_approval_required
        and (not run_regression or (bool(proposal.regression_commands) and regressions_passed))
    )

    evaluation = EvolutionEvaluationIR(
        proposal_id=proposal.proposal_id,
        proposal_path=proposal_file.as_posix(),
        evaluation_path=evaluation_file.as_posix(),
        passed=passed,
        skipped_regression=not run_regression,
        regression_results=regression_results,
        rollback_plan=proposal.rollback_plan,
        notes=notes,
    )
    evaluation_file.parent.mkdir(parents=True, exist_ok=True)
    evaluation_file.write_text(evaluation.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return evaluation


def _run_regression_command(command: list[str], cwd: Path) -> RegressionCommandResultIR:
    if tuple(command) not in ALLOWED_REGRESSION_COMMANDS:
        return RegressionCommandResultIR(
            command=command,
            cwd=cwd.as_posix(),
            return_code=126,
            stderr_tail="Regression command is outside the evaluator allowlist.",
        )
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        return RegressionCommandResultIR(
            command=command,
            cwd=cwd.as_posix(),
            return_code=completed.returncode,
            stdout_tail=_tail(completed.stdout),
            stderr_tail=_tail(completed.stderr),
        )
    except FileNotFoundError as exc:
        return RegressionCommandResultIR(
            command=command,
            cwd=cwd.as_posix(),
            return_code=127,
            stderr_tail=str(exc),
        )
    except subprocess.TimeoutExpired as exc:
        return RegressionCommandResultIR(
            command=command,
            cwd=cwd.as_posix(),
            return_code=124,
            stdout_tail=_tail(exc.stdout),
            stderr_tail=_tail(exc.stderr),
        )


def _tail(value: str | bytes | None, *, limit: int = 4000) -> str:
    if value is None:
        return ""
    text = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value
    return text[-limit:]
