from __future__ import annotations

from prism_rtl.llm.prompt_profiles import profile_for


def test_prompt_profiles_keep_provider_differences_isolated() -> None:
    openai = profile_for("openai", "program_analyzer")
    anthropic = profile_for("anthropic", "program_analyzer")
    local = profile_for("local", "program_analyzer")

    assert openai.version.startswith("openai")
    assert "prompt_cache_key" in openai.cache_policy
    assert "previous_response_id" in openai.system
    assert anthropic.response_style.startswith("messages")
    assert "cache_control" in anthropic.cache_policy
    assert "tools, then system, then messages" in anthropic.system
    assert "JSON" in local.system


def test_team_leader_prompt_profile_names_controller_authority() -> None:
    profile = profile_for("openai", "team_leader")

    assert "stage transitions" in profile.system
    assert "dynamic role assignment" in profile.system
    assert "WorkOrderIR" in profile.system
    assert "never bypass typed tools" in profile.system
    assert profile.official_doc_refs
