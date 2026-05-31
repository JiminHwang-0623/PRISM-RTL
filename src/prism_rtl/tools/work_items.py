from __future__ import annotations

from typing import cast

from prism_rtl.ir.runboard import WorkItemIR, WorkItemStatus
from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.tools.registry import ToolRuntimeContext


class WorkItemUpdateTool:
    spec = ToolSpecIR(
        name="work_item_update",
        aliases=["todo_update"],
        search_hint="update agent todo work item status",
        description="Record or update an agent-visible work item in the PRISM RunBoard trace.",
        input_schema={
            "type": "object",
            "properties": {
                "item_id": {"type": "string"},
                "title": {"type": "string"},
                "status": {
                    "type": "string",
                    "enum": ["pending", "in_progress", "completed", "blocked", "cancelled"],
                },
                "owner_role": {"type": "string"},
                "related_work_order_id": {"type": "string"},
                "note": {"type": "string"},
            },
            "required": ["item_id", "title", "status"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.WRITE],
        concurrency=ToolConcurrency.SERIAL,
        requires_permission=False,
        artifact_policy="inline",
        prompt_cache_group="builtin_state",
        always_load=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        _ = context
        item = WorkItemIR(
            item_id=str(call.arguments["item_id"]),
            title=str(call.arguments["title"]),
            status=cast(WorkItemStatus, str(call.arguments["status"])),
            owner_role=_optional_string(call.arguments.get("owner_role")),
            related_work_order_id=_optional_string(call.arguments.get("related_work_order_id")),
            note=str(call.arguments.get("note", "")),
        )
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Updated work item {item.item_id}: {item.status}",
            content=item.model_dump_json(indent=2),
            metadata={
                "work_item": item.model_dump(mode="json"),
                "item_id": item.item_id,
                "status": item.status,
            },
        )


def _optional_string(value: object) -> str | None:
    if value is None:
        return None
    return str(value)
