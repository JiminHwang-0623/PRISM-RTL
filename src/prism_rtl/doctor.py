from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.eda import tool_specs_for_flow
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.llm.provider_doctor import ProviderDoctorReportIR, provider_doctor_report

RepositoryReadiness = Literal["ready", "missing_required_paths", "missing_smoke_dependency"]

REQUIRED_PUBLIC_PATHS = (
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "README.ko.md",
    ".env.example",
    "examples/gcd/task.yaml",
    "examples/fir_16tap/task.yaml",
    "benchmarks/sources.yaml",
    "benchmarks/lock.yaml",
    "benchmarks/manifests/chstone_smoke.yaml",
    "docs/ci/github-actions.yml",
)

NO_SECRET_SMOKE_COMMANDS: tuple[tuple[str, ...], ...] = (
    ("uv", "sync", "--locked", "--dev"),
    ("uv", "run", "prism", "--help"),
    ("uv", "run", "prism", "doctor"),
    ("uv", "run", "prism", "providers", "doctor"),
    ("uv", "run", "prism", "tools", "doctor"),
    ("uv", "run", "prism", "run", "examples/gcd/task.yaml", "--dry-run", "--max-candidates", "1"),
    (
        "uv",
        "run",
        "prism",
        "bench",
        "import",
        "benchmarks/manifests/chstone_smoke.yaml",
        "--run-root",
        "/tmp/prism-runs",
    ),
)


class RepositoryPathCheckIR(PrismBaseModel):
    path: str
    present: bool
    kind: Literal["file", "directory"]


class ToolSmokeReadinessIR(PrismBaseModel):
    tool_flow: Literal["fake"]
    readiness: Literal["ready", "missing_tool"]
    tools: list[dict[str, object]] = Field(default_factory=list)


class RepositoryDoctorReportIR(PrismBaseModel):
    readiness: RepositoryReadiness
    clone_smoke_ready: bool
    required_paths: list[RepositoryPathCheckIR]
    required_path_summary: dict[str, int]
    provider_report: ProviderDoctorReportIR
    tool_smoke: ToolSmokeReadinessIR
    no_secret_smoke_commands: list[list[str]]
    optional_followups: list[str] = Field(default_factory=list)


def repository_doctor_report(root: str | Path = ".") -> RepositoryDoctorReportIR:
    root_path = Path(root)
    required_paths = [
        _path_check(root_path, relative_path) for relative_path in REQUIRED_PUBLIC_PATHS
    ]
    path_counts = Counter("present" if item.present else "missing" for item in required_paths)
    provider_report = provider_doctor_report()
    tool_smoke = _fake_tool_smoke()
    clone_smoke_ready = (
        path_counts["missing"] == 0
        and _provider_ready(provider_report, "fake")
        and tool_smoke.readiness == "ready"
    )
    return RepositoryDoctorReportIR(
        readiness=_repository_readiness(
            missing_required_paths=path_counts["missing"],
            fake_provider_ready=_provider_ready(provider_report, "fake"),
            fake_tool_ready=tool_smoke.readiness == "ready",
        ),
        clone_smoke_ready=clone_smoke_ready,
        required_paths=required_paths,
        required_path_summary={
            "present": path_counts["present"],
            "missing": path_counts["missing"],
        },
        provider_report=provider_report,
        tool_smoke=tool_smoke,
        no_secret_smoke_commands=[list(command) for command in NO_SECRET_SMOKE_COMMANDS],
        optional_followups=_optional_followups(provider_report),
    )


def _path_check(root: Path, relative_path: str) -> RepositoryPathCheckIR:
    path = root / relative_path
    return RepositoryPathCheckIR(
        path=relative_path,
        present=path.exists(),
        kind="directory" if path.is_dir() else "file",
    )


def _repository_readiness(
    *,
    missing_required_paths: int,
    fake_provider_ready: bool,
    fake_tool_ready: bool,
) -> RepositoryReadiness:
    if missing_required_paths:
        return "missing_required_paths"
    if not fake_provider_ready or not fake_tool_ready:
        return "missing_smoke_dependency"
    return "ready"


def _fake_tool_smoke() -> ToolSmokeReadinessIR:
    tools: list[dict[str, object]] = []
    for spec in tool_specs_for_flow("fake"):
        available = spec.tool_name == "prism-fake-tool"
        tools.append(
            {
                "tool": spec.tool_name,
                "tool_flow": spec.tool_flow,
                "gate_level": spec.gate_level,
                "available": available,
                "path": "built-in" if available else None,
                "claim_scope": spec.claim_scope,
                "readiness": "ready" if available else "missing_tool",
            }
        )
    readiness: Literal["ready", "missing_tool"] = (
        "ready" if all(bool(tool["available"]) for tool in tools) else "missing_tool"
    )
    return ToolSmokeReadinessIR(tool_flow="fake", readiness=readiness, tools=tools)


def _provider_ready(report: ProviderDoctorReportIR, provider: str) -> bool:
    return any(row.provider == provider and row.readiness == "ready" for row in report.providers)


def _optional_followups(report: ProviderDoctorReportIR) -> list[str]:
    followups: list[str] = []
    for row in report.providers:
        if row.provider != "fake" and row.readiness != "ready":
            followups.append(
                f"{row.provider} provider needs {', '.join(row.missing_config)} before live calls"
            )
    followups.append(
        "copy docs/ci/github-actions.yml to .github/workflows/ci.yml when workflow-scope "
        "GitHub credentials are available"
    )
    followups.append(
        "set PRISM_SYNTH_TARGET_LIBRARY before treating commercial DC/Formality/PrimeTime "
        "evidence as paper-claimable"
    )
    return followups
