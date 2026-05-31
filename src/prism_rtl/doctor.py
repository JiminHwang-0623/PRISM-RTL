from __future__ import annotations

import platform
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from prism_rtl import __version__
from prism_rtl.audit import audit_run_directory
from prism_rtl.config import RunConfig
from prism_rtl.datasets.fetcher import fetch_benchmark_sources
from prism_rtl.datasets.importer import import_benchmark_manifest
from prism_rtl.eda import tool_specs_for_flow
from prism_rtl.experiments.manifest_runner import run_benchmark_manifest
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.team_leader import TeamLeader
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.llm.provider_doctor import ProviderDoctorReportIR, provider_doctor_report

RepositoryReadiness = Literal[
    "ready", "missing_required_paths", "missing_smoke_dependency", "smoke_failed"
]
SmokeStatus = Literal["pass", "fail"]
GitStatus = Literal["clean", "dirty", "unavailable"]

REQUIRED_PUBLIC_PATHS = (
    "pyproject.toml",
    "uv.lock",
    "LICENSE",
    "README.md",
    "README.ko.md",
    ".env.example",
    "examples/gcd/task.yaml",
    "examples/fir_16tap/task.yaml",
    "examples/matrix_vector_4x4/task.yaml",
    "benchmarks/sources.yaml",
    "benchmarks/lock.yaml",
    "benchmarks/manifests/smoke.yaml",
    "benchmarks/manifests/professor_seed.yaml",
    "benchmarks/manifests/chstone_smoke.yaml",
    "benchmarks/tasks/chstone/sha/task.yaml",
    "benchmarks/tasks/machsuite/aes/aes/task.yaml",
    "docs/ci/github-actions.yml",
)

NO_SECRET_SMOKE_COMMANDS: tuple[tuple[str, ...], ...] = (
    ("uv", "sync", "--locked", "--dev"),
    ("uv", "run", "prism", "--help"),
    ("uv", "run", "prism", "--version"),
    ("uv", "run", "prism", "models"),
    ("uv", "run", "prism", "inspect", "examples/gcd/task.yaml"),
    ("uv", "run", "prism", "dry-call", "--provider", "fake"),
    ("uv", "run", "prism", "providers"),
    ("uv", "run", "prism", "tools"),
    ("uv", "run", "prism", "bench"),
    ("uv", "run", "prism", "memory"),
    ("uv", "run", "prism", "evolve"),
    ("uv", "run", "prism", "audit", "--help"),
    ("uv", "run", "prism", "doctor"),
    ("uv", "run", "prism", "doctor", "--output", "/tmp/prism-doctor.json"),
    (
        "uv",
        "run",
        "prism",
        "doctor",
        "--run-smoke",
        "--run-root",
        "/tmp/prism-doctor-smoke",
    ),
    ("uv", "run", "prism", "providers", "doctor"),
    ("uv", "run", "prism", "tools", "doctor"),
    ("uv", "run", "prism", "tools", "doctor", "--open"),
    ("uv", "run", "prism", "tools", "doctor", "--commercial"),
    ("uv", "run", "prism", "run", "examples/gcd/task.yaml", "--dry-run", "--max-candidates", "1"),
    (
        "uv",
        "run",
        "prism",
        "run",
        "examples/fir_16tap/task.yaml",
        "--tool-flow",
        "fake",
        "--max-candidates",
        "1",
    ),
    (
        "uv",
        "run",
        "prism",
        "bench",
        "fetch",
        "benchmarks/sources.yaml",
        "--dest",
        "/tmp/prism-benchmarks-external",
        "--dry-run",
    ),
    (
        "uv",
        "run",
        "prism",
        "bench",
        "import",
        "benchmarks/manifests/professor_seed.yaml",
        "--run-root",
        "/tmp/prism-runs",
    ),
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

NO_SECRET_QUALITY_COMMANDS: tuple[str, ...] = (
    "uv run ruff format --check .",
    "uv run ruff check .",
    "uv run mypy src tests",
    "uv run pytest tests/test_public_hygiene.py",
    "uv run pytest",
    "uv build",
    "WHEEL=\"$(find dist -name 'prism_rtl-*.whl' | sort | tail -n 1)\"",
    "uv venv /tmp/prism-wheel-smoke",
    'uv pip install --python /tmp/prism-wheel-smoke/bin/python "$WHEEL"',
    "/tmp/prism-wheel-smoke/bin/prism --help",
    "/tmp/prism-wheel-smoke/bin/prism --version",
    "/tmp/prism-wheel-smoke/bin/prism audit --help",
    "/tmp/prism-wheel-smoke/bin/prism models",
    "/tmp/prism-wheel-smoke/bin/prism inspect examples/gcd/task.yaml",
    "/tmp/prism-wheel-smoke/bin/prism dry-call --provider fake",
    "/tmp/prism-wheel-smoke/bin/prism providers",
    "/tmp/prism-wheel-smoke/bin/prism tools",
    "/tmp/prism-wheel-smoke/bin/prism bench",
    "/tmp/prism-wheel-smoke/bin/prism memory",
    "/tmp/prism-wheel-smoke/bin/prism evolve",
    "/tmp/prism-wheel-smoke/bin/prism doctor",
    "/tmp/prism-wheel-smoke/bin/prism doctor --run-smoke "
    "--run-root /tmp/prism-wheel-doctor-smoke "
    "--output /tmp/prism-wheel-doctor.json",
)

RESEARCH_BENCHMARK_PATHS = (
    "benchmarks/sources.yaml",
    "benchmarks/lock.yaml",
    "benchmarks/manifests/professor_seed.yaml",
)

RESEARCH_REQUIRED_EVIDENCE = (
    "non-fake provider readiness for OpenAI, Anthropic, or a local OpenAI-compatible endpoint",
    "professor_seed benchmark run audited with claim_readiness.paper_claimable=true",
    "direct/raw baseline attempted with a non-fake provider for the same benchmark matrix",
    "Codex and Claude Code generic-agent baselines attempted for the same benchmark matrix",
    "commercial backend evidence with PRISM_SYNTH_TARGET_LIBRARY configured at or beyond "
    "the synthesis gate",
    "public CI workflow installed as .github/workflows/ci.yml, or the documented recipe "
    "copied when workflow-scope credentials are available",
)


class RepositoryPathCheckIR(PrismBaseModel):
    path: str
    present: bool
    kind: Literal["file", "directory"]


class ToolSmokeReadinessIR(PrismBaseModel):
    tool_flow: Literal["fake"]
    readiness: Literal["ready", "missing_tool"]
    tools: list[dict[str, object]] = Field(default_factory=list)


class SmokeCheckIR(PrismBaseModel):
    name: str
    command: list[str]
    status: SmokeStatus
    latency_ms: int = Field(ge=0)
    details: dict[str, Any] = Field(default_factory=dict)


class GitSupportContextIR(PrismBaseModel):
    is_worktree: bool
    branch: str | None = None
    commit: str | None = None
    status: GitStatus = "unavailable"


class SupportContextIR(PrismBaseModel):
    prism_version: str
    python_version: str
    platform_system: str
    platform_machine: str
    uv_available: bool
    git_available: bool
    git: GitSupportContextIR


class ResearchClaimReadinessIR(PrismBaseModel):
    paper_claimable: bool
    ready_to_collect_paper_evidence: bool
    real_provider_ready: bool
    benchmark_manifests_ready: bool
    commercial_backend_configured: bool
    workflow_ci_ready: bool
    required_evidence: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)


class RepositoryDoctorReportIR(PrismBaseModel):
    readiness: RepositoryReadiness
    clone_smoke_ready: bool
    support_context: SupportContextIR
    required_paths: list[RepositoryPathCheckIR]
    required_path_summary: dict[str, int]
    provider_report: ProviderDoctorReportIR
    tool_smoke: ToolSmokeReadinessIR
    research_claim_readiness: ResearchClaimReadinessIR
    no_secret_smoke_commands: list[list[str]]
    no_secret_quality_commands: list[str]
    smoke_summary: dict[str, int]
    smoke_checks: list[SmokeCheckIR] = Field(default_factory=list)
    optional_followups: list[str] = Field(default_factory=list)


def repository_doctor_report(
    root: str | Path = ".",
    *,
    run_smoke: bool = False,
    run_root: str | Path = "runs",
) -> RepositoryDoctorReportIR:
    root_path = Path(root)
    required_paths = [
        _path_check(root_path, relative_path) for relative_path in REQUIRED_PUBLIC_PATHS
    ]
    path_counts = Counter("present" if item.present else "missing" for item in required_paths)
    provider_report = provider_doctor_report()
    tool_smoke = _fake_tool_smoke()
    research_claim_readiness = _research_claim_readiness(root_path, provider_report)
    smoke_checks = (
        _run_smoke_checks(root_path=root_path, run_root=Path(run_root)) if run_smoke else []
    )
    smoke_summary = _smoke_summary(smoke_checks)
    clone_smoke_ready = (
        path_counts["missing"] == 0
        and _provider_ready(provider_report, "fake")
        and tool_smoke.readiness == "ready"
        and smoke_summary["fail"] == 0
    )
    return RepositoryDoctorReportIR(
        readiness=_repository_readiness(
            missing_required_paths=path_counts["missing"],
            fake_provider_ready=_provider_ready(provider_report, "fake"),
            fake_tool_ready=tool_smoke.readiness == "ready",
            smoke_failed=smoke_summary["fail"] > 0,
        ),
        clone_smoke_ready=clone_smoke_ready,
        support_context=_support_context(root_path),
        required_paths=required_paths,
        required_path_summary={
            "present": path_counts["present"],
            "missing": path_counts["missing"],
        },
        provider_report=provider_report,
        tool_smoke=tool_smoke,
        research_claim_readiness=research_claim_readiness,
        no_secret_smoke_commands=[list(command) for command in NO_SECRET_SMOKE_COMMANDS],
        no_secret_quality_commands=list(NO_SECRET_QUALITY_COMMANDS),
        smoke_summary=smoke_summary,
        smoke_checks=smoke_checks,
        optional_followups=_optional_followups(provider_report),
    )


def _support_context(root_path: Path) -> SupportContextIR:
    return SupportContextIR(
        prism_version=__version__,
        python_version=".".join(str(part) for part in sys.version_info[:3]),
        platform_system=platform.system() or "unknown",
        platform_machine=platform.machine() or "unknown",
        uv_available=shutil.which("uv") is not None,
        git_available=shutil.which("git") is not None,
        git=_git_support_context(root_path),
    )


def _git_support_context(root_path: Path) -> GitSupportContextIR:
    if shutil.which("git") is None:
        return GitSupportContextIR(is_worktree=False)
    is_worktree = _git_output(root_path, "rev-parse", "--is-inside-work-tree")
    if is_worktree != "true":
        return GitSupportContextIR(is_worktree=False)

    commit = _git_output(root_path, "rev-parse", "HEAD")
    branch = _git_output(root_path, "branch", "--show-current")
    status_output = _git_output(root_path, "status", "--porcelain")
    return GitSupportContextIR(
        is_worktree=True,
        branch=branch or None,
        commit=commit if commit and len(commit) == 40 else None,
        status="dirty" if status_output else "clean",
    )


def _git_output(root_path: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=root_path,
            capture_output=True,
            check=False,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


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
    smoke_failed: bool,
) -> RepositoryReadiness:
    if missing_required_paths:
        return "missing_required_paths"
    if not fake_provider_ready or not fake_tool_ready:
        return "missing_smoke_dependency"
    if smoke_failed:
        return "smoke_failed"
    return "ready"


def _smoke_summary(smoke_checks: list[SmokeCheckIR]) -> dict[str, int]:
    counts = Counter(check.status for check in smoke_checks)
    return {
        "fail": counts["fail"],
        "pass": counts["pass"],
        "total": len(smoke_checks),
    }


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


def _run_smoke_checks(root_path: Path, run_root: Path) -> list[SmokeCheckIR]:
    smoke_root = run_root / "doctor-smoke"
    gcd_smoke = _run_gcd_dry_run_smoke(root_path, smoke_root / "gcd-run")
    fir_smoke = _run_fir_fake_smoke(root_path, smoke_root / "fir-run")
    return [
        gcd_smoke,
        _run_audit_smoke("gcd_run_audit", gcd_smoke),
        fir_smoke,
        _run_audit_smoke("fir_run_audit", fir_smoke),
        _run_smoke_benchmark_audit(root_path, smoke_root / "bench-run"),
        _run_benchmark_fetch_dry_run_smoke(root_path, smoke_root / "bench-fetch-dry-run"),
        _run_benchmark_import_smoke(
            name="professor_seed_import",
            manifest="benchmarks/manifests/professor_seed.yaml",
            run_root=smoke_root / "bench-import-professor",
            root_path=root_path,
            expected_total_cases=8,
            min_ready_cases=3,
            max_pending_cases=5,
        ),
        _run_benchmark_import_smoke(
            name="chstone_import",
            manifest="benchmarks/manifests/chstone_smoke.yaml",
            run_root=smoke_root / "bench-import-chstone",
            root_path=root_path,
            expected_total_cases=1,
            min_ready_cases=0,
            max_pending_cases=1,
        ),
    ]


def _run_gcd_dry_run_smoke(root_path: Path, run_root: Path) -> SmokeCheckIR:
    command = [
        "uv",
        "run",
        "prism",
        "run",
        "examples/gcd/task.yaml",
        "--dry-run",
        "--run-root",
        run_root.as_posix(),
        "--max-candidates",
        "1",
        "--max-repairs",
        "0",
    ]
    started = time.perf_counter()
    try:
        task = load_task(root_path / "examples/gcd/task.yaml")
        result = TeamLeader(
            RunConfig.from_env(
                provider="fake",
                dry_run=True,
                run_root=run_root.as_posix(),
                max_candidates=1,
                max_repairs=0,
            )
        ).run(task)
        status: SmokeStatus = "pass" if result.verdict == "pass" else "fail"
        details: dict[str, Any] = {
            "run_id": result.run_id,
            "run_dir": result.run_dir,
            "report_path": result.report_path,
            "report_html_path": result.report_html_path,
            "verdict": result.verdict,
            "state_hash": result.state_hash,
        }
    except Exception as exc:  # pragma: no cover - defensive external smoke reporting.
        status = "fail"
        details = {"error": f"{type(exc).__name__}: {exc}"}
    return SmokeCheckIR(
        name="gcd_dry_run",
        command=command,
        status=status,
        latency_ms=int((time.perf_counter() - started) * 1000),
        details=details,
    )


def _run_fir_fake_smoke(root_path: Path, run_root: Path) -> SmokeCheckIR:
    command = [
        "uv",
        "run",
        "prism",
        "run",
        "examples/fir_16tap/task.yaml",
        "--tool-flow",
        "fake",
        "--run-root",
        run_root.as_posix(),
        "--max-candidates",
        "1",
        "--max-repairs",
        "0",
    ]
    started = time.perf_counter()
    try:
        task = load_task(root_path / "examples/fir_16tap/task.yaml")
        result = TeamLeader(
            RunConfig.from_env(
                provider="fake",
                tool_flow="fake",
                run_root=run_root.as_posix(),
                max_candidates=1,
                max_repairs=0,
            )
        ).run(task)
        status: SmokeStatus = "pass" if result.verdict == "pass" else "fail"
        details: dict[str, Any] = {
            "run_id": result.run_id,
            "run_dir": result.run_dir,
            "report_path": result.report_path,
            "report_html_path": result.report_html_path,
            "verdict": result.verdict,
            "state_hash": result.state_hash,
        }
    except Exception as exc:  # pragma: no cover - defensive external smoke reporting.
        status = "fail"
        details = {"error": f"{type(exc).__name__}: {exc}"}
    return SmokeCheckIR(
        name="fir_fake_run",
        command=command,
        status=status,
        latency_ms=int((time.perf_counter() - started) * 1000),
        details=details,
    )


def _run_benchmark_fetch_dry_run_smoke(root_path: Path, dest: Path) -> SmokeCheckIR:
    command = [
        "uv",
        "run",
        "prism",
        "bench",
        "fetch",
        "benchmarks/sources.yaml",
        "--dest",
        dest.as_posix(),
        "--dry-run",
    ]
    started = time.perf_counter()
    try:
        result = fetch_benchmark_sources(
            root_path / "benchmarks/sources.yaml",
            dest=dest,
            lock_path=root_path / "benchmarks/lock.yaml",
            dry_run=True,
        )
        status: SmokeStatus = "pass" if result.summary.failed_sources == 0 else "fail"
        details: dict[str, Any] = {
            "fetch_id": result.fetch_id,
            "sources_path": result.sources_path,
            "lock_path": result.lock_path,
            "dest": result.dest,
            "dry_run": result.dry_run,
            "total_sources": result.summary.total_sources,
            "planned_sources": result.summary.planned_sources,
            "failed_sources": result.summary.failed_sources,
            "operations": [
                {
                    "source_name": operation.source_name,
                    "status": operation.status,
                    "locked_revision": operation.locked_revision,
                    "selected_count": len(operation.selected),
                    "command": operation.command,
                }
                for operation in result.operations
            ],
        }
    except Exception as exc:  # pragma: no cover - defensive external smoke reporting.
        status = "fail"
        details = {"error": f"{type(exc).__name__}: {exc}"}
    return SmokeCheckIR(
        name="benchmark_fetch_dry_run",
        command=command,
        status=status,
        latency_ms=int((time.perf_counter() - started) * 1000),
        details=details,
    )


def _run_benchmark_import_smoke(
    *,
    name: str,
    manifest: str,
    run_root: Path,
    root_path: Path,
    expected_total_cases: int,
    min_ready_cases: int,
    max_pending_cases: int,
) -> SmokeCheckIR:
    command = [
        "uv",
        "run",
        "prism",
        "bench",
        "import",
        manifest,
        "--run-root",
        run_root.as_posix(),
    ]
    started = time.perf_counter()
    try:
        result = import_benchmark_manifest(
            root_path / manifest,
            sources_path=root_path / "benchmarks/sources.yaml",
            lock_path=root_path / "benchmarks/lock.yaml",
            run_root=run_root,
        )
        expected_summary: dict[str, int] = {
            "total_cases": expected_total_cases,
            "min_ready_cases": min_ready_cases,
            "max_pending_cases": max_pending_cases,
            "invalid_cases": 0,
        }
        actual_summary = {
            "total_cases": result.summary.total_cases,
            "ready_cases": result.summary.ready_cases,
            "pending_cases": result.summary.pending_cases,
            "invalid_cases": result.summary.invalid_cases,
        }
        status: SmokeStatus = (
            "pass"
            if (
                result.summary.total_cases == expected_total_cases
                and result.summary.ready_cases >= min_ready_cases
                and result.summary.pending_cases <= max_pending_cases
                and result.summary.invalid_cases == 0
            )
            else "fail"
        )
        details: dict[str, Any] = {
            "manifest_id": result.manifest_id,
            "run_dir": result.run_dir,
            "import_manifest_path": result.import_manifest_path,
            "report_path": result.report_path,
            "report_html_path": result.report_html_path,
            "ready_cases": result.summary.ready_cases,
            "pending_cases": result.summary.pending_cases,
            "invalid_cases": result.summary.invalid_cases,
            "total_cases": result.summary.total_cases,
            "actual_summary": actual_summary,
            "expected_summary": expected_summary,
        }
    except Exception as exc:  # pragma: no cover - defensive external smoke reporting.
        status = "fail"
        details = {"error": f"{type(exc).__name__}: {exc}"}
    return SmokeCheckIR(
        name=name,
        command=command,
        status=status,
        latency_ms=int((time.perf_counter() - started) * 1000),
        details=details,
    )


def _run_smoke_benchmark_audit(root_path: Path, run_root: Path) -> SmokeCheckIR:
    command = [
        "uv",
        "run",
        "prism",
        "bench",
        "run",
        "benchmarks/manifests/smoke.yaml",
        "--limit",
        "1",
        "--provider",
        "fake",
        "--tool-flow",
        "fake",
        "--run-root",
        run_root.as_posix(),
        "--max-candidates",
        "1",
        "--max-repairs",
        "0",
    ]
    started = time.perf_counter()
    try:
        result = run_benchmark_manifest(
            root_path / "benchmarks/manifests/smoke.yaml",
            RunConfig.from_env(
                provider="fake",
                tool_flow="fake",
                run_root=run_root.as_posix(),
                max_candidates=1,
                max_repairs=0,
            ),
            limit=1,
        )
        audit = audit_run_directory(result.run_dir)
        status: SmokeStatus = "pass" if audit.ok else "fail"
        details: dict[str, Any] = {
            "benchmark_run_id": result.run_id,
            "benchmark_run_dir": result.run_dir,
            **audit.model_dump(mode="json"),
        }
    except Exception as exc:  # pragma: no cover - defensive external smoke reporting.
        status = "fail"
        details = {"error": f"{type(exc).__name__}: {exc}"}
    return SmokeCheckIR(
        name="smoke_benchmark_audit",
        command=command,
        status=status,
        latency_ms=int((time.perf_counter() - started) * 1000),
        details=details,
    )


def _run_audit_smoke(name: str, producer: SmokeCheckIR) -> SmokeCheckIR:
    run_dir = producer.details.get("run_dir")
    command = ["uv", "run", "prism", "audit", str(run_dir) if run_dir else "<missing-run-dir>"]
    started = time.perf_counter()
    if producer.status != "pass" or not isinstance(run_dir, str):
        return SmokeCheckIR(
            name=name,
            command=command,
            status="fail",
            latency_ms=int((time.perf_counter() - started) * 1000),
            details={
                "error": (
                    "producer smoke did not pass or did not provide a run_dir; "
                    "audit was not attempted"
                )
            },
        )
    try:
        audit = audit_run_directory(run_dir)
        status: SmokeStatus = "pass" if audit.ok else "fail"
        details: dict[str, Any] = audit.model_dump(mode="json")
    except Exception as exc:  # pragma: no cover - defensive external smoke reporting.
        status = "fail"
        details = {"error": f"{type(exc).__name__}: {exc}"}
    return SmokeCheckIR(
        name=name,
        command=command,
        status=status,
        latency_ms=int((time.perf_counter() - started) * 1000),
        details=details,
    )


def _provider_ready(report: ProviderDoctorReportIR, provider: str) -> bool:
    return any(row.provider == provider and row.readiness == "ready" for row in report.providers)


def _research_claim_readiness(
    root_path: Path, provider_report: ProviderDoctorReportIR
) -> ResearchClaimReadinessIR:
    real_provider_ready = any(
        row.provider in {"openai", "anthropic", "local"} and row.readiness == "ready"
        for row in provider_report.providers
    )
    benchmark_manifests_ready = all(
        (root_path / path).exists() for path in RESEARCH_BENCHMARK_PATHS
    )
    commercial_backend_configured = bool(
        RunConfig.from_env(tool_flow="commercial").synthesis_target_library
    )
    workflow_ci_ready = (root_path / ".github/workflows/ci.yml").exists()

    blockers: list[str] = []
    if not real_provider_ready:
        blockers.append(
            "configure OPENAI_API_KEY, ANTHROPIC_API_KEY, or PRISM_LOCAL_BASE_URL before "
            "live model and direct/raw baseline evidence"
        )
    if not benchmark_manifests_ready:
        blockers.append(
            "restore benchmarks/sources.yaml, benchmarks/lock.yaml, and "
            "benchmarks/manifests/professor_seed.yaml before research benchmark runs"
        )
    if not commercial_backend_configured:
        blockers.append(
            "set PRISM_SYNTH_TARGET_LIBRARY before treating commercial "
            "DC/Formality/PrimeTime evidence as paper-claimable"
        )
    if not workflow_ci_ready:
        blockers.append(
            "install docs/ci/github-actions.yml as .github/workflows/ci.yml when "
            "workflow-scope GitHub credentials are available"
        )
    blockers.append(
        "audit a professor_seed benchmark run whose claim_readiness.paper_claimable is "
        "true before making paper claims"
    )

    ready_to_collect_paper_evidence = (
        real_provider_ready
        and benchmark_manifests_ready
        and commercial_backend_configured
        and workflow_ci_ready
    )
    return ResearchClaimReadinessIR(
        paper_claimable=False,
        ready_to_collect_paper_evidence=ready_to_collect_paper_evidence,
        real_provider_ready=real_provider_ready,
        benchmark_manifests_ready=benchmark_manifests_ready,
        commercial_backend_configured=commercial_backend_configured,
        workflow_ci_ready=workflow_ci_ready,
        required_evidence=list(RESEARCH_REQUIRED_EVIDENCE),
        blockers=blockers,
    )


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
