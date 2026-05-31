from __future__ import annotations

from typing import Literal

from pydantic import Field

from prism_rtl.ir.agent_call import AgentCallIR
from prism_rtl.ir.base import PrismBaseModel

PromptLayoutReadiness = Literal["ready", "warning", "blocked"]


class PromptLayoutAuditIR(PrismBaseModel):
    provider: str
    model: str
    role: str
    readiness: PromptLayoutReadiness
    stable_prefix_blocks: int = Field(ge=0)
    dynamic_suffix_blocks: int = Field(ge=0)
    tool_count: int = Field(ge=0)
    cache_friendly: bool
    provider_native_order: str
    evidence: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)


def audit_agent_call_prompt_layout(call: AgentCallIR) -> PromptLayoutAuditIR:
    warnings: list[str] = []
    blockers: list[str] = []
    evidence: list[str] = []

    _check_stable_prefix(call, evidence=evidence, blockers=blockers)
    _check_dynamic_suffix(call, evidence=evidence, warnings=warnings)
    _check_tool_catalog(call, evidence=evidence, warnings=warnings)
    provider_order = _provider_native_order(call)
    evidence.append(provider_order)

    if call.provider == "openai":
        _check_openai_layout(call, evidence=evidence, blockers=blockers)
    elif call.provider == "anthropic":
        _check_anthropic_layout(call, evidence=evidence, blockers=blockers)
    elif call.provider == "local":
        _check_local_layout(call, evidence=evidence, warnings=warnings)

    readiness: PromptLayoutReadiness
    if blockers:
        readiness = "blocked"
    elif warnings:
        readiness = "warning"
    else:
        readiness = "ready"
    return PromptLayoutAuditIR(
        provider=call.provider,
        model=call.model,
        role=str(call.role),
        readiness=readiness,
        stable_prefix_blocks=len(call.stable_prefix),
        dynamic_suffix_blocks=len(call.dynamic_suffix),
        tool_count=len(call.tool_names),
        cache_friendly=not blockers,
        provider_native_order=provider_order,
        evidence=evidence,
        warnings=warnings,
        blockers=blockers,
    )


def _check_stable_prefix(
    call: AgentCallIR,
    *,
    evidence: list[str],
    blockers: list[str],
) -> None:
    if not call.stable_prefix:
        blockers.append("stable_prefix is empty; provider policy and role contract are missing.")
        return
    unstable = [block.block_id for block in call.stable_prefix if not block.stable]
    uncacheable = [block.block_id for block in call.stable_prefix if not block.cacheable]
    if unstable:
        blockers.append("stable_prefix contains dynamic blocks: " + ", ".join(unstable))
    if uncacheable:
        blockers.append("stable_prefix contains uncacheable blocks: " + ", ".join(uncacheable))
    if not unstable and not uncacheable:
        evidence.append("stable_prefix contains only stable, cacheable blocks.")


def _check_dynamic_suffix(
    call: AgentCallIR,
    *,
    evidence: list[str],
    warnings: list[str],
) -> None:
    stable_dynamic = [block.block_id for block in call.dynamic_suffix if block.stable]
    if stable_dynamic:
        warnings.append(
            "dynamic_suffix contains stable blocks that could move earlier: "
            + ", ".join(stable_dynamic)
        )
    else:
        evidence.append("dynamic_suffix is separated from the stable prefix.")


def _check_tool_catalog(
    call: AgentCallIR,
    *,
    evidence: list[str],
    warnings: list[str],
) -> None:
    tool_slice = next(
        (slice_ for slice_ in call.context_slices if slice_.kind == "tool_catalog"), None
    )
    if tool_slice is None:
        warnings.append("tool_catalog context slice is missing.")
        return
    if not tool_slice.stable or not tool_slice.cacheable:
        warnings.append("tool_catalog context slice is not stable and cacheable.")
        return
    evidence.append("tool_catalog context slice is stable and cacheable.")


def _check_openai_layout(
    call: AgentCallIR,
    *,
    evidence: list[str],
    blockers: list[str],
) -> None:
    if call.capabilities.supports_prompt_cache_key and call.prompt_cache_key is None:
        blockers.append("OpenAI profile supports prompt_cache_key but the call has none.")
    else:
        evidence.append("OpenAI prompt_cache_key is present when supported.")
    records_tool_search = (
        "tool_search" in call.profile.tool_schema_strategy
        or "tool search" in call.profile.tool_schema_strategy
    )
    if not records_tool_search and call.capabilities.supports_tool_search:
        blockers.append("OpenAI profile does not record tool_search strategy for large catalogs.")
    if not call.profile.official_doc_refs:
        blockers.append("OpenAI profile has no official documentation provenance.")


def _check_anthropic_layout(
    call: AgentCallIR,
    *,
    evidence: list[str],
    blockers: list[str],
) -> None:
    if call.capabilities.supports_cache_control:
        if call.cache_plan is None or not call.cache_plan.cache_control_slice_ids:
            blockers.append(
                "Anthropic profile supports cache_control but no cache slice is marked."
            )
        else:
            evidence.append("Anthropic cache_control slice is marked for the stable prefix.")
    if "tool ordering" not in call.profile.tool_schema_strategy:
        blockers.append("Anthropic profile does not record cache-aware tool ordering.")
    if not call.profile.official_doc_refs:
        blockers.append("Anthropic profile has no official documentation provenance.")


def _check_local_layout(
    call: AgentCallIR,
    *,
    evidence: list[str],
    warnings: list[str],
) -> None:
    evidence.append(
        "Local profile uses explicit PRISM validation instead of provider cache claims."
    )
    if len(call.tool_names) > 12:
        warnings.append(
            "Local profile has a large visible tool catalog; prefer a smaller role subset."
        )


def _provider_native_order(call: AgentCallIR) -> str:
    if call.provider == "anthropic":
        return "Anthropic native order: tools parameter, stable system blocks, dynamic messages."
    if call.provider == "openai":
        return (
            "OpenAI native order: tools parameter plus stable system input before dynamic "
            "user input."
        )
    if call.provider == "local":
        return "Local native order: compact system message before dynamic user message."
    return "Fake native order: in-process fixture plus recorded prompt metadata."
