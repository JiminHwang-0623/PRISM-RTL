from __future__ import annotations

import json
import time
from pathlib import Path

from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.tool import ToolCallIR
from prism_rtl.runtime.mcp import MCPResourceIR, MCPResourceRegistry
from prism_rtl.runtime.permissions import PermissionPolicy
from prism_rtl.tools import ToolExecutor, ToolRuntimeContext, build_default_registry


def test_default_registry_exposes_cache_stable_generic_tools() -> None:
    registry = build_default_registry()
    specs = registry.specs()

    assert [spec.name for spec in specs] == [
        "apply_patch",
        "artifact_register",
        "edit_file",
        "glob",
        "list_dir",
        "mcp_list_resources",
        "mcp_read_resource",
        "permission_request",
        "read_file",
        "rg_search",
        "run_shell",
        "subagent_dispatch",
        "subagent_status",
        "subagent_wait",
        "task_cancel",
        "task_output",
        "task_start",
        "task_status",
        "tool_search",
        "work_item_update",
        "write_file",
    ]
    assert registry.resolve("grep") is registry.resolve("rg_search")
    assert registry.resolve("bash") is registry.resolve("run_shell")
    assert registry.resolve("file_edit") is registry.resolve("edit_file")
    assert registry.resolve("patch_file") is registry.resolve("apply_patch")
    assert registry.resolve("todo_update") is registry.resolve("work_item_update")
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
    assert [execution.status for execution in runboard.tool_executions] == [
        "succeeded",
        "succeeded",
        "succeeded",
        "succeeded",
    ]
    assert [transaction.status for transaction in runboard.transactions] == [
        "committed",
        "committed",
        "committed",
        "committed",
    ]
    assert runboard.tool_results[0].metadata["execution_id"] == "exec-tool-1"
    assert runboard.tool_executions[0].runboard_transaction_id == "tool-tool-1"


def test_edit_and_patch_tools_apply_workspace_scoped_replacements(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "rtl" / "top.sv"
    source.parent.mkdir()
    source.write_text(
        "module top;\n  assign y = a;\nendmodule\n",
        encoding="utf-8",
    )
    context = ToolRuntimeContext(
        run_id="run-edit",
        cwd=workspace,
        artifact_dir=workspace / ".prism" / "artifacts",
    )
    runboard = RunBoardIR(run_id="run-edit")
    executor = ToolExecutor(build_default_registry())

    edit = executor.execute(
        ToolCallIR(
            tool_call_id="edit-1",
            tool_name="file_edit",
            arguments={
                "path": "rtl/top.sv",
                "old": "assign y = a;",
                "new": "assign y = a & b;",
            },
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )
    patch = executor.execute(
        ToolCallIR(
            tool_call_id="patch-1",
            tool_name="apply_patch",
            arguments={
                "edits": [
                    {
                        "path": "rtl/top.sv",
                        "old": "module top;",
                        "new": "module top(input logic a, b, output logic y);",
                    },
                    {
                        "path": "rtl/top.sv",
                        "old": "endmodule",
                        "new": "endmodule // top",
                    },
                ]
            },
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )

    assert edit.ok is True
    assert edit.tool_name == "edit_file"
    assert edit.metrics["replacements"] == 1
    assert patch.ok is True
    assert patch.artifact_ids == ["rtl/top.sv"]
    assert source.read_text(encoding="utf-8") == (
        "module top(input logic a, b, output logic y);\n  assign y = a & b;\nendmodule // top\n"
    )
    assert [execution.resolved_tool_name for execution in runboard.tool_executions] == [
        "edit_file",
        "apply_patch",
    ]
    assert [transaction.status for transaction in runboard.transactions] == [
        "committed",
        "committed",
    ]


def test_tool_executor_rejects_unknown_and_invalid_tool_calls(tmp_path: Path) -> None:
    context = ToolRuntimeContext(
        run_id="run-tools",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
    )
    runboard = RunBoardIR(run_id="run-subagents")
    executor = ToolExecutor(build_default_registry())

    unknown = executor.execute(
        ToolCallIR(
            tool_call_id="tool-1",
            tool_name="run_vcs",
            arguments={},
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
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


def test_permission_policy_blocks_side_effect_tool_before_execution(tmp_path: Path) -> None:
    context = ToolRuntimeContext(
        run_id="run-permissions",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
        permission_policy=PermissionPolicy(default_allow=False),
    )
    runboard = RunBoardIR(run_id="run-permissions")
    executor = ToolExecutor(build_default_registry())

    denied = executor.execute(
        ToolCallIR(
            tool_call_id="write-denied",
            tool_name="write_file",
            arguments={"path": "rtl/top.sv", "content": "module top; endmodule\n"},
            requested_by_call_id="call-1",
            reason="attempt file mutation without approval",
        ),
        context,
        runboard,
    )

    assert denied.ok is False
    assert denied.error_kind == "permission_denied"
    assert not (tmp_path / "rtl" / "top.sv").exists()
    assert denied.metadata["permission_decision"]["allowed"] is False
    assert runboard.tool_executions[0].status == "denied"
    assert runboard.tool_results[0].error_kind == "permission_denied"


def test_permission_request_reports_policy_decision_without_execution(tmp_path: Path) -> None:
    context = ToolRuntimeContext(
        run_id="run-permissions",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
        permission_policy=PermissionPolicy(
            default_allow=False,
            allowed_tools=frozenset({"run_shell"}),
        ),
    )
    executor = ToolExecutor(build_default_registry())

    result = executor.execute(
        ToolCallIR(
            tool_call_id="permission-check",
            tool_name="permission_request",
            arguments={"tool_name": "run_shell", "reason": "compile simulator"},
            requested_by_call_id="call-1",
        ),
        context,
    )
    payload = json.loads(result.content or "{}")

    assert result.ok is True
    assert payload["tool_name"] == "run_shell"
    assert payload["allowed"] is True
    assert payload["reason"] == "tool explicitly allowed"


def test_mcp_tools_list_and_read_registered_resources(tmp_path: Path) -> None:
    registry = MCPResourceRegistry(
        [
            MCPResourceIR(
                server="eda-notes",
                uri="mcp://eda/vcs-minimal",
                name="VCS minimal probe notes",
                description="Observed smoke probe shape.",
                mime_type="text/markdown",
                content="# VCS\ncompile logs and simv artifacts",
                metadata={"tool_family": "vcs"},
            )
        ]
    )
    context = ToolRuntimeContext(
        run_id="run-mcp",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
        mcp_registry=registry,
    )
    executor = ToolExecutor(build_default_registry())

    listed = executor.execute(
        ToolCallIR(
            tool_call_id="mcp-list",
            tool_name="mcp_list_resources",
            arguments={"server": "eda-notes"},
            requested_by_call_id="call-1",
        ),
        context,
    )
    read = executor.execute(
        ToolCallIR(
            tool_call_id="mcp-read",
            tool_name="mcp_read_resource",
            arguments={"server": "eda-notes", "uri": "mcp://eda/vcs-minimal"},
            requested_by_call_id="call-1",
        ),
        context,
    )
    payload = json.loads(listed.content or "{}")

    assert listed.ok is True
    assert payload["resources"][0]["uri"] == "mcp://eda/vcs-minimal"
    assert payload["resources"][0]["has_content"] is True
    assert read.ok is True
    assert read.content == "# VCS\ncompile logs and simv artifacts"
    assert read.metadata["mime_type"] == "text/markdown"


def test_tool_search_discovers_registry_without_full_schema_noise(tmp_path: Path) -> None:
    context = ToolRuntimeContext(
        run_id="run-tools",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
    )
    executor = ToolExecutor(build_default_registry())

    result = executor.execute(
        ToolCallIR(
            tool_call_id="tool-search",
            tool_name="tool_search",
            arguments={"query": "EDA shell command", "max_results": 3},
            requested_by_call_id="call-1",
        ),
        context,
    )

    payload = json.loads(result.content or "{}")
    match_names = [match["name"] for match in payload["matches"]]
    assert result.ok is True
    assert match_names[0] == "run_shell"
    assert "run_vcs" not in match_names
    assert result.metadata["matched_tools"][0] == "run_shell"
    assert result.metrics["catalog_size"] == len(build_default_registry().specs())
    assert "input_schema" not in payload["matches"][0]
    assert "required" in payload["matches"][0]


def test_artifact_register_hashes_file_and_records_runboard_event(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    artifact_path = workspace / "rtl" / "top.sv"
    artifact_path.parent.mkdir()
    artifact_path.write_text("module top; endmodule\n", encoding="utf-8")
    context = ToolRuntimeContext(
        run_id="run-artifacts",
        cwd=workspace,
        artifact_dir=workspace / ".prism" / "artifacts",
    )
    runboard = RunBoardIR(run_id="run-artifacts")
    executor = ToolExecutor(build_default_registry())

    result = executor.execute(
        ToolCallIR(
            tool_call_id="artifact-register",
            tool_name="artifact_register",
            arguments={
                "path": "rtl/top.sv",
                "kind": "rtl",
                "producer": "rtl_generator",
                "stage": "rtl_generation",
                "semantic_anchor": "candidate:a:rtl",
            },
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )

    assert result.ok is True
    assert result.artifact_ids == ["rtl/top.sv"]
    assert result.metadata["kind"] == "rtl"
    assert runboard.artifact_ids == ["rtl/top.sv"]
    assert runboard.artifacts[0].path == "rtl/top.sv"
    assert runboard.artifacts[0].anchor is not None
    assert runboard.artifacts[0].anchor.semantic_anchor == "candidate:a:rtl"
    assert [event.event_type for event in runboard.events] == [
        "artifact_registered",
        "tool_execution",
        "tool_result",
        "transaction_committed",
    ]


def test_work_item_update_records_typed_runboard_item(tmp_path: Path) -> None:
    context = ToolRuntimeContext(
        run_id="run-work-items",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
    )
    runboard = RunBoardIR(run_id="run-work-items")
    executor = ToolExecutor(build_default_registry())

    result = executor.execute(
        ToolCallIR(
            tool_call_id="work-item-update",
            tool_name="work_item_update",
            arguments={
                "item_id": "wi-plan-aes",
                "title": "Plan AES stage-aware microarchitecture",
                "status": "in_progress",
                "owner_role": "microarchitecture_planner",
                "related_work_order_id": "wo-plan-aes",
                "note": "waiting on program analysis evidence",
            },
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )

    assert result.ok is True
    assert result.metadata["item_id"] == "wi-plan-aes"
    assert runboard.work_items[0].item_id == "wi-plan-aes"
    assert runboard.work_items[0].status == "in_progress"
    assert runboard.work_items[0].owner_role == "microarchitecture_planner"
    assert runboard.work_items[0].related_work_order_id == "wo-plan-aes"
    created_at = runboard.work_items[0].created_at
    completed = executor.execute(
        ToolCallIR(
            tool_call_id="work-item-complete",
            tool_name="todo_update",
            arguments={
                "item_id": "wi-plan-aes",
                "title": "Plan AES stage-aware microarchitecture",
                "status": "completed",
                "owner_role": "microarchitecture_planner",
                "related_work_order_id": "wo-plan-aes",
            },
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )

    assert completed.ok is True
    assert len(runboard.work_items) == 1
    assert runboard.work_items[0].created_at == created_at
    assert runboard.work_items[0].model_dump(mode="json")["status"] == "completed"
    assert [event.event_type for event in runboard.events] == [
        "work_item_updated",
        "tool_execution",
        "tool_result",
        "transaction_committed",
        "work_item_updated",
        "tool_execution",
        "tool_result",
        "transaction_committed",
    ]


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


def test_subagent_tools_dispatch_status_and_wait_on_typed_work_order(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    context = ToolRuntimeContext(
        run_id="run-subagents",
        cwd=workspace,
        artifact_dir=workspace / ".prism" / "artifacts",
    )
    runboard = RunBoardIR(run_id="run-subagents")
    executor = ToolExecutor(build_default_registry())
    work_order = {
        "work_order_id": "wo-plan-aes",
        "run_id": "run-subagents",
        "agent_role": "microarchitecture_planner",
        "inputs": {"kernel": "aes", "objective": "propose stage-aware plan"},
        "expected_output_schema": "MicroarchitecturePlanSetIR",
        "allowed_tools": ["read_file", "rg_search"],
        "expected_artifacts": ["microarchitecture_plan_set"],
        "timeout_seconds": 45,
        "retry_policy": {"max_attempts": 2},
        "merge_policy": "proposal_only",
    }

    dispatch = executor.execute(
        ToolCallIR(
            tool_call_id="subagent-dispatch",
            tool_name="subagent_dispatch",
            arguments={"work_order": work_order},
            requested_by_call_id="call-1",
        ),
        context,
        runboard,
    )
    session_id = str(dispatch.metadata["session_id"])
    status = executor.execute(
        ToolCallIR(
            tool_call_id="subagent-status",
            tool_name="subagent_status",
            arguments={"session_id": session_id},
            requested_by_call_id="call-1",
        ),
        context,
    )
    wait = executor.execute(
        ToolCallIR(
            tool_call_id="subagent-wait",
            tool_name="subagent_wait",
            arguments={"session_id": session_id},
            requested_by_call_id="call-1",
        ),
        context,
    )

    assert dispatch.ok is True
    assert dispatch.metadata["work_order_id"] == "wo-plan-aes"
    assert dispatch.metadata["status"] == "completed"
    assert runboard.active_work_orders == []
    assert runboard.completed_work_orders == ["wo-plan-aes"]
    assert status.ok is True
    assert status.metadata["agent_role"] == "microarchitecture_planner"
    assert wait.ok is True
    assert wait.metadata["expected_output_schema"] == "MicroarchitecturePlanSetIR"
    assert "MicroarchitecturePlanSetIR" in (wait.content or "")


def test_subagent_dispatch_rejects_invalid_work_order(tmp_path: Path) -> None:
    context = ToolRuntimeContext(
        run_id="run-subagents",
        cwd=tmp_path,
        artifact_dir=tmp_path / "artifacts",
    )
    executor = ToolExecutor(build_default_registry())

    result = executor.execute(
        ToolCallIR(
            tool_call_id="subagent-invalid",
            tool_name="subagent_dispatch",
            arguments={
                "work_order": {
                    "work_order_id": "wo-invalid",
                    "run_id": "run-subagents",
                    "agent_role": "microarchitecture_planner",
                    "inputs": {},
                }
            },
            requested_by_call_id="call-1",
        ),
        context,
    )

    assert result.ok is False
    assert result.error_kind == "ValidationError"
