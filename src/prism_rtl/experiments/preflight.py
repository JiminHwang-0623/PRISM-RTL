from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.audit import audit_run_directory
from prism_rtl.benchmarks.input import PreparedProgramInputIR, prepare_program_input
from prism_rtl.config import GenericAgentBaselineName, RunConfig
from prism_rtl.datasets.splits import BenchmarkSplitRunIR, SplitName
from prism_rtl.eda import tool_specs_for_flow
from prism_rtl.experiments.manifest_runner import load_manifest, run_benchmark_manifest
from prism_rtl.harness.task_loader import load_task
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.llm.provider_doctor import ProviderReadinessIR, provider_doctor_report

PreflightStatus = Literal["ready", "missing_config", "blocked", "optional", "skipped"]
ExperimentAxis = Literal["codex", "claude-code", "prism-openai", "prism-anthropic"]
AxisKind = Literal["generic_agent", "prism_provider"]


class PreflightCheckIR(PrismBaseModel):
    check_id: str
    status: PreflightStatus
    summary: str
    required: bool = True
    details: dict[str, str | int | bool | None] = Field(default_factory=dict)


class ExperimentAxisPreflightIR(PrismBaseModel):
    axis: ExperimentAxis
    kind: AxisKind
    ready: bool
    provider: str | None = None
    model: str | None = None
    baseline: str | None = None
    checks: list[PreflightCheckIR] = Field(default_factory=list)


class ExcludedExperimentTrackIR(PrismBaseModel):
    track: str
    reason: str


class BenchmarkPreflightIR(PrismBaseModel):
    manifest_id: str
    manifest_path: str
    split_manifest_path: str | None = None
    selected_split: SplitName | None = None
    case_count: int = 0
    external_case_count: int = 0
    runnable_case_count: int = 0
    machsuite_aes_task_path: str | None = None
    machsuite_aes_input: PreparedProgramInputIR | None = None
    checks: list[PreflightCheckIR] = Field(default_factory=list)


class ToolFlowPreflightIR(PrismBaseModel):
    requested_tool_flow: str
    paper_experiment_flow: str = "commercial"
    checks: list[PreflightCheckIR] = Field(default_factory=list)


class UsageTrackingPreflightIR(PrismBaseModel):
    usage_summary_artifact: str = "usage_summary.json"
    checks: list[PreflightCheckIR] = Field(default_factory=list)


class HarnessRehearsalPreflightIR(PrismBaseModel):
    enabled: bool
    run_root: str | None = None
    run_dir: str | None = None
    benchmark_run_id: str | None = None
    audit_ok: bool | None = None
    nested_runs_checked: int = 0
    candidates: int = 0
    evidence_items: int = 0
    max_gate: str = "none"
    paper_claimable_evidence: int = 0
    work_orders: int = 0
    agent_contexts: int = 0
    prompt_layout_readiness: dict[str, int] = Field(default_factory=dict)
    checks: list[PreflightCheckIR] = Field(default_factory=list)


class FirstExperimentPreflightIR(PrismBaseModel):
    ready: bool
    manifest_id: str
    first_experiment_axes: list[ExperimentAxisPreflightIR]
    excluded_tracks: list[ExcludedExperimentTrackIR]
    benchmark: BenchmarkPreflightIR
    tool_flow: ToolFlowPreflightIR
    usage_tracking: UsageTrackingPreflightIR
    harness_rehearsal: HarnessRehearsalPreflightIR
    blockers: list[str] = Field(default_factory=list)


def first_experiment_preflight(
    manifest_path: str | Path,
    config: RunConfig,
    *,
    split_manifest_path: str | Path | None = None,
    split: SplitName | None = None,
    run_rehearsal: bool = False,
    rehearsal_root: str | Path = "/tmp/prism-first-experiment-preflight",
) -> FirstExperimentPreflightIR:
    benchmark = _benchmark_preflight(
        manifest_path,
        split_manifest_path=split_manifest_path,
        split=split,
    )
    axes = _first_experiment_axes(config)
    tool_flow = _tool_flow_preflight(config)
    usage_tracking = _usage_tracking_preflight(config)
    harness_rehearsal = _harness_rehearsal_preflight(
        enabled=run_rehearsal,
        rehearsal_root=rehearsal_root,
    )
    excluded_tracks = [
        ExcludedExperimentTrackIR(
            track="prism-local",
            reason=(
                "Local OpenAI-compatible models remain supported by the provider layer, "
                "but they are excluded from the first experiment matrix until local serving "
                "is configured."
            ),
        )
    ]
    blockers = _collect_blockers(
        benchmark.checks
        + tool_flow.checks
        + usage_tracking.checks
        + harness_rehearsal.checks
        + [check for axis in axes for check in axis.checks]
    )
    return FirstExperimentPreflightIR(
        ready=not blockers,
        manifest_id=benchmark.manifest_id,
        first_experiment_axes=axes,
        excluded_tracks=excluded_tracks,
        benchmark=benchmark,
        tool_flow=tool_flow,
        usage_tracking=usage_tracking,
        harness_rehearsal=harness_rehearsal,
        blockers=blockers,
    )


def _first_experiment_axes(config: RunConfig) -> list[ExperimentAxisPreflightIR]:
    return [
        _generic_agent_axis("codex", config),
        _generic_agent_axis("claude-code", config),
        _provider_axis("openai"),
        _provider_axis("anthropic"),
    ]


def _generic_agent_axis(
    baseline: GenericAgentBaselineName,
    config: RunConfig,
) -> ExperimentAxisPreflightIR:
    axis: ExperimentAxis = baseline
    command_env = (
        "PRISM_CODEX_BASELINE_COMMAND"
        if baseline == "codex"
        else "PRISM_CLAUDE_CODE_BASELINE_COMMAND"
    )
    enabled = baseline in config.generic_agent_baselines
    command_configured = bool(config.command_for_generic_agent_baseline(baseline))
    checks = [
        PreflightCheckIR(
            check_id=f"{baseline}.enabled",
            status="ready" if enabled else "blocked",
            summary=(
                f"{baseline} generic coding-agent baseline is selected."
                if enabled
                else f"{baseline} generic coding-agent baseline is disabled."
            ),
            details={"selection_env": "PRISM_GENERIC_AGENT_BASELINES", "enabled": enabled},
        ),
        PreflightCheckIR(
            check_id=f"{baseline}.command",
            status="ready" if command_configured else "missing_config",
            summary=(
                f"{baseline} baseline command template is configured."
                if command_configured
                else f"{baseline} baseline needs a command template before real experiments."
            ),
            details={"command_env": command_env, "command_configured": command_configured},
        ),
    ]
    return ExperimentAxisPreflightIR(
        axis=axis,
        kind="generic_agent",
        baseline=baseline,
        ready=_checks_ready(checks),
        checks=checks,
    )


def _provider_axis(provider: Literal["openai", "anthropic"]) -> ExperimentAxisPreflightIR:
    axis: ExperimentAxis = "prism-openai" if provider == "openai" else "prism-anthropic"
    readiness = provider_doctor_report(provider=provider).providers[0]
    checks = [
        _provider_api_key_check(readiness),
        _provider_model_check(readiness),
    ]
    return ExperimentAxisPreflightIR(
        axis=axis,
        kind="prism_provider",
        provider=provider,
        model=readiness.model,
        ready=_checks_ready(checks),
        checks=checks,
    )


def _provider_api_key_check(readiness: ProviderReadinessIR) -> PreflightCheckIR:
    env_name = readiness.api_key_env or ""
    configured = bool(readiness.api_key_configured)
    return PreflightCheckIR(
        check_id=f"prism-{readiness.provider}.api_key",
        status="ready" if configured else "missing_config",
        summary=(
            f"{readiness.provider} API key is configured."
            if configured
            else f"{readiness.provider} API key is required for the first experiment axis."
        ),
        details={"api_key_env": env_name, "api_key_configured": configured},
    )


def _provider_model_check(readiness: ProviderReadinessIR) -> PreflightCheckIR:
    configured = bool(readiness.model_env_configured)
    return PreflightCheckIR(
        check_id=f"prism-{readiness.provider}.model",
        status="ready" if configured else "optional",
        summary=(
            f"{readiness.provider} model is explicitly configured."
            if configured
            else f"{readiness.provider} model will use the framework default."
        ),
        required=False,
        details={
            "model": readiness.model,
            "model_env": readiness.model_env,
            "model_env_configured": configured,
        },
    )


def _benchmark_preflight(
    manifest_path: str | Path,
    *,
    split_manifest_path: str | Path | None,
    split: SplitName | None,
) -> BenchmarkPreflightIR:
    path = Path(manifest_path)
    manifest_id = path.stem
    checks: list[PreflightCheckIR] = []
    manifest: Mapping[str, object] = {}
    if not path.exists():
        checks.append(
            PreflightCheckIR(
                check_id="benchmark.manifest",
                status="blocked",
                summary="Benchmark manifest file is missing.",
                details={"manifest_path": path.as_posix()},
            )
        )
        return BenchmarkPreflightIR(
            manifest_id=manifest_id,
            manifest_path=path.as_posix(),
            split_manifest_path=Path(split_manifest_path).as_posix()
            if split_manifest_path is not None
            else None,
            selected_split=split,
            checks=checks,
        )

    manifest = load_manifest(path)
    manifest_id = str(manifest.get("manifest_id") or path.stem)
    cases = _string_list(manifest.get("cases"))
    external_cases = _string_list(manifest.get("external_cases"))
    external_tasks = _string_mapping(manifest.get("external_tasks"))
    checks.append(
        PreflightCheckIR(
            check_id="benchmark.manifest",
            status="ready",
            summary="Benchmark manifest is readable.",
            details={
                "manifest_path": path.as_posix(),
                "case_count": len(cases),
                "external_case_count": len(external_cases),
            },
        )
    )

    split_checks, split_runnable = _split_checks(
        manifest_id,
        split_manifest_path=split_manifest_path,
        split=split,
    )
    checks.extend(split_checks)
    runnable_case_count = (
        split_runnable if split_manifest_path is not None else _runnable_cases(cases)
    )

    aes_task_path = external_tasks.get("machsuite/aes/aes")
    aes_input: PreparedProgramInputIR | None = None
    if aes_task_path is None:
        checks.append(
            PreflightCheckIR(
                check_id="benchmark.machsuite_aes.declared",
                status="blocked",
                summary="First experiment benchmark track should declare MachSuite AES.",
                details={"external_case": "machsuite/aes/aes"},
            )
        )
    else:
        checks.append(
            PreflightCheckIR(
                check_id="benchmark.machsuite_aes.declared",
                status="ready",
                summary="MachSuite AES is declared as the first external benchmark task.",
                details={"task_path": aes_task_path},
            )
        )
        aes_input = prepare_program_input(
            run_id="preflight",
            case_id="machsuite/aes/aes",
            task_path=aes_task_path,
            benchmark_suite="machsuite",
            external_case="machsuite/aes/aes",
            data_root=_task_reference_parent(aes_task_path),
            data_files=["input.data", "check.data"],
        )
        checks.append(
            PreflightCheckIR(
                check_id="benchmark.machsuite_aes.inputs",
                status="ready" if aes_input.ready else "blocked",
                summary=(
                    "MachSuite AES task inputs are ready."
                    if aes_input.ready
                    else (
                        "MachSuite AES task inputs are not ready; fetch or stage "
                        "the benchmark source."
                    )
                ),
                details={
                    "task_path": aes_task_path,
                    "ready": aes_input.ready,
                    "missing_required_count": sum(
                        file.required and not file.exists for file in aes_input.files
                    ),
                },
            )
        )

    return BenchmarkPreflightIR(
        manifest_id=manifest_id,
        manifest_path=path.as_posix(),
        split_manifest_path=Path(split_manifest_path).as_posix()
        if split_manifest_path is not None
        else None,
        selected_split=split,
        case_count=len(cases),
        external_case_count=len(external_cases),
        runnable_case_count=runnable_case_count,
        machsuite_aes_task_path=aes_task_path,
        machsuite_aes_input=aes_input,
        checks=checks,
    )


def _split_checks(
    manifest_id: str,
    *,
    split_manifest_path: str | Path | None,
    split: SplitName | None,
) -> tuple[list[PreflightCheckIR], int]:
    if split is not None and split_manifest_path is None:
        return [
            PreflightCheckIR(
                check_id="benchmark.split.selection",
                status="blocked",
                summary="A selected split requires --split-manifest.",
                details={"selected_split": split},
            )
        ], 0
    if split_manifest_path is None:
        return [
            PreflightCheckIR(
                check_id="benchmark.split.selection",
                status="optional",
                summary=(
                    "No split manifest was selected; benchmark cases will run in manifest order."
                ),
                required=False,
            )
        ], 0

    path = Path(split_manifest_path)
    if not path.exists():
        return [
            PreflightCheckIR(
                check_id="benchmark.split.manifest",
                status="blocked",
                summary="Split manifest file is missing.",
                details={"split_manifest_path": path.as_posix()},
            )
        ], 0

    split_run = BenchmarkSplitRunIR.model_validate_json(path.read_text(encoding="utf-8"))
    checks: list[PreflightCheckIR] = []
    if split_run.manifest_id != manifest_id:
        checks.append(
            PreflightCheckIR(
                check_id="benchmark.split.manifest_id",
                status="blocked",
                summary="Split manifest does not match the benchmark manifest.",
                details={
                    "manifest_id": manifest_id,
                    "split_manifest_id": split_run.manifest_id,
                },
            )
        )
    else:
        checks.append(
            PreflightCheckIR(
                check_id="benchmark.split.manifest_id",
                status="ready",
                summary="Split manifest matches the benchmark manifest.",
                details={"manifest_id": manifest_id},
            )
        )

    selected_cases = [case for case in split_run.cases if split is None or case.split == split]
    runnable = sum(case.status == "ready" and case.task_path is not None for case in selected_cases)
    checks.append(
        PreflightCheckIR(
            check_id="benchmark.split.runnable_cases",
            status="ready" if runnable else "blocked",
            summary=(
                "Selected split has runnable PRISM task manifests."
                if runnable
                else "Selected split has no runnable PRISM task manifests."
            ),
            details={
                "selected_split": split,
                "selected_case_count": len(selected_cases),
                "runnable_case_count": runnable,
            },
        )
    )
    return checks, runnable


def _runnable_cases(cases: list[str]) -> int:
    count = 0
    for case_path in cases:
        prepared = prepare_program_input(
            run_id="preflight",
            case_id=Path(case_path).stem,
            task_path=case_path,
        )
        if prepared.ready:
            count += 1
    return count


def _task_reference_parent(task_path: str) -> Path | None:
    try:
        task = load_task(task_path)
    except Exception:
        return None
    return (Path(task.root) / task.reference.path).parent


def _tool_flow_preflight(config: RunConfig) -> ToolFlowPreflightIR:
    checks: list[PreflightCheckIR] = []
    if config.tool_flow != "commercial":
        checks.append(
            PreflightCheckIR(
                check_id="tool_flow.paper_flow",
                status="blocked",
                summary=(
                    "The first paper experiment should be preflighted with --tool-flow commercial."
                ),
                details={"requested_tool_flow": config.tool_flow},
            )
        )
        return ToolFlowPreflightIR(requested_tool_flow=config.tool_flow, checks=checks)

    specs = tool_specs_for_flow("commercial")
    missing_tools = 0
    for spec in specs:
        found = shutil.which(spec.tool_name)
        if found is None:
            missing_tools += 1
        checks.append(
            PreflightCheckIR(
                check_id=f"tool_flow.commercial.{spec.tool_name}",
                status="ready" if found is not None else "blocked",
                summary=(
                    f"{spec.tool_name} is available on PATH."
                    if found is not None
                    else f"{spec.tool_name} is not available on PATH."
                ),
                details={
                    "tool_name": spec.tool_name,
                    "gate_level": spec.gate_level,
                    "tool_path_configured": found is not None,
                },
            )
        )

    target_library_configured = bool(config.synthesis_target_library)
    checks.append(
        PreflightCheckIR(
            check_id="tool_flow.commercial.synthesis_target_library",
            status="ready" if target_library_configured else "missing_config",
            summary=(
                "Commercial synthesis target library is configured."
                if target_library_configured
                else "Commercial synthesis requires PRISM_SYNTH_TARGET_LIBRARY."
            ),
            details={
                "env": "PRISM_SYNTH_TARGET_LIBRARY",
                "configured": target_library_configured,
                "required_for": "dc_shell, pt_shell",
            },
        )
    )
    link_library_configured = bool(config.synthesis_link_library)
    checks.append(
        PreflightCheckIR(
            check_id="tool_flow.commercial.synthesis_link_library",
            status="ready" if link_library_configured else "optional",
            summary=(
                "Commercial synthesis link library is configured."
                if link_library_configured
                else "Commercial synthesis link library is unset; target library may be reused."
            ),
            required=False,
            details={"env": "PRISM_SYNTH_LINK_LIBRARY", "configured": link_library_configured},
        )
    )
    memory_compiler_configured = bool(config.memory_compiler_command)
    checks.append(
        PreflightCheckIR(
            check_id="tool_flow.commercial.memory_compiler",
            status="ready" if memory_compiler_configured else "optional",
            summary=(
                "Commercial memory compiler command is configured."
                if memory_compiler_configured
                else (
                    "Commercial memory compiler command is unset; required only when "
                    "memory binding needs generated SRAM macros."
                )
            ),
            required=False,
            details={
                "env": "PRISM_MEMORY_COMPILER_COMMAND",
                "configured": memory_compiler_configured,
                "required_when": "memory binding requires generated SRAM macros",
            },
        )
    )
    return ToolFlowPreflightIR(
        requested_tool_flow=config.tool_flow,
        checks=[
            *checks,
            PreflightCheckIR(
                check_id="tool_flow.commercial.summary",
                status="ready" if missing_tools == 0 else "blocked",
                summary=(
                    "Commercial tool-flow executables are available."
                    if missing_tools == 0
                    else "One or more commercial tool-flow executables are missing."
                ),
                details={"missing_tool_count": missing_tools},
            ),
        ],
    )


def _usage_tracking_preflight(config: RunConfig) -> UsageTrackingPreflightIR:
    checks = [
        PreflightCheckIR(
            check_id="usage.tokens",
            status="ready",
            summary=(
                "PRISM records input, cache, reasoning, output, and total token "
                "usage when providers return it."
            ),
            details={"run_artifact": "usage_summary.json"},
        ),
        PreflightCheckIR(
            check_id="usage.elapsed_runtime",
            status="ready",
            summary="PRISM records elapsed runtime at run and model-call granularity.",
            details={"run_artifact": "usage_summary.json"},
        ),
    ]
    if config.price_table_path is None:
        checks.append(
            PreflightCheckIR(
                check_id="usage.price_table",
                status="optional",
                summary=(
                    "No price table is configured; runs will still preserve token evidence for "
                    "later billing reconciliation."
                ),
                required=False,
                details={"env": "PRISM_PRICE_TABLE", "configured": False},
            )
        )
    else:
        price_path = Path(config.price_table_path)
        checks.append(
            PreflightCheckIR(
                check_id="usage.price_table",
                status="ready" if price_path.exists() else "blocked",
                summary=(
                    "Price table file exists for estimated API cost."
                    if price_path.exists()
                    else "Configured price table file is missing."
                ),
                required=True,
                details={
                    "env": "PRISM_PRICE_TABLE",
                    "configured": True,
                    "exists": price_path.exists(),
                },
            )
        )
    return UsageTrackingPreflightIR(checks=checks)


def _harness_rehearsal_preflight(
    *,
    enabled: bool,
    rehearsal_root: str | Path,
) -> HarnessRehearsalPreflightIR:
    root = Path(rehearsal_root)
    if not enabled:
        return HarnessRehearsalPreflightIR(
            enabled=False,
            run_root=root.as_posix(),
            checks=[
                PreflightCheckIR(
                    check_id="harness_rehearsal.selection",
                    status="skipped",
                    summary=(
                        "No fake harness rehearsal was requested; pass --run-rehearsal to "
                        "generate and audit a smoke RunPackage before live experiments."
                    ),
                    required=False,
                    details={"run_rehearsal": False},
                )
            ],
        )

    smoke_manifest = Path("benchmarks/manifests/smoke.yaml")
    checks: list[PreflightCheckIR] = []
    if not smoke_manifest.exists():
        checks.append(
            PreflightCheckIR(
                check_id="harness_rehearsal.smoke_manifest",
                status="blocked",
                summary="Fake harness rehearsal requires benchmarks/manifests/smoke.yaml.",
                details={"manifest_path": smoke_manifest.as_posix()},
            )
        )
        return HarnessRehearsalPreflightIR(
            enabled=True,
            run_root=root.as_posix(),
            checks=checks,
        )

    checks.append(
        PreflightCheckIR(
            check_id="harness_rehearsal.smoke_manifest",
            status="ready",
            summary="Fake harness rehearsal smoke manifest is available.",
            details={"manifest_path": smoke_manifest.as_posix()},
        )
    )
    try:
        result = run_benchmark_manifest(
            smoke_manifest,
            RunConfig.from_env(
                provider="fake",
                tool_flow="fake",
                run_root=root.as_posix(),
                dry_run=True,
                max_candidates=1,
                max_repairs=0,
            ),
            limit=1,
        )
        checks.append(
            PreflightCheckIR(
                check_id="harness_rehearsal.fake_benchmark",
                status="ready",
                summary="Fake benchmark rehearsal completed without live model or EDA calls.",
                details={
                    "manifest_id": result.manifest_id,
                    "attempted_cases": result.attempted_cases,
                    "skipped_cases": result.skipped_cases,
                },
            )
        )
        audit = audit_run_directory(result.run_dir)
    except Exception as exc:
        checks.append(
            PreflightCheckIR(
                check_id="harness_rehearsal.execution",
                status="blocked",
                summary="Fake harness rehearsal failed before audit.",
                details={"error": f"{type(exc).__name__}: {exc}"},
            )
        )
        return HarnessRehearsalPreflightIR(
            enabled=True,
            run_root=root.as_posix(),
            checks=checks,
        )

    blocked_layouts = audit.prompt_layout_readiness.get("blocked", 0)
    checks.append(
        PreflightCheckIR(
            check_id="harness_rehearsal.audit",
            status="ready" if audit.ok else "blocked",
            summary=(
                "Fake benchmark rehearsal RunPackage audit passed."
                if audit.ok
                else "Fake benchmark rehearsal RunPackage audit failed."
            ),
            details={
                "audit_kind": audit.audit_kind,
                "nested_runs_checked": audit.nested_runs_checked,
                "candidates": audit.candidates,
                "evidence_items": audit.evidence_items,
                "max_gate": audit.max_gate,
                "paper_claimable_evidence": audit.paper_claimable_evidence,
                "agent_contexts": audit.agent_contexts,
                "work_orders": audit.work_orders,
            },
        )
    )
    stage_evidence_ready = (
        audit.candidates > 0 and audit.evidence_items > 0 and audit.max_gate != "none"
    )
    checks.append(
        PreflightCheckIR(
            check_id="harness_rehearsal.stage_evidence",
            status="ready" if stage_evidence_ready else "blocked",
            summary=(
                "Fake rehearsal exercised stage-aware candidates and EDA evidence."
                if stage_evidence_ready
                else "Fake rehearsal did not produce stage-aware candidates and EDA evidence."
            ),
            details={
                "candidates": audit.candidates,
                "evidence_items": audit.evidence_items,
                "max_gate": audit.max_gate,
                "paper_claimable_evidence": audit.paper_claimable_evidence,
            },
        )
    )
    checks.append(
        PreflightCheckIR(
            check_id="harness_rehearsal.agent_contexts",
            status="ready" if audit.agent_contexts > 0 and blocked_layouts == 0 else "blocked",
            summary=(
                "Fake rehearsal produced auditable work-order agent contexts."
                if audit.agent_contexts > 0 and blocked_layouts == 0
                else "Fake rehearsal lacks auditable work-order agent contexts."
            ),
            details={
                "agent_contexts": audit.agent_contexts,
                "blocked_prompt_layouts": blocked_layouts,
            },
        )
    )
    return HarnessRehearsalPreflightIR(
        enabled=True,
        run_root=root.as_posix(),
        run_dir=result.run_dir,
        benchmark_run_id=result.run_id,
        audit_ok=audit.ok,
        nested_runs_checked=audit.nested_runs_checked,
        candidates=audit.candidates,
        evidence_items=audit.evidence_items,
        max_gate=audit.max_gate,
        paper_claimable_evidence=audit.paper_claimable_evidence,
        work_orders=audit.work_orders,
        agent_contexts=audit.agent_contexts,
        prompt_layout_readiness=audit.prompt_layout_readiness,
        checks=checks,
    )


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _string_mapping(value: object) -> dict[str, str]:
    if not isinstance(value, Mapping):
        return {}
    return {
        key: item for key, item in value.items() if isinstance(key, str) and isinstance(item, str)
    }


def _checks_ready(checks: list[PreflightCheckIR]) -> bool:
    return all(not check.required or check.status == "ready" for check in checks)


def _collect_blockers(checks: list[PreflightCheckIR]) -> list[str]:
    blockers: list[str] = []
    for check in checks:
        if check.required and check.status != "ready":
            blockers.append(f"{check.check_id}: {check.summary}")
    return blockers
