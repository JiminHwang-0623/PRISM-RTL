from __future__ import annotations

import json
from pathlib import Path

from prism_rtl.config import RunConfig
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.team_leader import TeamLeader


def test_dry_run_pev_loop_writes_report_and_episode(tmp_path: Path) -> None:
    task = load_task("examples/fir_16tap/task.yaml")
    config = RunConfig(provider="fake", model="deterministic", dry_run=True, run_root=str(tmp_path))

    result = TeamLeader(config).run(task)

    run_dir = Path(result.run_dir)
    assert result.verdict == "pass"
    assert (run_dir / "report.md").exists()
    assert (run_dir / "episode.json").exists()
    assert (run_dir / "artifacts.json").exists()
    assert (run_dir / "telemetry.jsonl").exists()
    episode = json.loads((run_dir / "episode.json").read_text(encoding="utf-8"))
    assert episode["candidates"]
    telemetry_lines = [
        json.loads(line)
        for line in (run_dir / "telemetry.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    reasoning_checks = [
        line["payload"] for line in telemetry_lines if line["event"] == "reasoning_artifact_check"
    ]
    assert reasoning_checks
    assert {check["ok"] for check in reasoning_checks if "ok" in check} == {True}
    assert any("dependence_check" in check["artifact_id"] for check in reasoning_checks)


def test_pev_loop_routes_analysis_and_planning_through_provider(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")
    config = RunConfig(provider="fake", model="deterministic", dry_run=True, run_root=str(tmp_path))

    result = TeamLeader(config).run(task)
    telemetry_text = (Path(result.run_dir) / "telemetry.jsonl").read_text(encoding="utf-8")
    telemetry_lines = [json.loads(line) for line in telemetry_text.splitlines()]
    model_calls = [line for line in telemetry_lines if line["event"] == "model_call"]

    assert [call["payload"]["schema_name"] for call in model_calls] == [
        "ProgramAnalysisIR",
        "MicroarchitecturePlanSetIR",
    ]
    assert {call["payload"]["provider"] for call in model_calls} == {"fake"}
