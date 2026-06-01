from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import pytest

from prism_rtl.config import RunConfig
from prism_rtl.eda.tool_runner import ToolAdapter, tool_config_hash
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
    assert (run_dir / "work_orders.json").exists()
    assert (run_dir / "work_order_agent_contexts.json").exists()
    assert (run_dir / "usage_summary.json").exists()
    assert (run_dir / "run_package_manifest.json").exists()
    assert (run_dir / "telemetry.jsonl").exists()
    usage_summary = json.loads((run_dir / "usage_summary.json").read_text(encoding="utf-8"))
    package_manifest = json.loads(
        (run_dir / "run_package_manifest.json").read_text(encoding="utf-8")
    )
    episode = json.loads((run_dir / "episode.json").read_text(encoding="utf-8"))
    assert episode["candidates"]
    candidate_ids = [candidate["candidate_id"] for candidate in episode["candidates"]]
    assert result.usage_summary_path == (run_dir / "usage_summary.json").as_posix()
    assert result.run_package_manifest_path == (run_dir / "run_package_manifest.json").as_posix()
    assert result.runtime_seconds >= 0
    assert result.runtime_display == usage_summary["runtime_display"]
    assert result.model_call_count == usage_summary["model_call_count"]
    assert result.estimated_api_cost_usd is None
    assert usage_summary["cost_source"] == "not_configured"
    assert usage_summary["totals"]["input_tokens"] == 0
    assert package_manifest["run_id"] == result.run_id
    assert package_manifest["runboard_hash"] == result.state_hash
    assert "episode.json" in package_manifest["ir_snapshot_files"]
    assert "work_orders.json" in package_manifest["ir_snapshot_files"]
    assert "work_order_agent_contexts.json" in package_manifest["ir_snapshot_files"]
    assert "state.json" in package_manifest["ir_snapshot_files"]
    assert "usage_summary.json" in package_manifest["summary_files"]
    assert "telemetry.jsonl" in package_manifest["telemetry_files"]
    assert package_manifest["rtl_files"]
    assert package_manifest["testbench_files"]
    assert package_manifest["evidence_ids"]
    assert package_manifest["microarchitecture_candidate_ids"] == candidate_ids
    assert package_manifest["evidence_by_gate"]["sim_gold"] > 0
    assert package_manifest["evidence_statuses"]["fake-only"] > 0
    assert package_manifest["evidence_tool_flows"] == ["fake"]
    assert package_manifest["max_gate"] == "sim_gold"
    assert "run_package_manifest.json" not in package_manifest["artifact_hashes"]
    telemetry_lines = [
        json.loads(line)
        for line in (run_dir / "telemetry.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert any(line["event"] == "usage_summary" for line in telemetry_lines)
    assert any(line["event"] == "run_package_manifest" for line in telemetry_lines)
    reasoning_checks = [
        line["payload"] for line in telemetry_lines if line["event"] == "reasoning_artifact_check"
    ]
    assert reasoning_checks
    assert {check["ok"] for check in reasoning_checks if "ok" in check} == {True}
    assert any("dependence_check" in check["artifact_id"] for check in reasoning_checks)
    work_orders = json.loads((run_dir / "work_orders.json").read_text(encoding="utf-8"))
    contexts = json.loads((run_dir / "work_order_agent_contexts.json").read_text(encoding="utf-8"))
    work_order_roles = {item["agent_role"] for item in work_orders["work_orders"]}
    assert {
        "program_analyzer",
        "microarchitecture_planner",
        "reviewer",
        "rtl_generator",
        "verification_planner",
        "eda_driver",
        "package_reviewer",
    }.issubset(work_order_roles)
    assert work_orders["active_work_orders"] == []
    assert set(work_orders["completed_work_orders"]) == {
        item["work_order_id"] for item in work_orders["work_orders"]
    }
    assert len(contexts["contexts"]) == len(work_orders["work_orders"])
    by_work_order = {item["work_order_id"]: item for item in contexts["contexts"]}
    eda_work_order_ids = [
        item["work_order_id"]
        for item in work_orders["work_orders"]
        if item["agent_role"] == "eda_driver"
    ]
    assert eda_work_order_ids
    assert "run_shell" in by_work_order[eda_work_order_ids[0]]["visible_tools"]
    assert {item["layout_audit"]["readiness"] for item in contexts["contexts"]} == {"ready"}


def test_pev_loop_routes_analysis_and_planning_through_provider(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")
    config = RunConfig(
        provider="fake",
        model="deterministic",
        dry_run=True,
        run_root=str(tmp_path),
        role_model_overrides={
            "program_analyzer": "fake-analysis",
            "microarchitecture_planner": "fake-plan",
        },
    )

    result = TeamLeader(config).run(task)
    telemetry_text = (Path(result.run_dir) / "telemetry.jsonl").read_text(encoding="utf-8")
    telemetry_lines = [json.loads(line) for line in telemetry_text.splitlines()]
    model_calls = [line for line in telemetry_lines if line["event"] == "model_call"]
    routing_decisions = [
        line["payload"] for line in telemetry_lines if line["event"] == "role_routing_decision"
    ]
    dispatch_reservations = [
        line["payload"] for line in telemetry_lines if line["event"] == "dispatch_reserved"
    ]
    work_order_issued = [
        line["payload"]
        for line in telemetry_lines
        if line["event"] == "team_leader_work_order_issued"
    ]
    work_order_completed = [
        line["payload"]
        for line in telemetry_lines
        if line["event"] == "team_leader_work_order_completed"
    ]
    work_order_context_events = [
        line["payload"] for line in telemetry_lines if line["event"] == "work_order_agent_contexts"
    ]
    model_call_agent_contexts = [
        line["payload"] for line in telemetry_lines if line["event"] == "model_call_agent_context"
    ]
    state = json.loads((Path(result.run_dir) / "state.json").read_text(encoding="utf-8"))
    persisted_contexts = json.loads(
        (Path(result.run_dir) / "work_order_agent_contexts.json").read_text(encoding="utf-8")
    )
    persisted_context_by_work_order = {
        item["work_order_id"]: item for item in persisted_contexts["contexts"]
    }

    assert [decision["role"] for decision in routing_decisions] == [
        "program_analyzer",
        "microarchitecture_planner",
    ]
    assert routing_decisions[0]["source"] == "team_leader_policy"
    assert "dry_run_forces_fake_provider" in routing_decisions[0]["constraints"]
    assert routing_decisions[1]["state_summary"]["accepted_analysis"] is True
    assert [decision["decision_id"] for decision in state["routing_decisions"]] == [
        decision["decision_id"] for decision in routing_decisions
    ]
    assert state["active_work_orders"] == []
    assert set(state["completed_work_orders"]) == {
        item["work_order_id"] for item in state["work_orders"]
    }
    assert [item["role"] for item in work_order_issued[:2]] == [
        "program_analyzer",
        "microarchitecture_planner",
    ]
    assert [item["expected_output_schema"] for item in work_order_issued[:2]] == [
        "ProgramAnalysisModelOutputIR",
        "MicroarchitecturePlanSetIR",
    ]
    assert [item["completion_event"] for item in work_order_completed[:2]] == [
        "model_call_completed",
        "model_call_completed",
    ]
    assert [item["agent_role"] for item in model_call_agent_contexts] == [
        "program_analyzer",
        "microarchitecture_planner",
    ]
    assert [item["work_order_id"] for item in model_call_agent_contexts] == [
        item["work_order_id"] for item in work_order_issued[:2]
    ]
    assert [
        persisted_context_by_work_order[item["work_order_id"]]["call_id"]
        for item in model_call_agent_contexts
    ] == [item["call_id"] for item in model_call_agent_contexts]
    assert all(item["layout_readiness"] == "ready" for item in model_call_agent_contexts)
    assert "read_file" in model_call_agent_contexts[0]["visible_tools"]
    assert work_order_context_events
    assert work_order_context_events[-1]["blocked"] == 0
    assert [call["payload"]["schema_name"] for call in model_calls] == [
        "ProgramAnalysisModelOutputIR",
        "MicroarchitecturePlanSetIR",
    ]
    assert [call["payload"]["prompt_metadata"]["agent_call_id"] for call in model_calls] == [
        item["call_id"] for item in model_call_agent_contexts
    ]
    assert [call["payload"]["prompt_metadata"]["work_order_id"] for call in model_calls] == [
        item["work_order_id"] for item in model_call_agent_contexts
    ]
    assert {call["payload"]["provider"] for call in model_calls} == {"fake"}
    assert [call["payload"]["model"] for call in model_calls] == ["fake-analysis", "fake-plan"]
    assert any(
        reservation["kind"] == "model_call"
        and reservation["schema_name"] == "ProgramAnalysisModelOutputIR"
        and reservation["model"] == "fake-analysis"
        and reservation["routing_decision_id"] == routing_decisions[0]["decision_id"]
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


def test_pev_loop_rejects_adapter_evidence_without_replay_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.harness.team_leader.adapter_for", lambda config: IncompleteEvidenceAdapter()
    )
    task = load_task("examples/gcd/task.yaml")
    config = RunConfig(
        provider="fake",
        model="deterministic",
        dry_run=True,
        run_root=str(tmp_path),
        max_candidates=1,
        max_repairs=0,
    )

    with pytest.raises(RuntimeError, match="non-replayable evidence"):
        TeamLeader(config).run(task)


def test_pev_loop_does_not_pass_when_all_tool_evidence_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.harness.team_leader.adapter_for", lambda config: SkippedOnlyAdapter()
    )
    task = load_task("examples/gcd/task.yaml")
    config = RunConfig(
        provider="fake",
        model="deterministic",
        dry_run=True,
        run_root=str(tmp_path),
        max_candidates=1,
        max_repairs=0,
    )

    result = TeamLeader(config).run(task)

    run_dir = Path(result.run_dir)
    episode = json.loads((run_dir / "episode.json").read_text(encoding="utf-8"))
    candidate = episode["candidates"][0]
    report = (run_dir / "report.md").read_text(encoding="utf-8")

    assert result.verdict == "fail"
    assert candidate["review"]["verdict"] == "fail"
    assert candidate["review"]["evidence_confidence"] == "none"
    assert "No passing tool evidence was recorded." in candidate["review"]["notes"]
    assert candidate["evidence"][0]["status"] == "skipped"
    assert "| `gcd-iterative` | `fail` | `none` | `none` |" in report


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
                contract_hash=verification.contract_hash,
                tool_config_hash=tool_config_hash(config),
                environment_fingerprint=_fake_adapter_fingerprint(self.name),
                log_digest=log_digest,
                failure_summary=None if verdict == "pass" else "forced parse failure",
            )
        ]


class IncompleteEvidenceAdapter(ToolAdapter):
    name = "test-incomplete-evidence"
    tool_flow = "fake"

    def run(
        self,
        *,
        run_id: str,
        candidate_id: str,
        rtl: RTLArtifactIR,
        verification: VerificationPlanIR,
        config: RunConfig,
    ) -> list[ToolRunEvidenceIR]:
        _ = (rtl, verification, config)
        now = utc_now()
        return [
            ToolRunEvidenceIR(
                run_id=run_id,
                candidate_id=candidate_id,
                tool_flow="fake",
                tool_name=self.name,
                gate_level="parse",
                command=[self.name, candidate_id],
                cwd=".",
                timeout_seconds=1,
                return_code=0,
                verdict="pass",
                status="fake-only",
                started_at=now,
                completed_at=now,
                log_digest=sha256_text(f"{candidate_id}:incomplete"),
            )
        ]


class SkippedOnlyAdapter(ToolAdapter):
    name = "test-skipped-only"
    tool_flow = "commercial"

    def run(
        self,
        *,
        run_id: str,
        candidate_id: str,
        rtl: RTLArtifactIR,
        verification: VerificationPlanIR,
        config: RunConfig,
    ) -> list[ToolRunEvidenceIR]:
        _ = rtl
        now = utc_now()
        return [
            ToolRunEvidenceIR(
                run_id=run_id,
                candidate_id=candidate_id,
                tool_flow="commercial",
                tool_name=self.name,
                gate_level="compile",
                command=[self.name, candidate_id],
                cwd=".",
                timeout_seconds=config.timeout_seconds,
                return_code=None,
                verdict="skip",
                status="skipped",
                started_at=now,
                completed_at=now,
                contract_hash=verification.contract_hash,
                tool_config_hash=tool_config_hash(config),
                environment_fingerprint=_fake_adapter_fingerprint(self.name)
                | {"tool_flow": "commercial"},
                log_digest=sha256_text(f"{candidate_id}:skipped-only"),
                failure_summary="license unavailable",
            )
        ]


def _fake_adapter_fingerprint(tool_name: str) -> dict[str, str]:
    return {
        "tool_flow": "fake",
        "tool_name": tool_name,
        "tool_available": "true",
        "tool_path_kind": "built-in",
        "tool_path_sha256": sha256_text("built-in"),
        "python_version": "3.11.0",
        "platform_system": "Linux",
        "platform_machine": "x86_64",
    }
