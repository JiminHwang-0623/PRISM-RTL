from __future__ import annotations

from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.ir.transaction import WorkOrderIR
from prism_rtl.runtime.subagents import SubagentSessionIR
from prism_rtl.tools.registry import ToolRuntimeContext


class SubagentDispatchTool:
    spec = ToolSpecIR(
        name="subagent_dispatch",
        description="Dispatch a bounded typed WorkOrderIR to a PRISM subagent session.",
        input_schema={
            "type": "object",
            "properties": {"work_order": {"type": "object"}},
            "required": ["work_order"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.WRITE],
        concurrency=ToolConcurrency.SERIAL,
        requires_permission=True,
        artifact_policy="always_persist",
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        work_order = WorkOrderIR.model_validate(call.arguments["work_order"])
        session = context.subagent_registry.dispatch(work_order)
        return _session_result(
            call,
            self.spec.name,
            session,
            f"Dispatched {session.session_id}",
            ok=session.status == "completed",
        )


class SubagentStatusTool:
    spec = ToolSpecIR(
        name="subagent_status",
        description="Read the status of a previously dispatched PRISM subagent session.",
        input_schema={
            "type": "object",
            "properties": {"session_id": {"type": "string"}},
            "required": ["session_id"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        session = context.subagent_registry.status(str(call.arguments["session_id"]))
        return _session_result(call, self.spec.name, session, f"Subagent {session.status}", ok=True)


class SubagentWaitTool:
    spec = ToolSpecIR(
        name="subagent_wait",
        description="Wait for and return the result of a PRISM subagent session.",
        input_schema={
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "timeout_seconds": {"type": "integer"},
            },
            "required": ["session_id"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
        max_result_chars=80_000,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        timeout_seconds = (
            int(call.arguments["timeout_seconds"]) if "timeout_seconds" in call.arguments else None
        )
        session = context.subagent_registry.wait(
            str(call.arguments["session_id"]),
            timeout_seconds=timeout_seconds,
        )
        return _session_result(
            call,
            self.spec.name,
            session,
            f"Subagent {session.status}",
            ok=session.status == "completed",
        )


def _session_result(
    call: ToolCallIR,
    tool_name: str,
    session: SubagentSessionIR,
    summary: str,
    *,
    ok: bool,
) -> ToolResultIR:
    work_order = session.work_order
    return ToolResultIR(
        tool_call_id=call.tool_call_id,
        tool_name=tool_name,
        ok=ok,
        summary=summary,
        content=session.model_dump_json(indent=2),
        artifact_ids=session.artifact_ids,
        metrics={
            "allowed_tools": len(work_order.allowed_tools),
            "expected_artifacts": len(work_order.expected_artifacts),
        },
        error_kind=session.error,
        metadata={
            "session_id": session.session_id,
            "work_order_id": work_order.work_order_id,
            "agent_role": work_order.agent_role,
            "status": session.status,
            "expected_output_schema": work_order.expected_output_schema,
        },
    )
