from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from prism_rtl.evolution import (
    evaluate_harness_evolution_proposal,
    propose_harness_evolution,
)
from prism_rtl.evolution.models import HarnessMutationProposalIR


def test_evolve_propose_clusters_run_signals(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    _write_signal_run(runs_dir / "run-a")

    result = propose_harness_evolution(runs_dir, output_dir=tmp_path / "proposals")

    signals = {cluster.signal for cluster in result.clusters}
    assert result.source_run_count == 1
    assert signals == {
        "fake_only_evidence",
        "memory_rejection",
        "repair_attempt",
        "tool_failure",
    }
    assert len(result.proposal_paths) == 4
    for proposal_path in result.proposal_paths:
        proposal = HarnessMutationProposalIR.model_validate_json(
            Path(proposal_path).read_text(encoding="utf-8")
        )
        assert proposal.human_approval_required is True
        assert proposal.change_contract
        assert proposal.regression_commands
        assert proposal.rollback_plan
    assert (tmp_path / "proposals" / "index.json").exists()


def test_evolve_eval_runs_proposal_regressions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs_dir = tmp_path / "runs"
    _write_signal_run(runs_dir / "run-a")
    proposed = propose_harness_evolution(runs_dir, output_dir=tmp_path / "proposals")
    proposal_path = Path(proposed.proposal_paths[0])
    calls: list[list[str]] = []

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        check: bool,
        timeout: int,
    ) -> subprocess.CompletedProcess[str]:
        _ = (cwd, capture_output, text, check, timeout)
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "ok", "")

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = evaluate_harness_evolution_proposal(proposal_path, cwd=tmp_path)

    assert result.passed is True
    assert [item.command for item in result.regression_results] == calls
    assert result.evaluation_path == proposal_path.with_suffix(".eval.json").as_posix()
    assert Path(result.evaluation_path or "").exists()


def test_evolve_eval_can_skip_regressions(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    _write_signal_run(runs_dir / "run-a")
    proposed = propose_harness_evolution(runs_dir, output_dir=tmp_path / "proposals")

    result = evaluate_harness_evolution_proposal(
        proposed.proposal_paths[0],
        output_path=tmp_path / "eval.json",
        run_regression=False,
    )

    assert result.passed is True
    assert result.skipped_regression is True
    assert result.regression_results == []
    assert "Regression commands skipped by caller." in result.notes


def test_evolve_eval_rejects_unlisted_regression_command(tmp_path: Path) -> None:
    proposal = HarnessMutationProposalIR(
        proposal_id="evo-test",
        mutation_type="tool_flow",
        title="Unsafe command probe",
        summary="Exercise the regression allowlist.",
        change_contract=["Preserve the governed evolution boundary."],
        regression_commands=[["python", "-c", "print('unsafe')"]],
        rollback_plan=["Do not apply this proposal automatically."],
        human_approval_required=True,
    )
    proposal_path = tmp_path / "proposal.json"
    proposal_path.write_text(proposal.model_dump_json(indent=2) + "\n", encoding="utf-8")

    result = evaluate_harness_evolution_proposal(proposal_path, cwd=tmp_path)

    assert result.passed is False
    assert result.regression_results[0].return_code == 126
    assert "allowlist" in result.regression_results[0].stderr_tail


def _write_signal_run(run_dir: Path) -> None:
    run_dir.mkdir(parents=True)
    _write_jsonl(
        run_dir / "telemetry.jsonl",
        [
            {"event": "failure_routed", "payload": {"candidate_id": "cand-a"}},
            {"event": "repair_attempt_committed", "payload": {"candidate_id": "cand-a"}},
        ],
    )
    _write_json(
        run_dir / "episode.json",
        {
            "run_id": "run-a",
            "candidates": [
                {
                    "candidate_id": "cand-a",
                    "review": {"verdict": "pass"},
                    "evidence": [{"status": "fake-only"}],
                }
            ],
        },
    )
    _write_json(
        run_dir / "memory_promotions.json",
        {
            "run_id": "run-a",
            "decisions": [
                {
                    "proposal_id": "mem-a",
                    "allowed": False,
                    "reason": "evidence_is_not_paper_claimable",
                }
            ],
        },
    )


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
