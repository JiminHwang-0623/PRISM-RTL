from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel

ProviderName = Literal["openai", "anthropic", "local", "fake"]
ToolFlowName = Literal["fake", "commercial", "open"]
RunMode = Literal["inference", "train"]

PROVIDER_ALIASES: Mapping[str, ProviderName] = {
    "openai": "openai",
    "chatgpt": "openai",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "local": "local",
    "local-llm": "local",
    "local_llm": "local",
    "openai-compatible": "local",
    "openai_compatible": "local",
    "fake": "fake",
}
PROVIDER_INPUT_CHOICES = tuple(PROVIDER_ALIASES)


class RunConfig(PrismBaseModel):
    provider: ProviderName = "fake"
    model: str = "deterministic"
    base_url: str | None = None
    tool_flow: ToolFlowName = "fake"
    run_root: str = "runs"
    dry_run: bool = False
    max_candidates: int = Field(default=2, ge=1)
    max_repairs: int = Field(default=1, ge=0)
    mode: RunMode = "inference"
    memory_db: str | None = None
    memory_version: int | None = Field(default=None, ge=1)
    timeout_seconds: int = Field(default=60, ge=1)
    allow_skip_missing_tools: bool = True
    synthesis_target_library: str | None = None
    synthesis_link_library: str | None = None
    synthesis_clock_period_ns: float | None = Field(default=None, gt=0)

    @classmethod
    def from_env(
        cls,
        *,
        provider: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        tool_flow: ToolFlowName = "fake",
        run_root: str | None = None,
        dry_run: bool = False,
        max_candidates: int = 2,
        max_repairs: int = 1,
        mode: RunMode = "inference",
        memory_db: str | None = None,
        memory_version: int | None = None,
        timeout_seconds: int = 60,
        allow_skip_missing_tools: bool = True,
        synthesis_target_library: str | None = None,
        synthesis_link_library: str | None = None,
        synthesis_clock_period_ns: float | None = None,
    ) -> RunConfig:
        selected_provider = normalize_provider(provider or _env_value("PRISM_DEFAULT_PROVIDER"))
        if dry_run:
            selected_provider = "fake"
        selected_model = model or _default_model(selected_provider)
        selected_run_root = (
            run_root if run_root is not None else _env_value("PRISM_RUN_ROOT") or "runs"
        )
        return cls(
            provider=selected_provider,
            model=selected_model,
            base_url=base_url or _env_value("PRISM_LOCAL_BASE_URL"),
            tool_flow=tool_flow,
            run_root=selected_run_root,
            dry_run=dry_run,
            max_candidates=max_candidates,
            max_repairs=max_repairs,
            mode=mode,
            memory_db=memory_db or _env_value("PRISM_MEMORY_DB"),
            memory_version=memory_version
            if memory_version is not None
            else _memory_version_from_env(),
            timeout_seconds=timeout_seconds,
            allow_skip_missing_tools=allow_skip_missing_tools,
            synthesis_target_library=synthesis_target_library
            or _env_value("PRISM_SYNTH_TARGET_LIBRARY"),
            synthesis_link_library=synthesis_link_library or _env_value("PRISM_SYNTH_LINK_LIBRARY"),
            synthesis_clock_period_ns=synthesis_clock_period_ns
            if synthesis_clock_period_ns is not None
            else _float_from_env("PRISM_SYNTH_CLOCK_PERIOD_NS"),
        )

    @property
    def run_root_path(self) -> Path:
        return Path(self.run_root)

    @property
    def memory_db_path(self) -> Path:
        if self.memory_db is not None:
            return Path(self.memory_db)
        return self.run_root_path / "prism_memory.sqlite"


def _default_model(provider: str) -> str:
    if provider == "openai":
        return _env_value("PRISM_OPENAI_MODEL") or "gpt-5.5"
    if provider == "anthropic":
        return _env_value("PRISM_ANTHROPIC_MODEL") or "claude-opus-4-6"
    if provider == "local":
        return _env_value("PRISM_LOCAL_MODEL") or "local-model"
    return "deterministic"


def normalize_provider(provider: str | None) -> ProviderName:
    if provider is None or provider.strip() == "":
        return "fake"
    key = provider.strip().lower()
    if key not in PROVIDER_ALIASES:
        allowed = ", ".join(PROVIDER_INPUT_CHOICES)
        raise ValueError(f"unknown provider {provider!r}; expected one of: {allowed}")
    return PROVIDER_ALIASES[key]


def _memory_version_from_env() -> int | None:
    raw = _env_value("PRISM_MEMORY_VERSION")
    if not raw:
        return None
    return int(raw)


def _float_from_env(name: str) -> float | None:
    raw = _env_value(name)
    if not raw:
        return None
    return float(raw)


def _env_value(name: str) -> str | None:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return None
    return value
