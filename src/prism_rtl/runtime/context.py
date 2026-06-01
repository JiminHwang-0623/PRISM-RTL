from __future__ import annotations

from collections.abc import Iterable

from prism_rtl.config import ProviderName
from prism_rtl.ir.agent_call import (
    AgentCallIR,
    ContextSliceIR,
    PromptBlockIR,
    PromptCachePlanIR,
    PromptProfileIR,
    ProviderCapabilityIR,
)
from prism_rtl.ir.base import stable_json_hash
from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.stages import AgentMode, AgentRole
from prism_rtl.ir.tool import ToolSpecIR


class ContextBuilder:
    """Build provider-neutral LLM calls with stable-prefix cache discipline."""

    def build_agent_call(
        self,
        *,
        call_id: str,
        runboard: RunBoardIR,
        role: AgentRole,
        mode: AgentMode,
        provider: ProviderName,
        model: str,
        output_schema: str,
        stable_blocks: list[PromptBlockIR],
        dynamic_blocks: list[PromptBlockIR],
        tools: list[ToolSpecIR],
        previous_response_id: str | None = None,
    ) -> AgentCallIR:
        profile = prompt_profile_for(provider=provider, role=role)
        capabilities = provider_capabilities(provider=provider, model=model)
        sorted_tools = sorted(
            tools,
            key=lambda tool: (tool.prompt_cache_group, tool.name),
        )
        tool_blocks = [
            PromptBlockIR(
                block_id=f"tool:{tool.name}",
                kind="tool_schema",
                content=tool.model_dump_json(exclude_none=True),
                stable=not tool.defer_loading,
                cacheable=not tool.defer_loading,
                provenance="tool",
            )
            for tool in sorted_tools
            if tool.always_load or not tool.defer_loading
        ]
        stable_prefix = [
            PromptBlockIR(
                block_id="profile",
                kind="provider_profile",
                content=profile.model_dump_json(exclude_none=True),
                stable=True,
                provenance="prism",
            ),
            *stable_blocks,
            *tool_blocks,
        ]
        cache_key = stable_json_hash(
            {
                "run_id": runboard.run_id,
                "role": role.value,
                "mode": mode.value,
                "provider": provider,
                "model": model,
                "stable_blocks": [block.model_dump(mode="json") for block in stable_prefix],
            }
        )
        prompt_cache_key = cache_key if capabilities.supports_prompt_cache_key else None
        context_slices = _context_slices(
            runboard=runboard,
            stable_prefix=stable_prefix,
            dynamic_suffix=dynamic_blocks,
            tools=sorted_tools,
        )
        cache_plan = PromptCachePlanIR(
            stable_slice_id=context_slices[0].slice_id,
            dynamic_slice_id=context_slices[1].slice_id,
            prompt_cache_key=prompt_cache_key,
            cache_control_slice_ids=[context_slices[0].slice_id]
            if capabilities.supports_cache_control
            else [],
            cache_strategy=profile.cache_strategy,
        )
        return AgentCallIR(
            call_id=call_id,
            run_id=runboard.run_id,
            role=role,
            mode=mode,
            provider=provider,
            model=model,
            profile=profile,
            capabilities=capabilities,
            stable_prefix=stable_prefix,
            dynamic_suffix=dynamic_blocks,
            context_slices=context_slices,
            cache_plan=cache_plan,
            tool_names=[tool.name for tool in sorted_tools],
            output_schema=output_schema,
            prompt_cache_key=prompt_cache_key,
            previous_response_id=previous_response_id,
        )


def prompt_profile_for(*, provider: ProviderName, role: AgentRole) -> PromptProfileIR:
    if provider == "openai":
        return PromptProfileIR(
            profile_id=f"openai:{role.value}:v2",
            provider=provider,
            model_family="openai",
            rendering_style="stable developer/system prefix plus dynamic input suffix",
            structured_output_strategy="responses-api-structured-output",
            tool_schema_strategy="deterministic function tools and tool search",
            cache_strategy="stable prefix with prompt_cache_key",
            state_strategy=(
                "Use previous_response_id when a stateful Responses loop is available; "
                "otherwise reconstruct from RunBoard context slices."
            ),
            context_layout=[
                "stable profile/role/tool prefix",
                "dynamic RunBoard/work-order/evidence suffix",
            ],
            tool_policy=[
                "Put tool-specific usage, side effects, retry safety, and inputs in ToolSpecIR.",
                "Use tool search or role-scoped tool subsets for large catalogs.",
            ],
            cache_telemetry_fields=["cached_tokens"],
            official_doc_refs=[
                "https://developers.openai.com/api/docs/guides/latest-model#using-reasoning-models",
                "https://developers.openai.com/api/docs/guides/prompt-caching",
                "https://developers.openai.com/api/docs/guides/tools",
                "https://developers.openai.com/api/docs/guides/tools-tool-search",
                "https://developers.openai.com/api/docs/guides/conversation-state",
            ],
            known_failure_modes=["dropped previous_response_id", "schema drift", "cache busting"],
        )
    if provider == "anthropic":
        return PromptProfileIR(
            profile_id=f"anthropic:{role.value}:v2",
            provider=provider,
            model_family="anthropic",
            rendering_style="tools and system blocks before messages",
            structured_output_strategy="runtime schema validation",
            tool_schema_strategy="cache-aware tool ordering",
            cache_strategy="cache_control on stable blocks where supported",
            state_strategy=(
                "Reconstruct Messages turns from RunBoard state and preserve tool_use/tool_result "
                "IDs when a multi-turn loop is wired."
            ),
            context_layout=["tools", "stable system blocks", "dynamic messages"],
            tool_policy=[
                "Client tools execute inside PRISM after schema and permission validation.",
                "Treat tool_result blocks as observations that still require RunBoard commits.",
            ],
            cache_telemetry_fields=["cache_creation_input_tokens", "cache_read_input_tokens"],
            official_doc_refs=[
                "https://platform.claude.com/docs/en/build-with-claude/prompt-caching",
                "https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview",
                "https://platform.claude.com/docs/en/api/messages",
            ],
            known_failure_modes=["cache busting from mutated tool blocks", "tool schema drift"],
        )
    if provider == "local":
        return PromptProfileIR(
            profile_id=f"local:{role.value}:v2",
            provider=provider,
            model_family="openai-compatible",
            rendering_style="compact prompt with strict external validation",
            structured_output_strategy="json repair and retry outside the model",
            tool_schema_strategy="small role-scoped tool sets",
            cache_strategy="best effort endpoint support",
            state_strategy="No provider state; every call is reconstructed from PRISM artifacts.",
            context_layout=["compact role contract", "small tool subset", "RunBoard slice"],
            tool_policy=["Expose fewer tools at once and validate every result outside the model."],
            known_failure_modes=["weak tool reliability", "small context windows"],
        )
    return PromptProfileIR(
        profile_id=f"fake:{role.value}:v2",
        provider="fake",
        model_family="fake",
        rendering_style="deterministic test profile",
        structured_output_strategy="preloaded response objects",
        tool_schema_strategy="in-process fake tools",
        cache_strategy="stable hash only",
        state_strategy="Deterministic tests do not rely on provider state.",
    )


def provider_capabilities(*, provider: ProviderName, model: str) -> ProviderCapabilityIR:
    if provider == "openai":
        return ProviderCapabilityIR(
            provider=provider,
            model=model,
            supports_prompt_cache_key=True,
            supports_previous_response_id=True,
            supports_tool_search=True,
        )
    if provider == "anthropic":
        return ProviderCapabilityIR(
            provider=provider,
            model=model,
            supports_cache_control=True,
            supports_tool_search=True,
        )
    if provider == "local":
        return ProviderCapabilityIR(
            provider=provider,
            model=model,
            supports_structured_outputs=False,
        )
    return ProviderCapabilityIR(provider="fake", model=model)


def _context_slices(
    *,
    runboard: RunBoardIR,
    stable_prefix: list[PromptBlockIR],
    dynamic_suffix: list[PromptBlockIR],
    tools: list[ToolSpecIR],
) -> list[ContextSliceIR]:
    stable_hash = stable_json_hash([block.model_dump(mode="json") for block in stable_prefix])
    dynamic_hash = stable_json_hash([block.model_dump(mode="json") for block in dynamic_suffix])
    tool_hash = stable_json_hash([tool.model_dump(mode="json") for tool in tools])
    runboard_payload = {
        "run_id": runboard.run_id,
        "current_stage": runboard.current_stage,
        "input_hashes": runboard.input_hashes,
        "active_work_orders": runboard.active_work_orders,
        "completed_work_orders": runboard.completed_work_orders,
        "artifact_ids": runboard.artifact_ids,
        "evidence_ids": runboard.evidence_ids,
        "failure_ids": runboard.failure_ids,
        "repair_ids": runboard.repair_ids,
        "work_item_ids": [item.item_id for item in runboard.work_items],
    }
    runboard_hash = stable_json_hash(runboard_payload)
    return [
        ContextSliceIR(
            slice_id=f"ctx-stable-{stable_hash[:12]}",
            kind="stable_prefix",
            block_ids=[block.block_id for block in stable_prefix],
            stable=True,
            cacheable=True,
            content_hash=stable_hash,
            token_estimate=_estimate_tokens(block.content for block in stable_prefix),
        ),
        ContextSliceIR(
            slice_id=f"ctx-dynamic-{dynamic_hash[:12]}",
            kind="dynamic_suffix",
            block_ids=[block.block_id for block in dynamic_suffix],
            stable=False,
            cacheable=False,
            content_hash=dynamic_hash,
            token_estimate=_estimate_tokens(block.content for block in dynamic_suffix),
        ),
        ContextSliceIR(
            slice_id=f"ctx-tools-{tool_hash[:12]}",
            kind="tool_catalog",
            block_ids=[tool.name for tool in tools],
            stable=True,
            cacheable=True,
            content_hash=tool_hash,
            token_estimate=_estimate_tokens(
                tool.model_dump_json(exclude_none=True) for tool in tools
            ),
            metadata={"tool_count": str(len(tools))},
        ),
        ContextSliceIR(
            slice_id=f"ctx-runboard-{runboard_hash[:12]}",
            kind="runboard",
            stable=False,
            cacheable=False,
            content_hash=runboard_hash,
            token_estimate=_estimate_tokens(str(value) for value in runboard_payload.values()),
            metadata={
                "current_stage": str(runboard.current_stage),
                "artifact_count": str(len(runboard.artifact_ids)),
                "evidence_count": str(len(runboard.evidence_ids)),
                "failure_count": str(len(runboard.failure_ids)),
                "work_item_count": str(len(runboard.work_items)),
            },
        ),
    ]


def _estimate_tokens(chunks: Iterable[object]) -> int:
    return sum(max(1, (len(str(chunk)) + 3) // 4) for chunk in chunks)
