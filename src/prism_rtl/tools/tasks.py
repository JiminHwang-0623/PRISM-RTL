from __future__ import annotations

from pathlib import Path

from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.tools.registry import ToolRuntimeContext


class TaskStartTool:
    spec = ToolSpecIR(
        name="task_start",
        description="Start a long-running noninteractive command and return a durable task handle.",
        input_schema={
            "type": "object",
            "properties": {
                "command": {"type": "array"},
                "cwd": {"type": "string"},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.SHELL],
        concurrency=ToolConcurrency.EXCLUSIVE,
        requires_permission=True,
        artifact_policy="always_persist",
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        command = _parse_command(call.arguments["command"])
        cwd = (
            context.resolve_path(str(call.arguments["cwd"]))
            if "cwd" in call.arguments
            else context.cwd.resolve()
        )
        handle = context.task_registry.start(
            run_id=context.run_id,
            command=command,
            cwd=cwd,
            artifact_dir=context.ensure_artifact_dir(),
            env=dict(context.env),
        )
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Started task {handle.task_id}",
            content=handle.model_dump_json(indent=2),
            artifact_ids=_relative_artifact_ids(context, [handle.stdout_path, handle.stderr_path]),
            metrics={"pid": handle.pid},
            metadata={"task_id": handle.task_id, "status": handle.status},
        )


class TaskStatusTool:
    spec = ToolSpecIR(
        name="task_status",
        description="Poll a previously started long-running task handle.",
        input_schema={
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        handle = context.task_registry.poll(str(call.arguments["task_id"]))
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Task {handle.task_id} is {handle.status}",
            content=handle.model_dump_json(indent=2),
            metrics=_task_metrics(handle.status, handle.return_code),
            metadata={"task_id": handle.task_id, "status": handle.status},
        )


class TaskCancelTool:
    spec = ToolSpecIR(
        name="task_cancel",
        description="Cancel a previously started long-running task handle.",
        input_schema={
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.SHELL],
        concurrency=ToolConcurrency.EXCLUSIVE,
        requires_permission=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        handle = context.task_registry.cancel(str(call.arguments["task_id"]))
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Cancelled task {handle.task_id}",
            content=handle.model_dump_json(indent=2),
            metrics=_task_metrics(handle.status, handle.return_code),
            metadata={"task_id": handle.task_id, "status": handle.status},
        )


class TaskOutputTool:
    spec = ToolSpecIR(
        name="task_output",
        description="Read a persisted task output artifact by relative path or task_id.",
        input_schema={
            "type": "object",
            "properties": {
                "artifact_id": {"type": "string"},
                "task_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
        max_result_chars=80_000,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        if "task_id" in call.arguments:
            handle, content = context.task_registry.output(
                str(call.arguments["task_id"]),
                max_chars=self.spec.max_result_chars,
            )
            return ToolResultIR(
                tool_call_id=call.tool_call_id,
                tool_name=self.spec.name,
                ok=True,
                summary=f"Read task output {handle.task_id}",
                content=content,
                artifact_ids=_relative_artifact_ids(
                    context, [handle.stdout_path, handle.stderr_path]
                ),
                metrics=_task_metrics(handle.status, handle.return_code) | {"chars": len(content)},
                metadata={"task_id": handle.task_id, "status": handle.status},
            )
        if "artifact_id" not in call.arguments:
            raise ValueError("task_output requires artifact_id or task_id")
        path = context.resolve_path(str(call.arguments["artifact_id"]))
        content = path.read_text(encoding="utf-8")
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Read task artifact {path.relative_to(context.cwd.resolve())}",
            content=content[: self.spec.max_result_chars],
            metrics={"bytes": path.stat().st_size},
        )


def _parse_command(value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError("command must be a non-empty list of strings")
    command = [str(item) for item in value]
    if any(item.strip() == "" for item in command):
        raise ValueError("command entries must be non-empty")
    return command


def _task_metrics(status: str, return_code: int | None) -> dict[str, int | float | str]:
    metrics: dict[str, int | float | str] = {"status": status}
    if return_code is not None:
        metrics["return_code"] = return_code
    return metrics


def _relative_artifact_ids(context: ToolRuntimeContext, paths: list[str]) -> list[str]:
    cwd = context.cwd.resolve()
    artifact_ids: list[str] = []
    for value in paths:
        path = Path(value).resolve()
        artifact_ids.append(path.relative_to(cwd).as_posix() if cwd in path.parents else value)
    return artifact_ids
