from __future__ import annotations

import os
from collections import Counter
from typing import Literal

from pydantic import Field

from prism_rtl.config import ProviderName, RunConfig, normalize_provider
from prism_rtl.ir.base import PrismBaseModel

ProviderReadiness = Literal["ready", "missing_config"]


class ProviderReadinessIR(PrismBaseModel):
    provider: ProviderName
    readiness: ProviderReadiness
    model: str
    required_env: list[str] = Field(default_factory=list)
    optional_env: list[str] = Field(default_factory=list)
    configured_env: list[str] = Field(default_factory=list)
    missing_config: list[str] = Field(default_factory=list)
    api_key_env: str | None = None
    api_key_configured: bool | None = None
    base_url_env: str | None = None
    base_url_configured: bool | None = None
    model_env: str | None = None
    model_env_configured: bool | None = None
    notes: list[str] = Field(default_factory=list)


class ProviderDoctorReportIR(PrismBaseModel):
    providers: list[ProviderReadinessIR]
    summary: dict[str, int]


def provider_doctor_report(provider: str | None = None) -> ProviderDoctorReportIR:
    rows = [_provider_readiness(name) for name in _selected_providers(provider)]
    counts = Counter(row.readiness for row in rows)
    return ProviderDoctorReportIR(
        providers=rows,
        summary={
            "ready": counts["ready"],
            "missing_config": counts["missing_config"],
        },
    )


def _selected_providers(provider: str | None) -> tuple[ProviderName, ...]:
    if provider is not None:
        return (normalize_provider(provider),)
    return ("openai", "anthropic", "local", "fake")


def _provider_readiness(provider: ProviderName) -> ProviderReadinessIR:
    config = RunConfig.from_env(provider=provider)
    if provider == "openai":
        return _keyed_provider_readiness(
            provider=provider,
            model=config.model,
            api_key_env="OPENAI_API_KEY",
            model_env="PRISM_OPENAI_MODEL",
        )
    if provider == "anthropic":
        return _keyed_provider_readiness(
            provider=provider,
            model=config.model,
            api_key_env="ANTHROPIC_API_KEY",
            model_env="PRISM_ANTHROPIC_MODEL",
        )
    if provider == "local":
        return _local_provider_readiness(config)
    return ProviderReadinessIR(
        provider="fake",
        readiness="ready",
        model=config.model,
        notes=["deterministic offline provider"],
    )


def _keyed_provider_readiness(
    *,
    provider: ProviderName,
    model: str,
    api_key_env: str,
    model_env: str,
) -> ProviderReadinessIR:
    api_key_configured = _is_configured(api_key_env)
    model_env_configured = _is_configured(model_env)
    missing_config = [] if api_key_configured else [api_key_env]
    notes = [] if model_env_configured else [f"using default model because {model_env} is unset"]
    return ProviderReadinessIR(
        provider=provider,
        readiness="ready" if api_key_configured else "missing_config",
        model=model,
        required_env=[api_key_env],
        optional_env=[model_env],
        configured_env=_configured_env([api_key_env, model_env]),
        missing_config=missing_config,
        api_key_env=api_key_env,
        api_key_configured=api_key_configured,
        model_env=model_env,
        model_env_configured=model_env_configured,
        notes=notes,
    )


def _local_provider_readiness(config: RunConfig) -> ProviderReadinessIR:
    base_url_env = "PRISM_LOCAL_BASE_URL"
    api_key_env = "PRISM_LOCAL_API_KEY"
    model_env = "PRISM_LOCAL_MODEL"
    base_url_configured = bool(config.base_url)
    model_env_configured = _is_configured(model_env)
    missing_config = [] if base_url_configured else [base_url_env]
    notes: list[str] = []
    if not model_env_configured:
        notes.append(f"using default model because {model_env} is unset")
    if not _is_configured(api_key_env):
        notes.append(f"{api_key_env} is optional for many local endpoints")
    return ProviderReadinessIR(
        provider="local",
        readiness="ready" if base_url_configured else "missing_config",
        model=config.model,
        required_env=[base_url_env],
        optional_env=[api_key_env, model_env],
        configured_env=_configured_env([base_url_env, api_key_env, model_env]),
        missing_config=missing_config,
        api_key_env=api_key_env,
        api_key_configured=_is_configured(api_key_env),
        base_url_env=base_url_env,
        base_url_configured=base_url_configured,
        model_env=model_env,
        model_env_configured=model_env_configured,
        notes=notes,
    )


def _configured_env(names: list[str]) -> list[str]:
    return [name for name in names if _is_configured(name)]


def _is_configured(name: str) -> bool:
    value = os.getenv(name)
    return value is not None and value.strip() != ""
