from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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


class EditFileTool:
    spec = ToolSpecIR(
        name="edit_file",
        aliases=["file_edit"],
        description="Replace text in a UTF-8 file within the tool workspace.",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old": {"type": "string"},
                "new": {"type": "string"},
                "replace_all": {"type": "boolean"},
            },
            "required": ["path", "old", "new"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.WRITE],
        concurrency=ToolConcurrency.SERIAL,
        requires_permission=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        path = context.resolve_path(str(call.arguments["path"]))
        old = str(call.arguments["old"])
        new = str(call.arguments["new"])
        replace_all = bool(call.arguments.get("replace_all", False))
        replacements = _replace_in_file(path, old=old, new=new, replace_all=replace_all)
        artifact_id = path.relative_to(context.cwd.resolve()).as_posix()
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Edited {artifact_id}",
            artifact_ids=[artifact_id],
            metrics={"bytes": path.stat().st_size, "replacements": replacements},
            metadata={"sha256": sha256_file(path), "replace_all": replace_all},
        )


class ApplyPatchTool:
    spec = ToolSpecIR(
        name="apply_patch",
        aliases=["patch_file"],
        description="Apply one or more exact text replacements inside the tool workspace.",
        input_schema={
            "type": "object",
            "properties": {
                "edits": {"type": "array"},
            },
            "required": ["edits"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.WRITE],
        concurrency=ToolConcurrency.SERIAL,
        requires_permission=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        edits = _parse_edits(call.arguments["edits"])
        changed_paths: list[str] = []
        total_replacements = 0
        for edit in edits:
            path = context.resolve_path(edit["path"])
            replacements = _replace_in_file(
                path,
                old=edit["old"],
                new=edit["new"],
                replace_all=edit["replace_all"],
            )
            total_replacements += replacements
            relative_path = path.relative_to(context.cwd.resolve()).as_posix()
            if relative_path not in changed_paths:
                changed_paths.append(relative_path)
        payload = {
            "changed_paths": changed_paths,
            "edits": len(edits),
            "replacements": total_replacements,
        }
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Applied {len(edits)} edits to {len(changed_paths)} files",
            content=json.dumps(payload, indent=2, sort_keys=True),
            artifact_ids=changed_paths,
            metrics={"edits": len(edits), "replacements": total_replacements},
            metadata=payload,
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


def _replace_in_file(path: Path, *, old: str, new: str, replace_all: bool) -> int:
    if old == "":
        raise ValueError("old text must be non-empty")
    content = path.read_text(encoding="utf-8")
    count = content.count(old)
    if count == 0:
        raise ValueError("old text was not found")
    if count > 1 and not replace_all:
        raise ValueError("old text matched more than once; set replace_all to true")
    path.write_text(content.replace(old, new, -1 if replace_all else 1), encoding="utf-8")
    return count if replace_all else 1


def _parse_edits(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise ValueError("edits must be a non-empty list")
    parsed: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"edit {index} must be an object")
        required = {"path", "old", "new"}
        missing = sorted(required - set(item))
        if missing:
            raise ValueError(f"edit {index} missing required keys: {', '.join(missing)}")
        parsed.append(
            {
                "path": str(item["path"]),
                "old": str(item["old"]),
                "new": str(item["new"]),
                "replace_all": bool(item.get("replace_all", False)),
            }
        )
    return parsed
