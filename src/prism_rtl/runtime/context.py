from __future__ import annotations

from prism_rtl.config import ProviderName
from prism_rtl.ir.agent_call import (
    AgentCallIR,
    PromptBlockIR,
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
            tool_names=[tool.name for tool in sorted_tools],
            output_schema=output_schema,
            prompt_cache_key=cache_key if capabilities.supports_prompt_cache_key else None,
            previous_response_id=previous_response_id,
        )


def prompt_profile_for(*, provider: ProviderName, role: AgentRole) -> PromptProfileIR:
    if provider == "openai":
        return PromptProfileIR(
            profile_id=f"openai:{role.value}:v1",
            provider=provider,
            model_family="openai",
            rendering_style="stable developer/system prefix plus dynamic input suffix",
            structured_output_strategy="responses-api-structured-output",
            tool_schema_strategy="deterministic function tools and tool search",
            cache_strategy="stable prefix with prompt_cache_key",
            known_failure_modes=["dropped previous_response_id", "schema drift"],
        )
    if provider == "anthropic":
        return PromptProfileIR(
            profile_id=f"anthropic:{role.value}:v1",
            provider=provider,
            model_family="anthropic",
            rendering_style="tools and system blocks before messages",
            structured_output_strategy="runtime schema validation",
            tool_schema_strategy="cache-aware tool ordering",
            cache_strategy="cache_control on stable blocks where supported",
            known_failure_modes=["cache busting from mutated tool blocks"],
        )
    if provider == "local":
        return PromptProfileIR(
            profile_id=f"local:{role.value}:v1",
            provider=provider,
            model_family="openai-compatible",
            rendering_style="compact prompt with strict external validation",
            structured_output_strategy="json repair and retry outside the model",
            tool_schema_strategy="small role-scoped tool sets",
            cache_strategy="best effort endpoint support",
            known_failure_modes=["weak tool reliability", "small context windows"],
        )
    return PromptProfileIR(
        profile_id=f"fake:{role.value}:v1",
        provider="fake",
        model_family="fake",
        rendering_style="deterministic test profile",
        structured_output_strategy="preloaded response objects",
        tool_schema_strategy="in-process fake tools",
        cache_strategy="stable hash only",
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
