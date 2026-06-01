from __future__ import annotations

import os
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel

ProviderName = Literal["openai", "anthropic", "local", "fake"]
ToolFlowName = Literal["fake", "commercial", "open"]
RunMode = Literal["inference", "train"]
GenericAgentBaselineName = Literal["codex", "claude-code"]
PrismAblationName = Literal["prism-without-plan", "prism-without-repair"]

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
GENERIC_AGENT_BASELINE_ALIASES: Mapping[str, GenericAgentBaselineName] = {
    "codex": "codex",
    "claude": "claude-code",
    "claude-code": "claude-code",
    "claude_code": "claude-code",
}
GENERIC_AGENT_BASELINE_INPUT_CHOICES = tuple(GENERIC_AGENT_BASELINE_ALIASES)
PRISM_ABLATION_ALIASES: Mapping[str, PrismAblationName] = {
    "prism-without-plan": "prism-without-plan",
    "prism_without_plan": "prism-without-plan",
    "without-plan": "prism-without-plan",
    "no-plan": "prism-without-plan",
    "prism-without-repair": "prism-without-repair",
    "prism_without_repair": "prism-without-repair",
    "without-repair": "prism-without-repair",
    "no-repair": "prism-without-repair",
}
PRISM_ABLATION_INPUT_CHOICES = tuple(PRISM_ABLATION_ALIASES)


class RunConfig(PrismBaseModel):
    provider: ProviderName = "fake"
    model: str = "deterministic"
    base_url: str | None = None
    role_provider_overrides: dict[str, ProviderName] = Field(default_factory=dict)
    role_model_overrides: dict[str, str] = Field(default_factory=dict)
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
    memory_compiler_command: str | None = None
    price_table_path: str | None = None
    generic_agent_baselines: list[GenericAgentBaselineName] = Field(
        default_factory=lambda: _default_generic_agent_baselines()
    )
    codex_baseline_command: str | None = None
    claude_code_baseline_command: str | None = None
    prism_ablations: list[PrismAblationName] = Field(
        default_factory=lambda: _default_prism_ablations()
    )

    @classmethod
    def from_env(
        cls,
        *,
        provider: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        role_provider_overrides: Mapping[str, str] | None = None,
        role_model_overrides: Mapping[str, str] | None = None,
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
        memory_compiler_command: str | None = None,
        price_table_path: str | None = None,
        generic_agent_baselines: list[str] | None = None,
        codex_baseline_command: str | None = None,
        claude_code_baseline_command: str | None = None,
        prism_ablations: list[str] | None = None,
    ) -> RunConfig:
        selected_provider = normalize_provider(provider or _env_value("PRISM_DEFAULT_PROVIDER"))
        if dry_run:
            selected_provider = "fake"
        selected_model = model or _default_model(selected_provider)
        selected_run_root = (
            run_root if run_root is not None else _env_value("PRISM_RUN_ROOT") or "runs"
        )
        selected_role_providers = _role_provider_overrides(role_provider_overrides)
        selected_role_models = _role_model_overrides(role_model_overrides)
        return cls(
            provider=selected_provider,
            model=selected_model,
            base_url=base_url or _env_value("PRISM_LOCAL_BASE_URL"),
            role_provider_overrides=selected_role_providers,
            role_model_overrides=selected_role_models,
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
            memory_compiler_command=memory_compiler_command
            or _env_value("PRISM_MEMORY_COMPILER_COMMAND"),
            price_table_path=price_table_path or _env_value("PRISM_PRICE_TABLE"),
            generic_agent_baselines=_generic_agent_baselines(generic_agent_baselines),
            codex_baseline_command=codex_baseline_command
            or _env_value("PRISM_CODEX_BASELINE_COMMAND"),
            claude_code_baseline_command=claude_code_baseline_command
            or _env_value("PRISM_CLAUDE_CODE_BASELINE_COMMAND"),
            prism_ablations=_prism_ablations(prism_ablations),
        )

    @property
    def run_root_path(self) -> Path:
        return Path(self.run_root)

    @property
    def memory_db_path(self) -> Path:
        if self.memory_db is not None:
            return Path(self.memory_db)
        return self.run_root_path / "prism_memory.sqlite"

    def provider_for_role(self, role: str) -> ProviderName:
        if self.dry_run:
            return "fake"
        return self.role_provider_overrides.get(role, self.provider)

    def model_for_role(self, role: str) -> str:
        if role in self.role_model_overrides:
            return self.role_model_overrides[role]
        provider = self.provider_for_role(role)
        if provider == self.provider:
            return self.model
        return _default_model(provider)

    def selection_for_role(self, role: str) -> ProviderSelectionIR:
        provider = self.provider_for_role(role)
        return ProviderSelectionIR(
            role=role,
            provider=provider,
            model=self.model_for_role(role),
            base_url=self.base_url if provider == "local" else None,
        )

    def command_for_generic_agent_baseline(self, baseline: GenericAgentBaselineName) -> str | None:
        if baseline == "codex":
            return self.codex_baseline_command
        if baseline == "claude-code":
            return self.claude_code_baseline_command
        return None


class ProviderSelectionIR(PrismBaseModel):
    role: str
    provider: ProviderName
    model: str
    base_url: str | None = None


def load_price_table(path: str | None) -> dict[str, dict[str, Decimal]] | None:
    if path is None:
        return None
    import json

    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError("price table must be a JSON object")
    table: dict[str, dict[str, Decimal]] = {}
    for model_key, raw_rates in payload.items():
        if not isinstance(model_key, str) or not isinstance(raw_rates, Mapping):
            raise ValueError("price table entries must map model strings to rate objects")
        rates: dict[str, Decimal] = {}
        for rate_key, raw_rate in raw_rates.items():
            if not isinstance(rate_key, str):
                raise ValueError("price table rate names must be strings")
            rates[rate_key] = Decimal(str(raw_rate))
        table[model_key] = rates
    return table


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


def normalize_generic_agent_baseline(value: str) -> GenericAgentBaselineName:
    key = value.strip().lower()
    if key not in GENERIC_AGENT_BASELINE_ALIASES:
        allowed = ", ".join(GENERIC_AGENT_BASELINE_INPUT_CHOICES)
        raise ValueError(f"unknown generic agent baseline {value!r}; expected one of: {allowed}")
    return GENERIC_AGENT_BASELINE_ALIASES[key]


def normalize_prism_ablation(value: str) -> PrismAblationName:
    key = value.strip().lower()
    if key not in PRISM_ABLATION_ALIASES:
        allowed = ", ".join(PRISM_ABLATION_INPUT_CHOICES)
        raise ValueError(f"unknown PRISM ablation {value!r}; expected one of: {allowed}")
    return PRISM_ABLATION_ALIASES[key]


def _role_provider_overrides(explicit: Mapping[str, str] | None) -> dict[str, ProviderName]:
    merged = _key_value_map_from_env("PRISM_ROLE_PROVIDERS")
    if explicit is not None:
        merged.update(_clean_key_value_map(explicit, source="role_provider_overrides"))
    return {role: normalize_provider(provider) for role, provider in merged.items()}


def _role_model_overrides(explicit: Mapping[str, str] | None) -> dict[str, str]:
    merged = _key_value_map_from_env("PRISM_ROLE_MODELS")
    if explicit is not None:
        merged.update(_clean_key_value_map(explicit, source="role_model_overrides"))
    return merged


def _generic_agent_baselines(
    explicit: list[str] | None,
) -> list[GenericAgentBaselineName]:
    raw_values = explicit
    if raw_values is None:
        raw = _env_value("PRISM_GENERIC_AGENT_BASELINES")
        raw_values = [item.strip() for item in raw.split(",")] if raw is not None else None
    if raw_values is None:
        return ["codex", "claude-code"]
    normalized: list[GenericAgentBaselineName] = []
    for raw_value in raw_values:
        if raw_value.strip().lower() == "none":
            continue
        baseline = normalize_generic_agent_baseline(raw_value)
        if baseline not in normalized:
            normalized.append(baseline)
    return normalized


def _default_generic_agent_baselines() -> list[GenericAgentBaselineName]:
    return ["codex", "claude-code"]


def _prism_ablations(
    explicit: list[str] | None,
) -> list[PrismAblationName]:
    raw_values = explicit
    if raw_values is None:
        raw = _env_value("PRISM_ABLATIONS")
        raw_values = [item.strip() for item in raw.split(",")] if raw is not None else None
    if raw_values is None:
        return _default_prism_ablations()
    normalized: list[PrismAblationName] = []
    for raw_value in raw_values:
        if raw_value.strip().lower() == "none":
            continue
        ablation = normalize_prism_ablation(raw_value)
        if ablation not in normalized:
            normalized.append(ablation)
    return normalized


def _default_prism_ablations() -> list[PrismAblationName]:
    return ["prism-without-plan", "prism-without-repair"]


def _key_value_map_from_env(name: str) -> dict[str, str]:
    raw = _env_value(name)
    if raw is None:
        return {}
    entries: dict[str, str] = {}
    for item in raw.replace("\n", ",").split(","):
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            raise ValueError(f"{name} entries must use role=value syntax: {item!r}")
        key, value = item.split("=", 1)
        entries.update(_clean_key_value_map({key: value}, source=name))
    return entries


def _clean_key_value_map(values: Mapping[str, str], *, source: str) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for key, value in values.items():
        clean_key = key.strip()
        clean_value = value.strip()
        if not clean_key or not clean_value:
            raise ValueError(f"{source} entries must include non-empty role and value")
        cleaned[clean_key] = clean_value
    return cleaned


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
