from __future__ import annotations

from pathlib import Path

from prism_rtl.agents.microarchitecture_planner import DeterministicMicroarchitecturePlanner
from prism_rtl.agents.program_analyzer import DeterministicProgramAnalyzer
from prism_rtl.agents.rtl_generator import DeterministicRTLGenerator
from prism_rtl.agents.verification_planner import DeterministicVerificationPlanner
from prism_rtl.config import RunConfig
from prism_rtl.eda.tool_runner import FakeToolAdapter
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.workspace import RunWorkspace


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
