from __future__ import annotations

from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.tools.registry import ToolRuntimeContext


class TaskOutputTool:
    spec = ToolSpecIR(
        name="task_output",
        description="Read a persisted task output artifact by relative path.",
        input_schema={
            "type": "object",
            "properties": {"artifact_id": {"type": "string"}},
            "required": ["artifact_id"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
        max_result_chars=80_000,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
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
