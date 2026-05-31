from __future__ import annotations

import json
from typing import Any

from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.runtime.mcp import MCPResourceIR
from prism_rtl.tools.registry import ToolRuntimeContext


class McpListResourcesTool:
    spec = ToolSpecIR(
        name="mcp_list_resources",
        aliases=["list_mcp_resources"],
        description="List typed MCP resources registered with the PRISM runtime.",
        input_schema={
            "type": "object",
            "properties": {"server": {"type": "string"}},
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
        artifact_policy="inline",
        always_load=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        server = str(call.arguments["server"]) if "server" in call.arguments else None
        resources = context.mcp_registry.list(server=server)
        payload = {
            "server": server,
            "resources": [_summary(resource) for resource in resources],
        }
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Listed {len(resources)} MCP resources",
            content=json.dumps(payload, indent=2, sort_keys=True),
            metrics={"resources": len(resources)},
            metadata={"servers": sorted({resource.server for resource in resources})},
        )


class McpReadResourceTool:
    spec = ToolSpecIR(
        name="mcp_read_resource",
        aliases=["read_mcp_resource"],
        description="Read a typed MCP resource from the PRISM runtime registry.",
        input_schema={
            "type": "object",
            "properties": {
                "uri": {"type": "string"},
                "server": {"type": "string"},
            },
            "required": ["uri"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
        max_result_chars=80_000,
        artifact_policy="inline",
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        server = str(call.arguments["server"]) if "server" in call.arguments else None
        resource = context.mcp_registry.read(str(call.arguments["uri"]), server=server)
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Read MCP resource {resource.server}:{resource.uri}",
            content=resource.content[: self.spec.max_result_chars],
            metrics={"chars": len(resource.content)},
            metadata={
                "server": resource.server,
                "uri": resource.uri,
                "name": resource.name,
                "description": resource.description,
                "mime_type": resource.mime_type,
                "metadata": resource.metadata,
            },
        )


def _summary(resource: MCPResourceIR) -> dict[str, Any]:
    return {
        "server": resource.server,
        "uri": resource.uri,
        "name": resource.name,
        "description": resource.description,
        "mime_type": resource.mime_type,
        "has_content": bool(resource.content),
        "metadata": resource.metadata,
    }
