from __future__ import annotations

import os
import subprocess
from pathlib import Path

from prism_rtl.ir.base import sha256_file
from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.tools.registry import ToolRuntimeContext


class RunShellTool:
    spec = ToolSpecIR(
        name="run_shell",
        aliases=["bash"],
        description=(
            "Run a noninteractive command list inside the tool workspace. "
            "Use this for shell-native work, including EDA commands."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "command": {"type": "array"},
                "cwd": {"type": "string"},
                "timeout_seconds": {"type": "integer"},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.SHELL],
        concurrency=ToolConcurrency.EXCLUSIVE,
        requires_permission=True,
        timeout_seconds=60,
        max_result_chars=20_000,
        artifact_policy="persist_large",
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        command = _parse_command(call.arguments["command"])
        cwd = (
            context.resolve_path(str(call.arguments["cwd"]))
            if "cwd" in call.arguments
            else context.cwd.resolve()
        )
        timeout = int(call.arguments.get("timeout_seconds", context.default_timeout_seconds))
        env = {**os.environ, **dict(context.env)}
        completed = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
        combined = _format_output(completed.stdout, completed.stderr)
        artifact_ids: list[str] = []
        metadata: dict[str, object] = {
            "command": command,
            "cwd": cwd.as_posix(),
            "timeout_seconds": timeout,
            "return_code": completed.returncode,
        }
        content = combined
        if len(combined) > self.spec.max_result_chars:
            artifact_path = _persist_shell_output(call, context, combined)
            artifact_ids.append(artifact_path.relative_to(context.cwd.resolve()).as_posix())
            metadata["output_sha256"] = sha256_file(artifact_path)
            content = combined[: self.spec.max_result_chars]
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=completed.returncode == 0,
            summary=f"Command exited {completed.returncode}: {command[0]}",
            content=content,
            artifact_ids=artifact_ids,
            metrics={
                "return_code": completed.returncode,
                "stdout_bytes": len(completed.stdout.encode()),
                "stderr_bytes": len(completed.stderr.encode()),
            },
            error_kind=None if completed.returncode == 0 else "nonzero_exit",
            metadata=metadata,
        )


def _parse_command(value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError("command must be a non-empty list of strings")
    command = [str(item) for item in value]
    if any(item.strip() == "" for item in command):
        raise ValueError("command entries must be non-empty")
    return command


def _format_output(stdout: str, stderr: str) -> str:
    if stderr:
        return f"{stdout}\n[stderr]\n{stderr}"
    return stdout


def _persist_shell_output(call: ToolCallIR, context: ToolRuntimeContext, output: str) -> Path:
    artifact_dir = context.ensure_artifact_dir()
    path = artifact_dir / f"{call.tool_call_id}-shell-output.txt"
    path.write_text(output, encoding="utf-8")
    return path
