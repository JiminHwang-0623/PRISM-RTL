from __future__ import annotations

from pathlib import Path

from prism_rtl.eda.trajectory import EdaTrajectoryRecorder, classify_eda_tool
from prism_rtl.ir.tool import ToolCallIR
from prism_rtl.tools import ToolExecutor, ToolRuntimeContext, build_default_registry


def test_classify_eda_tool_families() -> None:
    assert classify_eda_tool("/tools/Synopsys/VCS/bin/vcs") == "vcs"
    assert classify_eda_tool("dc_shell") == "design_compiler"
    assert classify_eda_tool("fm_shell") == "formality"
    assert classify_eda_tool("pt_shell") == "primetime"
    assert classify_eda_tool("yosys") == "open_source"
    assert classify_eda_tool("custom") == "unknown"


def test_shell_result_normalizes_to_replayable_eda_trajectory(tmp_path: Path) -> None:
    context = ToolRuntimeContext(
        run_id="run-eda",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
        default_timeout_seconds=7,
    )
    result = ToolExecutor(build_default_registry()).execute(
        ToolCallIR(
            tool_call_id="tool-vcs",
            tool_name="run_shell",
            arguments={"command": ["python3", "-c", "print('pretend vcs')"]},
            requested_by_call_id="call-eda",
        ),
        context,
    )

    trajectory = EdaTrajectoryRecorder().from_shell_result(
        run_id="run-eda",
        result=result,
        reason="smoke trajectory",
        input_artifacts=["rtl/top.sv"],
    )

    assert trajectory.run_id == "run-eda"
    assert trajectory.tool_family == "unknown"
    assert trajectory.verdict == "pass"
    assert trajectory.replayable is True
    assert trajectory.shell_command.command == ["python3", "-c", "print('pretend vcs')"]
    assert trajectory.shell_command.cwd == tmp_path.as_posix()
    assert trajectory.shell_command.reason == "smoke trajectory"
    assert trajectory.input_artifacts == ["rtl/top.sv"]
    assert trajectory.metrics["return_code"] == 0


def test_failed_shell_result_records_failure_hint(tmp_path: Path) -> None:
    context = ToolRuntimeContext(
        run_id="run-eda",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
    )
    result = ToolExecutor(build_default_registry()).execute(
        ToolCallIR(
            tool_call_id="tool-fail",
            tool_name="run_shell",
            arguments={"command": ["python3", "-c", "import sys; sys.exit(3)"]},
            requested_by_call_id="call-eda",
        ),
        context,
    )

    trajectory = EdaTrajectoryRecorder().from_shell_result(run_id="run-eda", result=result)

    assert trajectory.verdict == "fail"
    assert trajectory.failure_hint == "Command exited 3: python3"
    assert trajectory.shell_command.return_code == 3
