from __future__ import annotations

import time
from pathlib import Path

from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.tool import ToolCallIR
from prism_rtl.tools import ToolExecutor, ToolRuntimeContext, build_default_registry


def test_default_registry_exposes_cache_stable_generic_tools() -> None:
    registry = build_default_registry()
    specs = registry.specs()

    assert [spec.name for spec in specs] == [
        "glob",
        "list_dir",
        "read_file",
        "rg_search",
        "run_shell",
        "task_cancel",
        "task_output",
        "task_start",
        "task_status",
        "write_file",
    ]
    assert registry.resolve("grep") is registry.resolve("rg_search")
    assert registry.resolve("bash") is registry.resolve("run_shell")
    assert registry.resolve("read_file") is not None
    assert registry.resolve("run_vcs") is None


def test_file_search_shell_tools_record_results_on_runboard(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    context = ToolRuntimeContext(
        run_id="run-tools",
        cwd=workspace,
        artifact_dir=workspace / ".prism" / "artifacts",
        env={"PRISM_TEST_ENV": "1"},
    )
    runboard = RunBoardIR(run_id="run-tools")
    executor = ToolExecutor(build_default_registry())

    write = executor.execute(
        ToolCallIR(
            tool_call_id="tool-1",
            tool_name="write_file",
            arguments={"path": "rtl/top.sv", "content": "module top; endmodule\n"},
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )
    read = executor.execute(
        ToolCallIR(
            tool_call_id="tool-2",
            tool_name="read_file",
            arguments={"path": "rtl/top.sv"},
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )
    search = executor.execute(
        ToolCallIR(
            tool_call_id="tool-3",
            tool_name="rg_search",
            arguments={"pattern": "module", "glob": "**/*.sv"},
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )
    shell = executor.execute(
        ToolCallIR(
            tool_call_id="tool-4",
            tool_name="run_shell",
            arguments={"command": ["python3", "-c", "print('shell-ok')"]},
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )

    assert write.ok
    assert write.artifact_ids == ["rtl/top.sv"]
    assert read.ok
    assert read.content == "module top; endmodule\n"
    assert search.ok
    assert search.content == "rtl/top.sv:1:module top; endmodule"
    assert shell.ok
    assert shell.content == "shell-ok\n"
    assert [result.tool_name for result in runboard.tool_results] == [
        "write_file",
        "read_file",
        "rg_search",
        "run_shell",
    ]


def test_tool_executor_rejects_unknown_and_invalid_tool_calls(tmp_path: Path) -> None:
    context = ToolRuntimeContext(
        run_id="run-tools",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
    )
    executor = ToolExecutor(build_default_registry())

    unknown = executor.execute(
        ToolCallIR(
            tool_call_id="tool-1",
            tool_name="run_vcs",
            arguments={},
            requested_by_call_id="call-1",
        ),
        context,
    )
    invalid = executor.execute(
        ToolCallIR(
            tool_call_id="tool-2",
            tool_name="read_file",
            arguments={},
            requested_by_call_id="call-1",
        ),
        context,
    )
    escaped = executor.execute(
        ToolCallIR(
            tool_call_id="tool-3",
            tool_name="read_file",
            arguments={"path": "../secret.txt"},
            requested_by_call_id="call-1",
        ),
        context,
    )

    assert unknown.ok is False
    assert unknown.error_kind == "unknown_tool"
    assert invalid.ok is False
    assert invalid.error_kind == "invalid_arguments"
    assert escaped.ok is False
    assert escaped.error_kind == "ValueError"


def test_task_handle_tools_start_poll_output_and_cancel(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    context = ToolRuntimeContext(
        run_id="run-tasks",
        cwd=workspace,
        artifact_dir=workspace / ".prism" / "artifacts",
    )
    executor = ToolExecutor(build_default_registry())

    start = executor.execute(
        ToolCallIR(
            tool_call_id="task-start",
            tool_name="task_start",
            arguments={
                "command": [
                    "python3",
                    "-u",
                    "-c",
                    "import time; print('task-ready'); time.sleep(10)",
                ]
            },
            requested_by_call_id="call-1",
        ),
        context,
    )
    task_id = str(start.metadata["task_id"])
    time.sleep(0.1)

    status = executor.execute(
        ToolCallIR(
            tool_call_id="task-status",
            tool_name="task_status",
            arguments={"task_id": task_id},
            requested_by_call_id="call-1",
        ),
        context,
    )
    output = executor.execute(
        ToolCallIR(
            tool_call_id="task-output",
            tool_name="task_output",
            arguments={"task_id": task_id},
            requested_by_call_id="call-1",
        ),
        context,
    )
    cancel = executor.execute(
        ToolCallIR(
            tool_call_id="task-cancel",
            tool_name="task_cancel",
            arguments={"task_id": task_id},
            requested_by_call_id="call-1",
        ),
        context,
    )

    assert start.ok is True
    assert start.tool_name == "task_start"
    assert status.metadata["status"] in {"running", "completed"}
    assert output.ok is True
    assert "task-ready" in (output.content or "")
    assert cancel.ok is True
    assert cancel.metadata["status"] == "cancelled"
    assert all(path.startswith(".prism/artifacts/tasks/") for path in start.artifact_ids)
