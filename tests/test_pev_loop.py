from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import pytest

from prism_rtl.config import RunConfig
from prism_rtl.eda.tool_runner import ToolAdapter
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.team_leader import TeamLeader
from prism_rtl.ir.artifacts import RTLArtifactIR
from prism_rtl.ir.base import sha256_text, utc_now
from prism_rtl.ir.evidence import ToolRunEvidenceIR
from prism_rtl.ir.verification import VerificationPlanIR


def test_dry_run_pev_loop_writes_report_and_episode(tmp_path: Path) -> None:
    task = load_task("examples/fir_16tap/task.yaml")
    config = RunConfig(provider="fake", model="deterministic", dry_run=True, run_root=str(tmp_path))

    result = TeamLeader(config).run(task)

    run_dir = Path(result.run_dir)
    assert result.verdict == "pass"
    assert (run_dir / "report.md").exists()
    assert (run_dir / "report.html").exists()
    assert result.report_html_path == (run_dir / "report.html").as_posix()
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
    dispatch_reservations = [
        line["payload"] for line in telemetry_lines if line["event"] == "dispatch_reserved"
    ]

    assert [call["payload"]["schema_name"] for call in model_calls] == [
        "ProgramAnalysisModelOutputIR",
        "MicroarchitecturePlanSetIR",
    ]
    assert {call["payload"]["provider"] for call in model_calls} == {"fake"}
    assert any(
        reservation["kind"] == "model_call"
        and reservation["schema_name"] == "ProgramAnalysisModelOutputIR"
        for reservation in dispatch_reservations
    )
    assert any(reservation["kind"] == "tool_run" for reservation in dispatch_reservations)


def test_pev_loop_attempts_bounded_repair_after_failed_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = FailingThenPassingAdapter()
    monkeypatch.setattr("prism_rtl.harness.team_leader.adapter_for", lambda config: adapter)
    task = load_task("examples/gcd/task.yaml")
    config = RunConfig(
        provider="fake",
        model="deterministic",
        dry_run=True,
        run_root=str(tmp_path),
        max_candidates=1,
        max_repairs=1,
    )

    result = TeamLeader(config).run(task)

    run_dir = Path(result.run_dir)
    episode = json.loads((run_dir / "episode.json").read_text(encoding="utf-8"))
    candidate = episode["candidates"][0]
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    telemetry_lines = [
        json.loads(line)
        for line in (run_dir / "telemetry.jsonl").read_text(encoding="utf-8").splitlines()
    ]

    assert result.verdict == "pass"
    assert [item["verdict"] for item in candidate["evidence"]] == ["fail", "pass"]
    assert candidate["failures"]
    assert candidate["repair_attempts"]
    assert state["failures"]
    assert state["repairs"]
    assert "## Repair Attempts" in report
    assert any(line["event"] == "failure_routed" for line in telemetry_lines)
    assert any(line["event"] == "repair_attempt_committed" for line in telemetry_lines)


class FailingThenPassingAdapter(ToolAdapter):
    name = "test-fail-then-pass"
    tool_flow = "fake"

    def __init__(self) -> None:
        self.calls = 0

    def run(
        self,
        *,
        run_id: str,
        candidate_id: str,
        rtl: RTLArtifactIR,
        verification: VerificationPlanIR,
        config: RunConfig,
    ) -> list[ToolRunEvidenceIR]:
        _ = (rtl, verification)
        self.calls += 1
        verdict: Literal["fail", "pass"] = "fail" if self.calls == 1 else "pass"
        now = utc_now()
        log_digest = sha256_text(f"{candidate_id}:{self.calls}:{verdict}")
        return [
            ToolRunEvidenceIR(
                run_id=run_id,
                candidate_id=candidate_id,
                tool_flow="fake",
                tool_name=self.name,
                gate_level="parse",
                command=[self.name, candidate_id],
                cwd=".",
                timeout_seconds=config.timeout_seconds,
                return_code=0 if verdict == "pass" else 1,
                verdict=verdict,
                status="fake-only",
                started_at=now,
                completed_at=now,
                log_digest=log_digest,
                failure_summary=None if verdict == "pass" else "forced parse failure",
            )
        ]
