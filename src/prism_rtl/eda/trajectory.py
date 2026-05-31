from __future__ import annotations

from prism_rtl.ir.base import sha256_text
from prism_rtl.ir.eda import EdaToolFamily, EdaTrajectoryIR, ShellCommandIR
from prism_rtl.ir.tool import ToolResultIR


class EdaTrajectoryRecorder:
    """Normalize generic shell results into EDA trajectory records."""

    def from_shell_result(
        self,
        *,
        run_id: str,
        result: ToolResultIR,
        reason: str = "",
        input_artifacts: list[str] | None = None,
    ) -> EdaTrajectoryIR:
        command = _metadata_list(result, "command")
        cwd = str(result.metadata.get("cwd", ""))
        timeout_seconds = int(result.metadata.get("timeout_seconds", 1))
        return_code = _metadata_int(result, "return_code")
        shell_command = ShellCommandIR(
            command_id=result.tool_call_id,
            command=command,
            cwd=cwd,
            reason=reason,
            timeout_seconds=timeout_seconds,
            return_code=return_code,
            stdout_bytes=int(result.metrics.get("stdout_bytes", 0)),
            stderr_bytes=int(result.metrics.get("stderr_bytes", 0)),
            output_artifacts=result.artifact_ids,
        )
        return EdaTrajectoryIR(
            trajectory_id=f"eda-{sha256_text(result.tool_call_id)[:12]}",
            run_id=run_id,
            tool_family=classify_eda_tool(command[0] if command else ""),
            shell_command=shell_command,
            input_artifacts=input_artifacts or [],
            output_artifacts=result.artifact_ids,
            metrics={key: value for key, value in result.metrics.items()},
            verdict="pass" if result.ok else "fail",
            failure_hint=None if result.ok else result.summary,
            replayable=bool(command and cwd),
        )


def classify_eda_tool(executable: str) -> EdaToolFamily:
    name = executable.rsplit("/", maxsplit=1)[-1]
    if name in {"vcs", "vlogan", "vcs-simv", "simv"}:
        return "vcs"
    if name == "dc_shell":
        return "design_compiler"
    if name == "fm_shell":
        return "formality"
    if name == "pt_shell":
        return "primetime"
    if "mem" in name and "compiler" in name:
        return "memory_compiler"
    if name in {"iverilog", "vvp", "verilator", "yosys"}:
        return "open_source"
    return "unknown"


def _metadata_list(result: ToolResultIR, key: str) -> list[str]:
    value = result.metadata.get(key)
    if isinstance(value, list):
        return [str(item) for item in value]
    return []


def _metadata_int(result: ToolResultIR, key: str) -> int | None:
    value = result.metadata.get(key)
    if isinstance(value, int):
        return value
    return None
