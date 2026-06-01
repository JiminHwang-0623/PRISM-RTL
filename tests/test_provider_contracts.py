from __future__ import annotations

from prism_rtl.config import RunConfig
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.program import ProgramAnalysisIR
from prism_rtl.ir.routing import RoleRoutingDecisionIR
from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.stages import AgentMode, AgentRole
from prism_rtl.llm.model_outputs import ProgramAnalysisModelOutputIR
from prism_rtl.llm.router import ProviderRouter
from prism_rtl.runtime.context import ContextBuilder


class HealthIR(PrismBaseModel):
    ok: bool
    message: str


def test_fake_provider_returns_validated_schema() -> None:
    expected = HealthIR(ok=True, message="ready")
    router = ProviderRouter(RunConfig(provider="fake", model="deterministic", dry_run=True))

    result = router.call_structured(
        role="health",
        user_payload={"request": "health"},
        schema=HealthIR,
        fake_value=expected,
    )

    assert result.parsed == expected
    assert result.usage.total_tokens == 0


def test_provider_router_uses_role_specific_provider_without_calling_default() -> None:
    expected = HealthIR(ok=True, message="role-ready")
    router = ProviderRouter(
        RunConfig(
            provider="openai",
            model="gpt-default",
            role_provider_overrides={"health": "fake"},
            role_model_overrides={"health": "deterministic-role"},
        )
    )

    result = router.call_structured(
        role="health",
        user_payload={"request": "health"},
        schema=HealthIR,
        fake_value=expected,
    )

    assert result.provider == "fake"
    assert result.model == "deterministic-role"
    assert result.prompt_profile_version == "fake-deterministic-v2"
    assert result.parsed == expected
    telemetry = result.telemetry_payload()
    prompt_metadata = telemetry["prompt_metadata"]
    assert isinstance(prompt_metadata, dict)
    assert prompt_metadata["prompt_cache_key"]
    assert "fake_json" not in prompt_metadata


def test_provider_router_builds_cache_aware_openai_prompt_without_calling_api() -> None:
    router = ProviderRouter(RunConfig(provider="openai", model="gpt-5.5"))

    selection, prompt = router.build_structured_prompt(
        role="team_leader",
        user_payload={"request": "plan next stage"},
        schema=HealthIR,
    )

    assert selection.provider == "openai"
    assert prompt.prompt_profile_version == "openai-responses-stage-agent-v2"
    assert prompt.prompt_cache_key is not None
    assert prompt.cache_control is None
    assert "prompt_cache_key" in prompt.system
    assert "previous_response_id" in prompt.system
    assert "dynamic role assignment" in prompt.system
    profile = prompt.metadata["profile"]
    assert isinstance(profile, dict)
    assert profile["official_doc_refs"]


def test_provider_router_embeds_agent_call_context_in_structured_prompt() -> None:
    router = ProviderRouter(RunConfig(provider="openai", model="gpt-5.5"))
    agent_call = ContextBuilder().build_agent_call(
        call_id="call-work-order",
        runboard=RunBoardIR(run_id="run-work-order", active_work_orders=["wo-analysis"]),
        role=AgentRole.PROGRAM_ANALYZER,
        mode=AgentMode.RESEARCH,
        provider="openai",
        model="gpt-5.5",
        output_schema="HealthIR",
        stable_blocks=[],
        dynamic_blocks=[],
        tools=[],
    )
    agent_call.metadata["work_order_id"] = "wo-analysis"

    _selection, prompt = router.build_structured_prompt(
        role="program_analyzer",
        user_payload={"request": "analyze source"},
        schema=HealthIR,
        agent_call=agent_call,
    )

    assert "<agent_call_stable_prefix>" in prompt.system
    assert "agent_call_dynamic_suffix" in prompt.user
    assert prompt.metadata["agent_call_id"] == "call-work-order"
    assert prompt.metadata["work_order_id"] == "wo-analysis"
    assert prompt.metadata["context_slice_ids"] == agent_call.context_slice_ids
    assert prompt.metadata["stable_prefix_hash"] == agent_call.stable_prefix_hash
    assert prompt.metadata["dynamic_suffix_hash"] == agent_call.dynamic_suffix_hash


def test_provider_router_builds_cache_control_anthropic_prompt_without_calling_api() -> None:
    router = ProviderRouter(RunConfig(provider="anthropic", model="claude-opus-4.8"))

    selection, prompt = router.build_structured_prompt(
        role="team_leader",
        user_payload={"request": "plan next stage"},
        schema=HealthIR,
    )

    assert selection.provider == "anthropic"
    assert prompt.prompt_profile_version == "anthropic-messages-stage-agent-v2"
    assert prompt.prompt_cache_key is None
    assert prompt.cache_control == {"type": "ephemeral"}
    assert "cache_control" in prompt.system
    assert "tools, then system, then messages" in prompt.system


def test_provider_router_executes_team_leader_routing_decision() -> None:
    expected = HealthIR(ok=True, message="decision-ready")
    router = ProviderRouter(RunConfig(provider="openai", model="gpt-default"))
    decision = RoleRoutingDecisionIR.create(
        run_id="run-router",
        role="health",
        intent="health-check",
        provider="fake",
        model="deterministic-decision",
        base_url_configured=False,
        reason="TeamLeader selected deterministic provider for smoke routing.",
        constraints=["unit_test"],
        state_summary={"failure_count": 0, "dry_run": False},
    )

    result = router.call_structured(
        role="health",
        user_payload={"request": "health"},
        schema=HealthIR,
        fake_value=expected,
        routing_decision=decision,
    )

    assert result.provider == "fake"
    assert result.model == "deterministic-decision"
    assert result.parsed == expected


def test_program_analysis_model_output_round_trips_canonical_source_hashes() -> None:
    canonical = ProgramAnalysisIR(
        task_id="gcd",
        language="python",
        source_hashes={"examples/gcd/gcd.py": "abc123"},
        control_flow=["loop until y is zero"],
    )

    model_output = ProgramAnalysisModelOutputIR.from_program_analysis(canonical)
    round_tripped = model_output.to_program_analysis()

    assert model_output.source_hashes[0].path == "examples/gcd/gcd.py"
    assert model_output.source_hashes[0].sha256 == "abc123"
    assert round_tripped == canonical


def test_program_analysis_model_output_schema_has_no_arbitrary_maps() -> None:
    schema = ProgramAnalysisModelOutputIR.model_json_schema()

    assert _map_like_object_paths(schema) == []


def _map_like_object_paths(node: object, path: str = "$") -> list[str]:
    paths: list[str] = []
    if isinstance(node, dict):
        additional = node.get("additionalProperties")
        is_object = node.get("type") == "object"
        has_declared_properties = bool(node.get("properties"))
        if is_object and additional not in (None, False) and not has_declared_properties:
            paths.append(path)
        for key, value in node.items():
            paths.extend(_map_like_object_paths(value, f"{path}.{key}"))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            paths.extend(_map_like_object_paths(item, f"{path}[{index}]"))
    return paths
