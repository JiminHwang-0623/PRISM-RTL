from __future__ import annotations

from pathlib import Path

from prism_rtl.config import RunConfig
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.team_leader import TeamLeader


def test_report_states_fake_evidence_scope(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")
    result = TeamLeader(RunConfig(provider="fake", dry_run=True, run_root=str(tmp_path))).run(task)

    with open(result.report_path, encoding="utf-8") as handle:
        report = handle.read()

    assert "Fake tool evidence validates harness plumbing only" in report
    assert "<unknown>" not in report
    assert "verify/golden_vectors.json" in report
    assert "verify/tb_prism_gcd.sv" in report
