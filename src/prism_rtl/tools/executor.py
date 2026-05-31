from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any

from prism_rtl.ir.artifacts import ArtifactReferenceIR
from prism_rtl.ir.base import stable_json_hash, utc_now
from prism_rtl.ir.runboard import RunBoardIR, WorkItemIR
from prism_rtl.ir.tool import (
    ToolCallIR,
    ToolExecutionIR,
    ToolExecutionStatus,
    ToolResultIR,
    ToolSpecIR,
)
from prism_rtl.runtime.runboard_transactions import RunBoardTransactionManager
from prism_rtl.tools.registry import ToolRegistry, ToolRuntimeContext


class ToolExecutor:
    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    def execute(
        self,
        call: ToolCallIR,
        context: ToolRuntimeContext,
        runboard: RunBoardIR | None = None,
    ) -> ToolResultIR:
        started_at = utc_now()
        context = _with_tool_catalog(context, self.registry)
        handler = self.registry.resolve(call.tool_name)
        spec = handler.spec if handler is not None else None
        if handler is None:
            result = ToolResultIR(
                tool_call_id=call.tool_call_id,
                tool_name=call.tool_name,
                ok=False,
                summary=f"Unknown tool: {call.tool_name}",
                error_kind="unknown_tool",
            )
        else:
            validation_error = _validate_arguments(handler.spec.input_schema, call.arguments)
            if validation_error is not None:
                result = ToolResultIR(
                    tool_call_id=call.tool_call_id,
                    tool_name=handler.spec.name,
                    ok=False,
                    summary=validation_error,
                    error_kind="invalid_arguments",
                )
            else:
                decision = context.permission_policy.decide(handler.spec, call)
                if not decision.allowed:
                    result = ToolResultIR(
                        tool_call_id=call.tool_call_id,
                        tool_name=handler.spec.name,
                        ok=False,
                        summary=f"Permission denied for {handler.spec.name}: {decision.reason}",
                        error_kind="permission_denied",
                        metadata={"permission_decision": decision.model_dump(mode="json")},
                    )
                else:
                    try:
                        result = handler.run(call, context)
                    except Exception as exc:
                        result = ToolResultIR(
                            tool_call_id=call.tool_call_id,
                            tool_name=handler.spec.name,
                            ok=False,
                            summary=str(exc),
                            error_kind=exc.__class__.__name__,
                        )
                    result = _attach_permission_decision(result, decision)
        if runboard is not None:
            transaction_id = f"tool-{call.tool_call_id}"
            execution = _execution_record(
                call=call,
                context=context,
                spec=spec,
                result=result,
                transaction_id=transaction_id,
                started_at=started_at,
            )
            result = result.model_copy(
                update={
                    "metadata": result.metadata
                    | {
                        "execution_id": execution.execution_id,
                        "runboard_transaction_id": transaction_id,
                    }
                }
            )
            execution = execution.model_copy(
                update={"result_hash": stable_json_hash(result.model_dump(mode="json"))}
            )
            RunBoardTransactionManager(runboard).commit(
                transaction_id=transaction_id,
                summary=f"Record tool execution {call.tool_call_id}:{result.tool_name}",
                apply=lambda board: _record_tool_result(board, execution, result),
            )
        return result


def _with_tool_catalog(context: ToolRuntimeContext, registry: ToolRegistry) -> ToolRuntimeContext:
    if context.tool_catalog:
        return context
    return replace(context, tool_catalog=tuple(registry.specs()))


def _attach_permission_decision(result: ToolResultIR, decision: object) -> ToolResultIR:
    if not hasattr(decision, "model_dump"):
        return result
    decision_payload = decision.model_dump(mode="json")
    if (
        not decision_payload["requires_permission"]
        and not decision_payload["destructive"]
        and not decision_payload["open_world"]
    ):
        return result
    return result.model_copy(
        update={"metadata": result.metadata | {"permission_decision": decision_payload}}
    )


def _execution_record(
    *,
    call: ToolCallIR,
    context: ToolRuntimeContext,
    spec: ToolSpecIR | None,
    result: ToolResultIR,
    transaction_id: str,
    started_at: datetime,
) -> ToolExecutionIR:
    permission_decision = result.metadata.get("permission_decision")
    return ToolExecutionIR(
        execution_id=f"exec-{call.tool_call_id}",
        run_id=context.run_id,
        tool_call_id=call.tool_call_id,
        requested_tool_name=call.tool_name,
        resolved_tool_name=spec.name if spec is not None else None,
        status=_execution_status(result),
        ok=result.ok,
        input_hash=stable_json_hash(call.model_dump(mode="json")),
        result_hash=None,
        summary=result.summary,
        side_effects=[str(effect) for effect in spec.side_effects] if spec is not None else [],
        concurrency=str(spec.concurrency) if spec is not None else None,
        read_only=spec.read_only if spec is not None else False,
        destructive=spec.destructive if spec is not None else False,
        open_world=spec.open_world if spec is not None else False,
        requires_permission=spec.requires_permission if spec is not None else False,
        permission_decision=permission_decision if isinstance(permission_decision, dict) else None,
        artifact_policy=spec.artifact_policy if spec is not None else None,
        artifact_ids=result.artifact_ids,
        error_kind=result.error_kind,
        runboard_transaction_id=transaction_id,
        started_at=started_at,
        completed_at=utc_now(),
    )


def _execution_status(result: ToolResultIR) -> ToolExecutionStatus:
    if result.ok:
        return "succeeded"
    if result.error_kind == "permission_denied":
        return "denied"
    if result.error_kind == "invalid_arguments":
        return "invalid"
    if result.error_kind == "unknown_tool":
        return "unknown_tool"
    return "failed"


def _validate_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> str | None:
    required = schema.get("required", [])
    if isinstance(required, list):
        for key in required:
            if isinstance(key, str) and key not in arguments:
                return f"Missing required argument: {key}"
    properties = schema.get("properties", {})
    if isinstance(properties, dict):
        for key, spec in properties.items():
            if key not in arguments or not isinstance(spec, dict):
                continue
            expected_type = spec.get("type")
            if isinstance(expected_type, str) and not _matches_json_type(
                arguments[key], expected_type
            ):
                return f"Argument {key} must be {expected_type}"
    additional = schema.get("additionalProperties")
    if additional is False and isinstance(properties, dict):
        allowed = set(properties)
        extra = sorted(set(arguments) - allowed)
        if extra:
            return f"Unexpected arguments: {', '.join(extra)}"
    return None


def _matches_json_type(value: object, expected_type: str) -> bool:
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return (isinstance(value, int | float)) and not isinstance(value, bool)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "object":
        return isinstance(value, dict)
    return True


def _record_work_order_status(runboard: RunBoardIR, result: ToolResultIR) -> None:
    if not result.tool_name.startswith("subagent_"):
        return
    raw_work_order_id = result.metadata.get("work_order_id")
    raw_status = result.metadata.get("status")
    if not isinstance(raw_work_order_id, str) or not isinstance(raw_status, str):
        return
    if raw_status == "running":
        if raw_work_order_id not in runboard.active_work_orders:
            runboard.active_work_orders.append(raw_work_order_id)
        return
    if raw_status in {"completed", "failed", "cancelled"}:
        runboard.active_work_orders = [
            work_order_id
            for work_order_id in runboard.active_work_orders
            if work_order_id != raw_work_order_id
        ]
        if raw_status == "completed" and raw_work_order_id not in runboard.completed_work_orders:
            runboard.completed_work_orders.append(raw_work_order_id)


def _record_artifact_reference(runboard: RunBoardIR, result: ToolResultIR) -> None:
    if result.tool_name != "artifact_register" or not result.ok:
        return
    raw_artifact = result.metadata.get("artifact")
    if not isinstance(raw_artifact, dict):
        return
    runboard.record_artifact(ArtifactReferenceIR.model_validate(raw_artifact))


def _record_work_item_update(runboard: RunBoardIR, result: ToolResultIR) -> None:
    if result.tool_name != "work_item_update" or not result.ok:
        return
    raw_work_item = result.metadata.get("work_item")
    if not isinstance(raw_work_item, dict):
        return
    runboard.record_work_item(WorkItemIR.model_validate(raw_work_item))


def _record_tool_result(
    runboard: RunBoardIR,
    execution: ToolExecutionIR,
    result: ToolResultIR,
) -> None:
    _record_artifact_reference(runboard, result)
    _record_work_order_status(runboard, result)
    _record_work_item_update(runboard, result)
    runboard.record_tool_execution(execution)
    runboard.record_tool_result(result)
