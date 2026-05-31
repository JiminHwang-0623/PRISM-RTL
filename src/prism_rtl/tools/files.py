from __future__ import annotations

from pathlib import Path

from prism_rtl.ir.base import sha256_file
from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.tools.registry import ToolRuntimeContext


class ReadFileTool:
    spec = ToolSpecIR(
        name="read_file",
        description="Read a UTF-8 text file within the tool workspace.",
        input_schema={
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
        max_result_chars=80_000,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        path = context.resolve_path(str(call.arguments["path"]))
        content = _read_text(path)
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Read {path.relative_to(context.cwd.resolve())}",
            content=content[: self.spec.max_result_chars],
            metrics={"bytes": path.stat().st_size},
            metadata={"sha256": sha256_file(path)},
        )


class WriteFileTool:
    spec = ToolSpecIR(
        name="write_file",
        description="Write a UTF-8 text file within the tool workspace.",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "create_parents": {"type": "boolean"},
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.WRITE],
        concurrency=ToolConcurrency.SERIAL,
        read_only=False,
        requires_permission=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        path = context.resolve_path(str(call.arguments["path"]))
        if bool(call.arguments.get("create_parents", True)):
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(call.arguments["content"]), encoding="utf-8")
        artifact_id = path.relative_to(context.cwd.resolve()).as_posix()
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Wrote {artifact_id}",
            artifact_ids=[artifact_id],
            metrics={"bytes": path.stat().st_size},
            metadata={"sha256": sha256_file(path)},
        )


class ListDirTool:
    spec = ToolSpecIR(
        name="list_dir",
        aliases=["ls"],
        description="List directory entries within the tool workspace.",
        input_schema={
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        path = context.resolve_path(str(call.arguments["path"]))
        entries = sorted(_format_entry(entry) for entry in path.iterdir())
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Listed {path.relative_to(context.cwd.resolve())}",
            content="\n".join(entries),
            metrics={"entries": len(entries)},
        )


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _format_entry(path: Path) -> str:
    suffix = "/" if path.is_dir() else ""
    return f"{path.name}{suffix}"
