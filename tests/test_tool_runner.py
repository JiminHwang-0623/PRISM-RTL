from __future__ import annotations

from pathlib import Path

import pytest

from prism_rtl.agents.microarchitecture_planner import DeterministicMicroarchitecturePlanner
from prism_rtl.agents.program_analyzer import DeterministicProgramAnalyzer
from prism_rtl.agents.rtl_generator import DeterministicRTLGenerator
from prism_rtl.agents.verification_planner import DeterministicVerificationPlanner
from prism_rtl.config import RunConfig
from prism_rtl.eda.tool_runner import DetectOnlyToolAdapter, FakeToolAdapter, commercial_tool_specs
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.artifacts import RTLArtifactIR
from prism_rtl.ir.verification import VerificationPlanIR


def test_fake_tool_flow_records_fake_only_pass_evidence(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")
    workspace = RunWorkspace.create(tmp_path, "run")
    analysis = DeterministicProgramAnalyzer().analyze(task)
    plan = DeterministicMicroarchitecturePlanner().plan(task, analysis)[0]
    rtl = DeterministicRTLGenerator().generate(task, plan, workspace)
    verification = DeterministicVerificationPlanner().plan(task, plan, rtl, workspace)

    evidence = FakeToolAdapter().run(
        run_id="run",
        candidate_id=plan.candidate_id,
        rtl=rtl,
        verification=verification,
        config=RunConfig(dry_run=True),
    )

    assert evidence
    assert {item.status for item in evidence} == {"fake-only"}
    assert all(item.verdict == "pass" for item in evidence)


def test_detect_only_tool_flow_records_skipped_missing_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prism_rtl.eda.tool_runner.shutil.which", lambda tool: None)
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = DetectOnlyToolAdapter("commercial", commercial_tool_specs()).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="commercial", allow_skip_missing_tools=True),
    )

    assert {item.tool_name for item in evidence} == {"vcs", "dc_shell", "fm_shell", "pt_shell"}
    assert {item.verdict for item in evidence} == {"skip"}
    assert {item.status for item in evidence} == {"skipped"}
    assert {item.metrics["available"] for item in evidence} == {"false"}
    assert all(item.failure_summary and "not found" in item.failure_summary for item in evidence)


def test_detect_only_tool_flow_strict_missing_tools_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prism_rtl.eda.tool_runner.shutil.which", lambda tool: None)
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = DetectOnlyToolAdapter("commercial", commercial_tool_specs()).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="commercial", allow_skip_missing_tools=False),
    )

    assert {item.verdict for item in evidence} == {"fail"}
    assert {item.status for item in evidence} == {"current"}
    assert {item.return_code for item in evidence} == {127}


def test_detect_only_tool_flow_detected_tools_remain_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prism_rtl.eda.tool_runner.shutil.which", lambda tool: f"/eda/{tool}")
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = DetectOnlyToolAdapter("commercial", commercial_tool_specs()).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="commercial"),
    )

    assert {item.verdict for item in evidence} == {"skip"}
    assert {item.status for item in evidence} == {"skipped"}
    assert {item.metrics["available"] for item in evidence} == {"true"}
    assert all(
        item.failure_summary and "does not execute" in item.failure_summary for item in evidence
    )


def _sample_rtl_and_verification(tmp_path: Path) -> tuple[RTLArtifactIR, VerificationPlanIR]:
    task = load_task("examples/gcd/task.yaml")
    workspace = RunWorkspace.create(tmp_path, "run")
    analysis = DeterministicProgramAnalyzer().analyze(task)
    plan = DeterministicMicroarchitecturePlanner().plan(task, analysis)[0]
    rtl = DeterministicRTLGenerator().generate(task, plan, workspace)
    verification = DeterministicVerificationPlanner().plan(task, plan, rtl, workspace)
    return rtl, verification
