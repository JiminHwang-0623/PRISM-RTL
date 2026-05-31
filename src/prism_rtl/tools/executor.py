from __future__ import annotations

from typing import Any

from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.tool import ToolCallIR, ToolResultIR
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
        handler = self.registry.resolve(call.tool_name)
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
        if runboard is not None:
            runboard.record_tool_result(result)
        return result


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
