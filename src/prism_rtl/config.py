from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, cast

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel

ProviderName = Literal["openai", "anthropic", "local", "fake"]
ToolFlowName = Literal["fake", "commercial", "open"]
RunMode = Literal["inference", "train"]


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
    timeout_seconds: int = Field(default=60, ge=1)
    allow_skip_missing_tools: bool = True

    @classmethod
    def from_env(
        cls,
        *,
        provider: ProviderName | None = None,
        model: str | None = None,
        base_url: str | None = None,
        tool_flow: ToolFlowName = "fake",
        run_root: str | None = None,
        dry_run: bool = False,
        max_candidates: int = 2,
        max_repairs: int = 1,
        mode: RunMode = "inference",
        timeout_seconds: int = 60,
        allow_skip_missing_tools: bool = True,
    ) -> RunConfig:
        selected_provider = cast(
            ProviderName, provider or os.getenv("PRISM_DEFAULT_PROVIDER", "fake")
        )
        if dry_run:
            selected_provider = "fake"
        selected_model = model or _default_model(selected_provider)
        selected_run_root = (
            run_root if run_root is not None else os.getenv("PRISM_RUN_ROOT") or "runs"
        )
        return cls(
            provider=selected_provider,
            model=selected_model,
            base_url=base_url or os.getenv("PRISM_LOCAL_BASE_URL"),
            tool_flow=tool_flow,
            run_root=selected_run_root,
            dry_run=dry_run,
            max_candidates=max_candidates,
            max_repairs=max_repairs,
            mode=mode,
            timeout_seconds=timeout_seconds,
            allow_skip_missing_tools=allow_skip_missing_tools,
        )

    @property
    def run_root_path(self) -> Path:
        return Path(self.run_root)


def _default_model(provider: str) -> str:
    if provider == "openai":
        return os.getenv("PRISM_OPENAI_MODEL", "gpt-5.5")
    if provider == "anthropic":
        return os.getenv("PRISM_ANTHROPIC_MODEL", "claude-opus-4-6")
    if provider == "local":
        return os.getenv("PRISM_LOCAL_MODEL", "local-model")
    return "deterministic"
