from __future__ import annotations

import json
from typing import TypeVar

from prism_rtl.config import ProviderSelectionIR, RunConfig
from prism_rtl.ir.agent_call import AgentCallIR
from prism_rtl.ir.base import PrismBaseModel, stable_json_hash
from prism_rtl.ir.routing import RoleRoutingDecisionIR
from prism_rtl.llm.anthropic_provider import AnthropicProvider
from prism_rtl.llm.openai_compatible_provider import OpenAICompatibleProvider
from prism_rtl.llm.openai_provider import OpenAIProvider
from prism_rtl.llm.prompt_profiles import profile_for
from prism_rtl.llm.types import ModelCallResultIR, StructuredPromptIR, TokenUsageIR
from prism_rtl.providers.rendering import render_dynamic_suffix, render_stable_prefix

T = TypeVar("T", bound=PrismBaseModel)


class FakeStructuredProvider:
    provider = "fake"

    def __init__(self, model: str = "deterministic") -> None:
        self.model = model

    def call_structured(self, prompt: StructuredPromptIR, schema: type[T]) -> ModelCallResultIR[T]:
        parsed = schema.model_validate_json(prompt.metadata["fake_json"])
        return ModelCallResultIR[T](
            provider=self.provider,
            model=self.model,
            prompt_profile_version=prompt.prompt_profile_version,
            schema_name=prompt.schema_name,
            latency_ms=0,
            prompt_cache_key=prompt.prompt_cache_key,
            cache_control=prompt.cache_control,
            prompt_metadata=prompt.metadata,
            usage=TokenUsageIR(input_tokens=0, output_tokens=0, total_tokens=0),
            parsed=parsed,
            raw_summary="fake structured provider",
        )


ProviderClient = (
    FakeStructuredProvider | OpenAIProvider | AnthropicProvider | OpenAICompatibleProvider
)


class ProviderRouter:
    def __init__(self, config: RunConfig) -> None:
        self.config = config
        self._providers: dict[tuple[str, str, str | None], ProviderClient] = {}
        self.provider = self._provider_for(config.selection_for_role(""))

    def selection_for_role(
        self, role: str, decision: RoleRoutingDecisionIR | None = None
    ) -> ProviderSelectionIR:
        if decision is None:
            return self.config.selection_for_role(role)
        return ProviderSelectionIR(
            role=role,
            provider=decision.provider,
            model=decision.model,
            base_url=self.config.base_url if decision.provider == "local" else None,
        )

    def call_structured(
        self,
        *,
        role: str,
        user_payload: dict[str, object],
        schema: type[T],
        fake_value: T | None = None,
        routing_decision: RoleRoutingDecisionIR | None = None,
        agent_call: AgentCallIR | None = None,
    ) -> ModelCallResultIR[T]:
        selection, prompt = self.build_structured_prompt(
            role=role,
            user_payload=user_payload,
            schema=schema,
            fake_value=fake_value,
            routing_decision=routing_decision,
            agent_call=agent_call,
        )
        return self._provider_for(selection).call_structured(prompt, schema)

    def build_structured_prompt(
        self,
        *,
        role: str,
        user_payload: dict[str, object],
        schema: type[T],
        fake_value: T | None = None,
        routing_decision: RoleRoutingDecisionIR | None = None,
        agent_call: AgentCallIR | None = None,
    ) -> tuple[ProviderSelectionIR, StructuredPromptIR]:
        selection = self.selection_for_role(role, routing_decision)
        profile = profile_for(selection.provider, role)
        fake_json = fake_value.model_dump_json() if fake_value is not None else "{}"
        system, user = _render_structured_prompt_content(
            profile_system=profile.system,
            user_payload=user_payload,
            agent_call=agent_call,
        )
        prompt_cache_key = _prompt_cache_key(
            provider=selection.provider,
            model=selection.model,
            profile_version=profile.version,
            role=role,
            system=system,
        )
        cache_control = {"type": "ephemeral"} if selection.provider == "anthropic" else None
        metadata: dict[str, object] = {
            "fake_json": fake_json,
            "provider": selection.provider,
            "model": selection.model,
            "profile": profile.metadata(),
            "prompt_cache_key": prompt_cache_key,
            "cache_control": cache_control,
            "routing_decision_id": (
                routing_decision.decision_id if routing_decision is not None else None
            ),
        }
        if agent_call is not None:
            metadata.update(_agent_call_prompt_metadata(agent_call))
        prompt = StructuredPromptIR(
            role=role,
            system=system,
            user=user,
            schema_name=schema.__name__,
            prompt_profile_version=profile.version,
            prompt_cache_key=prompt_cache_key if selection.provider == "openai" else None,
            cache_control=cache_control,
            metadata=metadata,
        )
        return selection, prompt

    def _provider_for(self, selection: ProviderSelectionIR) -> ProviderClient:
        key = (selection.provider, selection.model, selection.base_url)
        if key not in self._providers:
            self._providers[key] = self._make_provider(selection)
        return self._providers[key]

    def _make_provider(self, selection: ProviderSelectionIR) -> ProviderClient:
        if selection.provider == "openai":
            return OpenAIProvider(selection.model)
        if selection.provider == "anthropic":
            return AnthropicProvider(selection.model)
        if selection.provider == "local":
            if selection.base_url is None:
                raise ValueError("local provider requires --base-url or PRISM_LOCAL_BASE_URL")
            return OpenAICompatibleProvider(selection.model, selection.base_url)
        return FakeStructuredProvider(selection.model)


def _prompt_cache_key(
    *,
    provider: str,
    model: str,
    profile_version: str,
    role: str,
    system: str,
) -> str:
    return stable_json_hash(
        {
            "provider": provider,
            "model": model,
            "profile_version": profile_version,
            "role": role,
            "system": system,
        }
    )[:64]


def _render_structured_prompt_content(
    *,
    profile_system: str,
    user_payload: dict[str, object],
    agent_call: AgentCallIR | None,
) -> tuple[str, str]:
    if agent_call is None:
        return profile_system, json.dumps(user_payload, indent=2, sort_keys=True)
    system = "\n\n".join(
        [
            profile_system,
            "<agent_call_stable_prefix>",
            render_stable_prefix(agent_call),
            "</agent_call_stable_prefix>",
        ]
    )
    user = json.dumps(
        {
            "agent_call_dynamic_suffix": render_dynamic_suffix(agent_call),
            "context_slice_ids": agent_call.context_slice_ids,
            "requested_output_schema": agent_call.output_schema,
            "user_payload": user_payload,
        },
        indent=2,
        sort_keys=True,
    )
    return system, user


def _agent_call_prompt_metadata(agent_call: AgentCallIR) -> dict[str, object]:
    return {
        "agent_call_id": agent_call.call_id,
        "agent_call_profile_id": agent_call.profile.profile_id,
        "agent_call_provider": agent_call.provider,
        "agent_call_model": agent_call.model,
        "agent_call_role": str(agent_call.role),
        "agent_call_mode": str(agent_call.mode),
        "work_order_id": agent_call.metadata.get("work_order_id"),
        "context_slice_ids": agent_call.context_slice_ids,
        "stable_prefix_hash": agent_call.stable_prefix_hash,
        "dynamic_suffix_hash": agent_call.dynamic_suffix_hash,
        "tool_names": agent_call.tool_names,
    }
