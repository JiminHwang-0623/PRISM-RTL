from __future__ import annotations

import pytest

from prism_rtl.config import RunConfig


def test_run_config_reads_synthesis_settings_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRISM_SYNTH_TARGET_LIBRARY", "/pdk/slow.db")
    monkeypatch.setenv("PRISM_SYNTH_LINK_LIBRARY", "/pdk/slow.db /pdk/io.db")
    monkeypatch.setenv("PRISM_SYNTH_CLOCK_PERIOD_NS", "2.5")

    config = RunConfig.from_env(tool_flow="commercial")

    assert config.synthesis_target_library == "/pdk/slow.db"
    assert config.synthesis_link_library == "/pdk/slow.db /pdk/io.db"
    assert config.synthesis_clock_period_ns == 2.5


def test_run_config_cli_synthesis_settings_override_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRISM_SYNTH_TARGET_LIBRARY", "/pdk/env.db")
    monkeypatch.setenv("PRISM_SYNTH_CLOCK_PERIOD_NS", "10.0")

    config = RunConfig.from_env(
        tool_flow="commercial",
        synthesis_target_library="/pdk/cli.db",
        synthesis_clock_period_ns=1.25,
    )

    assert config.synthesis_target_library == "/pdk/cli.db"
    assert config.synthesis_clock_period_ns == 1.25
