from __future__ import annotations

from pathlib import Path

from prism_rtl.eda.trajectory import EdaTrajectoryRecorder
from prism_rtl.ir.eda import EdaTrajectoryIR
from prism_rtl.ir.tool import ToolResultIR


class FakeEdaBackend:
    """Generate license-free EDA trajectories for CI and examples."""

    def __init__(self, cwd: Path) -> None:
        self.cwd = cwd
        self.recorder = EdaTrajectoryRecorder()

    def run(
        self,
        *,
        run_id: str,
        input_artifacts: list[str],
        tools: list[str] | None = None,
        fail_at: str | None = None,
    ) -> list[EdaTrajectoryIR]:
        selected_tools = tools or ["vcs", "dc_shell", "fm_shell", "pt_shell"]
        return [
            self.recorder.from_shell_result(
                run_id=run_id,
                result=self._fake_shell_result(tool_name=tool, ok=tool != fail_at),
                reason=f"fake {tool} trajectory",
                input_artifacts=input_artifacts,
            )
            for tool in selected_tools
        ]

    def _fake_shell_result(self, *, tool_name: str, ok: bool) -> ToolResultIR:
        return_code = 0 if ok else 1
        content = f"PRISM fake {tool_name} {'PASS' if ok else 'FAIL'}\n"
        return ToolResultIR(
            tool_call_id=f"fake-{tool_name}",
            tool_name="run_shell",
            ok=ok,
            summary=f"Command exited {return_code}: {tool_name}",
            content=content,
            metrics={
                "return_code": return_code,
                "stdout_bytes": len(content.encode()),
                "stderr_bytes": 0,
            },
            error_kind=None if ok else "nonzero_exit",
            metadata={
                "command": [tool_name, "--prism-fake"],
                "cwd": self.cwd.as_posix(),
                "timeout_seconds": 1,
                "return_code": return_code,
            },
        )
