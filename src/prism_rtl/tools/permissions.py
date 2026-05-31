from __future__ import annotations

from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.tools.registry import ToolRuntimeContext


class PermissionRequestTool:
    spec = ToolSpecIR(
        name="permission_request",
        description="Check whether the current PRISM permission policy would allow a tool call.",
        input_schema={
            "type": "object",
            "properties": {
                "tool_name": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["tool_name"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.HUMAN],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
        artifact_policy="inline",
        always_load=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        tool_name = str(call.arguments["tool_name"])
        spec = _find_spec(tool_name, context.tool_catalog)
        if spec is None:
            return ToolResultIR(
                tool_call_id=call.tool_call_id,
                tool_name=self.spec.name,
                ok=False,
                summary=f"Unknown tool: {tool_name}",
                error_kind="unknown_tool",
            )
        requested_call = ToolCallIR(
            tool_call_id=call.tool_call_id,
            tool_name=tool_name,
            arguments={},
            requested_by_call_id=call.requested_by_call_id,
            reason=str(call.arguments.get("reason", call.reason)),
        )
        decision = context.permission_policy.decide(spec, requested_call)
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Permission {'allowed' if decision.allowed else 'denied'} for {tool_name}",
            content=decision.model_dump_json(indent=2),
            metadata={"permission_decision": decision.model_dump(mode="json")},
        )


def _find_spec(tool_name: str, catalog: tuple[ToolSpecIR, ...]) -> ToolSpecIR | None:
    for spec in catalog:
        if spec.matches(tool_name):
            return spec
    return None
