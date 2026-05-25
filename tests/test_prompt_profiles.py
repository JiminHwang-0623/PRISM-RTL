from __future__ import annotations

from prism_rtl.llm.prompt_profiles import profile_for


def test_prompt_profiles_keep_provider_differences_isolated() -> None:
    openai = profile_for("openai", "program_analyzer")
    anthropic = profile_for("anthropic", "program_analyzer")
    local = profile_for("local", "program_analyzer")

    assert openai.version.startswith("openai")
    assert anthropic.response_style.startswith("xml")
    assert "JSON" in local.system
