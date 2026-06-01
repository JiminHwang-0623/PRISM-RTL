from __future__ import annotations

from pathlib import Path

import pytest

from prism_rtl.config import RunConfig, load_price_table


def test_run_config_ignores_blank_environment_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "PRISM_DEFAULT_PROVIDER",
        "PRISM_LOCAL_BASE_URL",
        "PRISM_MEMORY_DB",
        "PRISM_MEMORY_VERSION",
        "PRISM_OPENAI_MODEL",
        "PRISM_SYNTH_TARGET_LIBRARY",
        "PRISM_SYNTH_LINK_LIBRARY",
        "PRISM_SYNTH_CLOCK_PERIOD_NS",
        "PRISM_MEMORY_COMPILER_COMMAND",
        "PRISM_PRICE_TABLE",
        "PRISM_GENERIC_AGENT_BASELINES",
        "PRISM_ABLATIONS",
        "PRISM_CODEX_BASELINE_COMMAND",
        "PRISM_CLAUDE_CODE_BASELINE_COMMAND",
    ):
        monkeypatch.setenv(name, "")

    config = RunConfig.from_env()
    openai_config = RunConfig.from_env(provider="openai")

    assert config.provider == "fake"
    assert config.base_url is None
    assert config.memory_db is None
    assert config.memory_version is None
    assert config.memory_db_path == Path("runs/prism_memory.sqlite")
    assert config.synthesis_target_library is None
    assert config.synthesis_link_library is None
    assert config.synthesis_clock_period_ns is None
    assert config.memory_compiler_command is None
    assert config.price_table_path is None
    assert config.generic_agent_baselines == ["codex", "claude-code"]
    assert config.prism_ablations == ["prism-without-plan", "prism-without-repair"]
    assert config.codex_baseline_command is None
    assert config.claude_code_baseline_command is None
    assert openai_config.model == "gpt-5.5"


def test_run_config_reads_memory_settings_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRISM_MEMORY_DB", "/tmp/prism-memory.sqlite")
    monkeypatch.setenv("PRISM_MEMORY_VERSION", "3")

    config = RunConfig.from_env()

    assert config.memory_db == "/tmp/prism-memory.sqlite"
    assert config.memory_version == 3
    assert config.memory_db_path == Path("/tmp/prism-memory.sqlite")


def test_run_config_normalizes_provider_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRISM_DEFAULT_PROVIDER", "chatgpt")
    monkeypatch.setenv("PRISM_OPENAI_MODEL", "gpt-alias-test")
    monkeypatch.setenv("PRISM_ANTHROPIC_MODEL", "claude-alias-test")
    monkeypatch.setenv("PRISM_LOCAL_MODEL", "local-alias-test")

    env_config = RunConfig.from_env()
    claude_config = RunConfig.from_env(provider="claude")
    local_config = RunConfig.from_env(provider="local-llm")

    assert env_config.provider == "openai"
    assert env_config.model == "gpt-alias-test"
    assert claude_config.provider == "anthropic"
    assert claude_config.model == "claude-alias-test"
    assert local_config.provider == "local"
    assert local_config.model == "local-alias-test"


def test_run_config_selects_role_specific_provider_and_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRISM_ROLE_PROVIDERS", "program_analyzer=claude")
    monkeypatch.setenv("PRISM_ROLE_MODELS", "program_analyzer=claude-role-model")
    monkeypatch.setenv("PRISM_OPENAI_MODEL", "gpt-default")

    config = RunConfig.from_env(
        provider="chatgpt",
        role_provider_overrides={"rtl_generator": "local-llm"},
        role_model_overrides={"rtl_generator": "local-role-model"},
        base_url="http://127.0.0.1:8000/v1",
    )

    analysis = config.selection_for_role("program_analyzer")
    rtl = config.selection_for_role("rtl_generator")
    verifier = config.selection_for_role("verification_planner")

    assert analysis.provider == "anthropic"
    assert analysis.model == "claude-role-model"
    assert rtl.provider == "local"
    assert rtl.model == "local-role-model"
    assert rtl.base_url == "http://127.0.0.1:8000/v1"
    assert verifier.provider == "openai"
    assert verifier.model == "gpt-default"


def test_run_config_reads_synthesis_settings_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRISM_SYNTH_TARGET_LIBRARY", "/pdk/slow.db")
    monkeypatch.setenv("PRISM_SYNTH_LINK_LIBRARY", "/pdk/slow.db /pdk/io.db")
    monkeypatch.setenv("PRISM_SYNTH_CLOCK_PERIOD_NS", "2.5")
    monkeypatch.setenv("PRISM_MEMORY_COMPILER_COMMAND", "sramgen --family test")

    config = RunConfig.from_env(tool_flow="commercial")

    assert config.synthesis_target_library == "/pdk/slow.db"
    assert config.synthesis_link_library == "/pdk/slow.db /pdk/io.db"
    assert config.synthesis_clock_period_ns == 2.5
    assert config.memory_compiler_command == "sramgen --family test"


def test_run_config_cli_synthesis_settings_override_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRISM_SYNTH_TARGET_LIBRARY", "/pdk/env.db")
    monkeypatch.setenv("PRISM_SYNTH_CLOCK_PERIOD_NS", "10.0")

    config = RunConfig.from_env(
        tool_flow="commercial",
        synthesis_target_library="/pdk/cli.db",
        synthesis_clock_period_ns=1.25,
        memory_compiler_command="sramgen --family cli",
    )

    assert config.synthesis_target_library == "/pdk/cli.db"
    assert config.synthesis_clock_period_ns == 1.25
    assert config.memory_compiler_command == "sramgen --family cli"


def test_run_config_reads_price_table_path_and_loads_decimal_rates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    price_table = tmp_path / "prices.json"
    price_table.write_text(
        '{"openai/gpt-test": {"input_per_mtok": "2.5", "output_per_mtok": 10}}',
        encoding="utf-8",
    )
    monkeypatch.setenv("PRISM_PRICE_TABLE", price_table.as_posix())

    config = RunConfig.from_env()
    loaded = load_price_table(config.price_table_path)

    assert config.price_table_path == price_table.as_posix()
    assert loaded is not None
    assert str(loaded["openai/gpt-test"]["input_per_mtok"]) == "2.5"
    assert str(loaded["openai/gpt-test"]["output_per_mtok"]) == "10"


def test_run_config_reads_generic_agent_baseline_selection_and_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRISM_GENERIC_AGENT_BASELINES", "codex,claude_code,codex")
    monkeypatch.setenv("PRISM_CODEX_BASELINE_COMMAND", "codex exec --input {prompt_path}")
    monkeypatch.setenv("PRISM_CLAUDE_CODE_BASELINE_COMMAND", "claude -p {prompt_path}")

    config = RunConfig.from_env()
    disabled = RunConfig.from_env(generic_agent_baselines=["none"])

    assert config.generic_agent_baselines == ["codex", "claude-code"]
    assert config.command_for_generic_agent_baseline("codex") == "codex exec --input {prompt_path}"
    assert config.command_for_generic_agent_baseline("claude-code") == "claude -p {prompt_path}"
    assert disabled.generic_agent_baselines == []


def test_run_config_reads_prism_ablation_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "PRISM_ABLATIONS",
        "prism_without_plan,no-repair,prism-without-plan",
    )

    config = RunConfig.from_env()
    disabled = RunConfig.from_env(prism_ablations=["none"])

    assert config.prism_ablations == ["prism-without-plan", "prism-without-repair"]
    assert disabled.prism_ablations == []
