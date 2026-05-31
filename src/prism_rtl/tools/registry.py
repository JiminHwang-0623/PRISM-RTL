from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from prism_rtl.ir.tool import ToolCallIR, ToolResultIR, ToolSpecIR
from prism_rtl.runtime.mcp import MCPResourceRegistry
from prism_rtl.runtime.permissions import PermissionPolicy
from prism_rtl.runtime.subagents import SubagentDispatchRegistry
from prism_rtl.runtime.task_handles import TaskHandleRegistry


@dataclass(frozen=True)
class ToolRuntimeContext:
    run_id: str
    cwd: Path
    artifact_dir: Path
    env: Mapping[str, str] = field(default_factory=dict)
    default_timeout_seconds: int = 60
    max_result_chars: int = 20_000
    task_registry: TaskHandleRegistry = field(default_factory=TaskHandleRegistry)
    subagent_registry: SubagentDispatchRegistry = field(default_factory=SubagentDispatchRegistry)
    tool_catalog: tuple[ToolSpecIR, ...] = ()
    permission_policy: PermissionPolicy = field(default_factory=PermissionPolicy)
    mcp_registry: MCPResourceRegistry = field(default_factory=MCPResourceRegistry)

    def resolve_path(self, value: str) -> Path:
        raw = Path(value)
        candidate = raw if raw.is_absolute() else self.cwd / raw
        resolved = candidate.resolve()
        cwd_resolved = self.cwd.resolve()
        if resolved != cwd_resolved and cwd_resolved not in resolved.parents:
            raise ValueError(f"path escapes tool workspace: {value}")
        return resolved

    def ensure_artifact_dir(self) -> Path:
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        return self.artifact_dir


class ToolHandler(Protocol):
    spec: ToolSpecIR

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        """Execute a validated tool call."""


class ToolRegistry:
    def __init__(self, handlers: list[ToolHandler] | None = None) -> None:
        self._handlers: dict[str, ToolHandler] = {}
        self._aliases: dict[str, str] = {}
        for handler in handlers or []:
            self.register(handler)

    def register(self, handler: ToolHandler) -> None:
        if handler.spec.name in self._handlers:
            raise ValueError(f"duplicate tool name: {handler.spec.name}")
        self._handlers[handler.spec.name] = handler
        for alias in handler.spec.aliases:
            if alias in self._aliases:
                raise ValueError(f"duplicate tool alias: {alias}")
            self._aliases[alias] = handler.spec.name

    def resolve(self, name: str) -> ToolHandler | None:
        canonical = self._aliases.get(name, name)
        return self._handlers.get(canonical)

    def specs(self) -> list[ToolSpecIR]:
        return sorted(
            (handler.spec for handler in self._handlers.values()), key=lambda spec: spec.name
        )


def build_default_registry() -> ToolRegistry:
    from prism_rtl.tools.artifacts import ArtifactRegisterTool
    from prism_rtl.tools.files import (
        ApplyPatchTool,
        EditFileTool,
        ListDirTool,
        ReadFileTool,
        WriteFileTool,
    )
    from prism_rtl.tools.mcp import McpListResourcesTool, McpReadResourceTool
    from prism_rtl.tools.permissions import PermissionRequestTool
    from prism_rtl.tools.search import GlobTool, RgSearchTool
    from prism_rtl.tools.shell import RunShellTool
    from prism_rtl.tools.subagents import SubagentDispatchTool, SubagentStatusTool, SubagentWaitTool
    from prism_rtl.tools.tasks import TaskCancelTool, TaskOutputTool, TaskStartTool, TaskStatusTool
    from prism_rtl.tools.tool_search import ToolSearchTool
    from prism_rtl.tools.work_items import WorkItemUpdateTool

    return ToolRegistry(
        [
            ArtifactRegisterTool(),
            ApplyPatchTool(),
            EditFileTool(),
            ReadFileTool(),
            WriteFileTool(),
            ListDirTool(),
            McpListResourcesTool(),
            McpReadResourceTool(),
            PermissionRequestTool(),
            GlobTool(),
            RgSearchTool(),
            RunShellTool(),
            SubagentDispatchTool(),
            SubagentStatusTool(),
            SubagentWaitTool(),
            TaskStartTool(),
            TaskStatusTool(),
            TaskOutputTool(),
            TaskCancelTool(),
            ToolSearchTool(),
            WorkItemUpdateTool(),
        ]
    )
