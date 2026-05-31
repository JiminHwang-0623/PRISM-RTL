from __future__ import annotations

from pathlib import Path

from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.tools.registry import ToolRuntimeContext


class GlobTool:
    spec = ToolSpecIR(
        name="glob",
        description="Find workspace paths matching a glob pattern.",
        input_schema={
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "max_results": {"type": "integer"},
            },
            "required": ["pattern"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        pattern = str(call.arguments["pattern"])
        max_results = int(call.arguments.get("max_results", 200))
        matches = sorted(
            path.relative_to(context.cwd.resolve()).as_posix()
            for path in context.cwd.resolve().glob(pattern)
            if path.exists()
        )[:max_results]
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Found {len(matches)} paths",
            content="\n".join(matches),
            metrics={"matches": len(matches)},
        )


class RgSearchTool:
    spec = ToolSpecIR(
        name="rg_search",
        aliases=["grep"],
        description="Search UTF-8 text files in the workspace for a literal pattern.",
        input_schema={
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "glob": {"type": "string"},
                "max_results": {"type": "integer"},
            },
            "required": ["pattern"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        pattern = str(call.arguments["pattern"])
        glob_pattern = str(call.arguments.get("glob", "**/*"))
        max_results = int(call.arguments.get("max_results", 200))
        rows: list[str] = []
        for path in _candidate_files(context.cwd.resolve(), glob_pattern):
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except UnicodeDecodeError:
                continue
            for line_no, line in enumerate(lines, start=1):
                if pattern in line:
                    rel = path.relative_to(context.cwd.resolve()).as_posix()
                    rows.append(f"{rel}:{line_no}:{line}")
                    if len(rows) >= max_results:
                        break
            if len(rows) >= max_results:
                break
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Found {len(rows)} matches",
            content="\n".join(rows),
            metrics={"matches": len(rows)},
        )


def _candidate_files(root: Path, glob_pattern: str) -> list[Path]:
    return sorted(path for path in root.glob(glob_pattern) if path.is_file())
