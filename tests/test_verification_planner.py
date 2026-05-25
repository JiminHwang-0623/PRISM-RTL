from __future__ import annotations

from pathlib import Path

from prism_rtl.agents.microarchitecture_planner import DeterministicMicroarchitecturePlanner
from prism_rtl.agents.program_analyzer import DeterministicProgramAnalyzer
from prism_rtl.agents.rtl_generator import DeterministicRTLGenerator
from prism_rtl.agents.verification_planner import DeterministicVerificationPlanner
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.workspace import RunWorkspace


def test_verification_planner_writes_self_checking_start_done_testbench(
    tmp_path: Path,
) -> None:
    task = load_task("examples/gcd/task.yaml")
    workspace = RunWorkspace.create(tmp_path, "run")
    analysis = DeterministicProgramAnalyzer().analyze(task)
    plan = DeterministicMicroarchitecturePlanner().plan(task, analysis)[0]
    rtl = DeterministicRTLGenerator().generate(task, plan, workspace)

    verification = DeterministicVerificationPlanner().plan(task, plan, rtl, workspace)

    tb_path = Path(next(item.path for item in verification.testbenches if item.kind == "testbench"))
    testbench = tb_path.read_text(encoding="utf-8")
    assert "run_vector(32'd48, 32'd18, 32'd6);" in testbench
    assert "$fatal" in testbench
    assert "PRISM_SIM_PASS" in testbench


def test_verification_planner_writes_self_checking_valid_ready_testbench(
    tmp_path: Path,
) -> None:
    task = load_task("examples/fir_16tap/task.yaml")
    workspace = RunWorkspace.create(tmp_path, "run")
    analysis = DeterministicProgramAnalyzer().analyze(task)
    plan = DeterministicMicroarchitecturePlanner().plan(task, analysis)[0]
    rtl = DeterministicRTLGenerator().generate(task, plan, workspace)

    verification = DeterministicVerificationPlanner().plan(task, plan, rtl, workspace)

    tb_path = Path(next(item.path for item in verification.testbenches if item.kind == "testbench"))
    testbench = tb_path.read_text(encoding="utf-8")
    assert "run_vector(16'sd1, 16'sd2, 16'sd3" in testbench
    assert "-16'sd1" in testbench
    assert "40'sd177" in testbench
    assert "$fatal" in testbench
    assert "PRISM_SIM_PASS" in testbench


def test_verification_plan_records_hardware_contract_hash(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")
    workspace = RunWorkspace.create(tmp_path, "run")
    analysis = DeterministicProgramAnalyzer().analyze(task)
    plan = DeterministicMicroarchitecturePlanner().plan(task, analysis)[0]
    rtl = DeterministicRTLGenerator().generate(task, plan, workspace)

    verification = DeterministicVerificationPlanner().plan(task, plan, rtl, workspace)

    assert verification.contract_hash == task.hardware_contract.stable_hash()
    assert verification.contract_hash != ""
