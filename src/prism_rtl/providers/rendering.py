from __future__ import annotations

import json
from typing import Any

from prism_rtl.ir.agent_call import AgentCallIR, PromptBlockIR


def render_blocks(blocks: list[PromptBlockIR]) -> str:
    parts: list[str] = []
    for block in blocks:
        parts.append(f'<{block.kind} id="{block.block_id}">\n{block.content}\n</{block.kind}>')
    return "\n\n".join(parts)


def render_stable_prefix(call: AgentCallIR) -> str:
    return render_blocks(call.stable_prefix)


def render_dynamic_suffix(call: AgentCallIR) -> str:
    return render_blocks(call.dynamic_suffix)


def tool_specs_from_call(call: AgentCallIR) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for block in call.stable_prefix:
        if block.kind != "tool_schema":
            continue
        raw = json.loads(block.content)
        if isinstance(raw, dict):
            specs.append(raw)
    return sorted(specs, key=lambda item: str(item.get("name", "")))


def json_schema_object(schema: object) -> dict[str, Any]:
    if isinstance(schema, dict):
        return schema
    return {"type": "object", "properties": {}}
