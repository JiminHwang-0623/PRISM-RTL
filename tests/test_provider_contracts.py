from __future__ import annotations

from prism_rtl.config import RunConfig
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.program import ProgramAnalysisIR
from prism_rtl.ir.routing import RoleRoutingDecisionIR
from prism_rtl.llm.model_outputs import ProgramAnalysisModelOutputIR
from prism_rtl.llm.router import ProviderRouter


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
    assert result.prompt_profile_version == "fake-deterministic-v1"
    assert result.parsed == expected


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
