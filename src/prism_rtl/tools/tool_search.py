from __future__ import annotations

import json
from typing import Any

from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.tools.registry import ToolRuntimeContext


class ToolSearchTool:
    spec = ToolSpecIR(
        name="tool_search",
        description="Search the available PRISM tool catalog and return cache-friendly summaries.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "max_results": {"type": "integer"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.READ],
        concurrency=ToolConcurrency.PARALLEL_SAFE,
        read_only=True,
        max_result_chars=40_000,
        artifact_policy="inline",
        prompt_cache_group="builtin_discovery",
        always_load=True,
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        query = str(call.arguments["query"])
        max_results = max(1, int(call.arguments.get("max_results", 8)))
        matches = _search_specs(query, list(context.tool_catalog), max_results=max_results)
        payload = {
            "query": query,
            "matches": [_summary(spec) for spec in matches],
        }
        content = json.dumps(payload, indent=2, sort_keys=True)
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Found {len(matches)} tool matches",
            content=content[: self.spec.max_result_chars],
            metrics={"matches": len(matches), "catalog_size": len(context.tool_catalog)},
            metadata={"matched_tools": [spec.name for spec in matches]},
        )


def _search_specs(query: str, specs: list[ToolSpecIR], *, max_results: int) -> list[ToolSpecIR]:
    terms = [term.casefold() for term in query.split() if term.strip()]
    scored: list[tuple[int, str, ToolSpecIR]] = []
    for spec in specs:
        score = _score(spec, terms)
        if score > 0:
            scored.append((score, spec.name, spec))
    return [spec for _, _, spec in sorted(scored, key=lambda item: (-item[0], item[1]))][
        :max_results
    ]


def _score(spec: ToolSpecIR, terms: list[str]) -> int:
    if not terms:
        return 1
    name = spec.name.casefold()
    aliases = [alias.casefold() for alias in spec.aliases]
    hint = (spec.search_hint or "").casefold()
    description = spec.description.casefold()
    side_effects = " ".join(str(effect) for effect in spec.side_effects).casefold()
    score = 0
    for term in terms:
        if term == name:
            score += 120
        if name.startswith(term):
            score += 60
        if term in name:
            score += 35
        if any(term == alias or term in alias for alias in aliases):
            score += 30
        if term in hint:
            score += 20
        if term in description:
            score += 12
        if term in side_effects:
            score += 8
    return score


def _summary(spec: ToolSpecIR) -> dict[str, Any]:
    properties = spec.input_schema.get("properties", {})
    property_names = sorted(properties) if isinstance(properties, dict) else []
    required = spec.input_schema.get("required", [])
    required_names = [str(name) for name in required] if isinstance(required, list) else []
    return {
        "name": spec.name,
        "aliases": spec.aliases,
        "search_hint": spec.search_hint,
        "description": spec.description,
        "side_effects": [str(effect) for effect in spec.side_effects],
        "read_only": spec.read_only,
        "concurrency": str(spec.concurrency),
        "requires_permission": spec.requires_permission,
        "destructive": spec.destructive,
        "open_world": spec.open_world,
        "artifact_policy": spec.artifact_policy,
        "prompt_cache_group": spec.prompt_cache_group,
        "defer_loading": spec.defer_loading,
        "always_load": spec.always_load,
        "required": required_names,
        "properties": property_names,
    }
