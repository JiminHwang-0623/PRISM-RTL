from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.experiments.reports import (
    GATE_ORDER,
    BenchmarkReportIR,
    EvidenceConfidence,
    MatrixOutcomeIR,
    MatrixStatus,
    ModelTelemetrySummaryIR,
    PrismAblationOutcomeIR,
    SuccessMatrixRowIR,
)
from prism_rtl.experiments.telemetry import RunUsageSummaryIR
from prism_rtl.ir.base import PrismBaseModel, stable_json_hash
from prism_rtl.reports.html import render_html

FirstExperimentAxis = Literal["codex", "claude-code", "prism-openai", "prism-anthropic"]
AblationAxis = Literal[
    "direct-openai",
    "direct-anthropic",
    "prism-without-plan-openai",
    "prism-without-plan-anthropic",
    "prism-without-repair-openai",
    "prism-without-repair-anthropic",
]
ComparisonAxisKind = Literal["generic_agent", "prism_provider", "direct_model", "prism_ablation"]

FIRST_EXPERIMENT_AXES: tuple[FirstExperimentAxis, ...] = (
    "codex",
    "claude-code",
    "prism-openai",
    "prism-anthropic",
)
DIRECT_ABLATION_AXES: tuple[AblationAxis, ...] = ("direct-openai", "direct-anthropic")
PRISM_ABLATION_AXES: tuple[AblationAxis, ...] = (
    "prism-without-plan-openai",
    "prism-without-plan-anthropic",
    "prism-without-repair-openai",
    "prism-without-repair-anthropic",
)


class ComparisonAxisOutcomeIR(PrismBaseModel):
    axis: FirstExperimentAxis | AblationAxis
    kind: ComparisonAxisKind
    case_id: str
    status: MatrixStatus
    max_gate: str = "none"
    evidence_confidence: EvidenceConfidence = "none"
    source_run_dir: str
    source_run_id: str
    nested_run_id: str | None = None
    report_path: str | None = None
    provider: str | None = None
    model: str | None = None
    model_telemetry: ModelTelemetrySummaryIR = Field(default_factory=ModelTelemetrySummaryIR)
    usage_summary: RunUsageSummaryIR | None = None
    runtime_seconds: float | None = Field(default=None, ge=0)
    source_count: int = Field(default=1, ge=1)
    notes: str = ""


class FirstExperimentCaseComparisonIR(PrismBaseModel):
    case_id: str
    task_path: str | None = None
    first_experiment_axes: list[ComparisonAxisOutcomeIR] = Field(default_factory=list)
    direct_ablation_axes: list[ComparisonAxisOutcomeIR] = Field(default_factory=list)
    prism_ablation_axes: list[ComparisonAxisOutcomeIR] = Field(default_factory=list)
    missing_first_experiment_axes: list[FirstExperimentAxis] = Field(default_factory=list)
    missing_direct_ablation_axes: list[AblationAxis] = Field(default_factory=list)
    missing_prism_ablation_axes: list[AblationAxis] = Field(default_factory=list)


class FirstExperimentComparisonIR(PrismBaseModel):
    comparison_id: str
    manifest_ids: list[str]
    source_run_dirs: list[str]
    required_first_experiment_axes: list[FirstExperimentAxis]
    required_direct_ablation_axes: list[AblationAxis]
    required_prism_ablation_axes: list[AblationAxis]
    excluded_tracks: list[str]
    ready_for_first_experiment_claim: bool
    paper_claimable_prism_axes: bool
    case_count: int = Field(default=0, ge=0)
    cases: list[FirstExperimentCaseComparisonIR] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    comparison_path: str | None = None
    report_path: str | None = None
    report_html_path: str | None = None


def compare_first_experiment_runs(
    run_dirs: list[str | Path],
    *,
    output_dir: str | Path | None = None,
) -> FirstExperimentComparisonIR:
    loaded = [_load_benchmark_report(run_dir) for run_dir in run_dirs]
    reports = [item[1] for item in loaded]
    run_dir_paths = [item[0] for item in loaded]
    comparison = _build_comparison(run_dir_paths, reports)
    if output_dir is None:
        return comparison
    return write_first_experiment_comparison(comparison, output_dir)


def write_first_experiment_comparison(
    comparison: FirstExperimentComparisonIR,
    output_dir: str | Path,
) -> FirstExperimentComparisonIR:
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    comparison_path = root / "first_experiment_comparison.json"
    report_path = root / "report.md"
    report_html_path = root / "report.html"
    updated = comparison.model_copy(
        update={
            "comparison_path": comparison_path.as_posix(),
            "report_path": report_path.as_posix(),
            "report_html_path": report_html_path.as_posix(),
        }
    )
    markdown = render_first_experiment_comparison_markdown(updated)
    comparison_path.write_text(updated.model_dump_json(indent=2) + "\n", encoding="utf-8")
    report_path.write_text(markdown, encoding="utf-8")
    report_html_path.write_text(
        render_html(markdown, title=f"PRISM-RTL First Experiment: {updated.comparison_id}"),
        encoding="utf-8",
    )
    return updated


def render_first_experiment_comparison_markdown(
    comparison: FirstExperimentComparisonIR,
) -> str:
    lines = [
        f"# PRISM-RTL First Experiment Comparison: {comparison.comparison_id}",
        "",
        f"- Cases: `{comparison.case_count}`",
        f"- Source benchmark runs: `{len(comparison.source_run_dirs)}`",
        "- Required first-experiment axes: "
        + ", ".join(f"`{axis}`" for axis in comparison.required_first_experiment_axes),
        "- Required direct ablations: "
        + ", ".join(f"`{axis}`" for axis in comparison.required_direct_ablation_axes),
        "- Required PRISM ablations: "
        + ", ".join(f"`{axis}`" for axis in comparison.required_prism_ablation_axes),
        "- Excluded tracks: " + ", ".join(f"`{track}`" for track in comparison.excluded_tracks),
        "- Ready for first-experiment claim: "
        f"`{_yes_no(comparison.ready_for_first_experiment_claim)}`",
        f"- Paper-claimable PRISM axes: `{_yes_no(comparison.paper_claimable_prism_axes)}`",
        "",
        "## First Experiment Axes",
        "",
        "| Case | Axis | Status | Gate | Evidence | Provider | Model | Calls | Runtime | Cost |",
        "| --- | --- | --- | --- | --- | --- | --- | ---: | ---: | --- |",
    ]
    for case in comparison.cases:
        for outcome in case.first_experiment_axes:
            lines.append(_axis_row(outcome))
    lines.extend(
        [
            "",
            "## Direct Model Ablations",
            "",
            "| Case | Axis | Status | Gate | Evidence | Provider | Model | Calls | "
            "Runtime | Cost |",
            "| --- | --- | --- | --- | --- | --- | --- | ---: | ---: | --- |",
        ]
    )
    for case in comparison.cases:
        for outcome in case.direct_ablation_axes:
            lines.append(_axis_row(outcome))
    lines.extend(
        [
            "",
            "## PRISM Ablations",
            "",
            "| Case | Axis | Status | Gate | Evidence | Provider | Model | Calls | "
            "Runtime | Cost |",
            "| --- | --- | --- | --- | --- | --- | --- | ---: | ---: | --- |",
        ]
    )
    for case in comparison.cases:
        for outcome in case.prism_ablation_axes:
            lines.append(_axis_row(outcome))
    lines.extend(["", "## Missing Axes", ""])
    for case in comparison.cases:
        missing_first = ", ".join(f"`{axis}`" for axis in case.missing_first_experiment_axes)
        missing_direct = ", ".join(f"`{axis}`" for axis in case.missing_direct_ablation_axes)
        missing_prism = ", ".join(f"`{axis}`" for axis in case.missing_prism_ablation_axes)
        lines.append(
            f"- `{case.case_id}`: first={missing_first or '`none`'}, "
            f"direct={missing_direct or '`none`'}, "
            f"prism_ablation={missing_prism or '`none`'}"
        )
    lines.extend(["", "## Blockers", ""])
    if comparison.blockers:
        lines.extend(f"- {blocker}" for blocker in comparison.blockers)
    else:
        lines.append("- `none`")
    return "\n".join(lines)


def _build_comparison(
    run_dirs: list[Path],
    reports: list[BenchmarkReportIR],
) -> FirstExperimentComparisonIR:
    manifest_ids = sorted({report.manifest_id for report in reports})
    case_rows: dict[str, list[tuple[Path, BenchmarkReportIR, SuccessMatrixRowIR]]] = defaultdict(
        list
    )
    for run_dir, report in zip(run_dirs, reports, strict=True):
        for row in report.rows:
            case_rows[row.case_id].append((run_dir, report, row))

    cases: list[FirstExperimentCaseComparisonIR] = []
    blockers: list[str] = []
    for case_id in sorted(case_rows):
        outcomes: dict[FirstExperimentAxis | AblationAxis, list[ComparisonAxisOutcomeIR]] = (
            defaultdict(list)
        )
        task_path: str | None = None
        for run_dir, report, row in case_rows[case_id]:
            task_path = task_path or row.task_path
            _collect_row_outcomes(outcomes, run_dir=run_dir, report=report, row=row)
        first_axes = [
            _select_axis_outcome(
                outcomes[first_axis], axis=first_axis, case_id=case_id, blockers=blockers
            )
            for first_axis in FIRST_EXPERIMENT_AXES
            if outcomes.get(first_axis)
        ]
        direct_axes = [
            _select_axis_outcome(
                outcomes[direct_axis], axis=direct_axis, case_id=case_id, blockers=blockers
            )
            for direct_axis in DIRECT_ABLATION_AXES
            if outcomes.get(direct_axis)
        ]
        prism_ablation_axes = [
            _select_axis_outcome(
                outcomes[ablation_axis], axis=ablation_axis, case_id=case_id, blockers=blockers
            )
            for ablation_axis in PRISM_ABLATION_AXES
            if outcomes.get(ablation_axis)
        ]
        missing_first = [
            first_axis for first_axis in FIRST_EXPERIMENT_AXES if not outcomes.get(first_axis)
        ]
        missing_direct = [
            direct_axis for direct_axis in DIRECT_ABLATION_AXES if not outcomes.get(direct_axis)
        ]
        missing_prism_ablation = [
            ablation_axis
            for ablation_axis in PRISM_ABLATION_AXES
            if not outcomes.get(ablation_axis)
        ]
        for first_axis in missing_first:
            blockers.append(f"{case_id}: missing first-experiment axis {first_axis}.")
        for direct_axis in missing_direct:
            blockers.append(f"{case_id}: missing direct model ablation axis {direct_axis}.")
        for ablation_axis in missing_prism_ablation:
            blockers.append(f"{case_id}: missing PRISM ablation axis {ablation_axis}.")
        for outcome in first_axes:
            if outcome.status == "not_attempted":
                blockers.append(f"{case_id}: {outcome.axis} was not attempted.")
        for outcome in direct_axes:
            if outcome.status == "not_attempted":
                blockers.append(f"{case_id}: {outcome.axis} was not attempted.")
        for outcome in prism_ablation_axes:
            if outcome.status == "not_attempted":
                blockers.append(f"{case_id}: {outcome.axis} was not attempted.")
        cases.append(
            FirstExperimentCaseComparisonIR(
                case_id=case_id,
                task_path=task_path,
                first_experiment_axes=first_axes,
                direct_ablation_axes=direct_axes,
                prism_ablation_axes=prism_ablation_axes,
                missing_first_experiment_axes=missing_first,
                missing_direct_ablation_axes=missing_direct,
                missing_prism_ablation_axes=missing_prism_ablation,
            )
        )

    blockers.extend(_manifest_blockers(manifest_ids))
    paper_claimable_prism_axes = _paper_claimable_prism_axes(cases, blockers)
    ready = not blockers
    comparison_id = (
        "first-exp-"
        + stable_json_hash(
            {
                "manifest_ids": manifest_ids,
                "run_dirs": [path.as_posix() for path in run_dirs],
                "cases": [case.case_id for case in cases],
            }
        )[:12]
    )
    return FirstExperimentComparisonIR(
        comparison_id=comparison_id,
        manifest_ids=manifest_ids,
        source_run_dirs=[path.as_posix() for path in run_dirs],
        required_first_experiment_axes=list(FIRST_EXPERIMENT_AXES),
        required_direct_ablation_axes=list(DIRECT_ABLATION_AXES),
        required_prism_ablation_axes=list(PRISM_ABLATION_AXES),
        excluded_tracks=["prism-local"],
        ready_for_first_experiment_claim=ready,
        paper_claimable_prism_axes=paper_claimable_prism_axes,
        case_count=len(cases),
        cases=cases,
        blockers=blockers,
    )


def _collect_row_outcomes(
    outcomes: dict[FirstExperimentAxis | AblationAxis, list[ComparisonAxisOutcomeIR]],
    *,
    run_dir: Path,
    report: BenchmarkReportIR,
    row: SuccessMatrixRowIR,
) -> None:
    for baseline in row.generic_agent_baselines:
        if baseline.baseline not in {"codex", "claude-code"}:
            continue
        outcomes[baseline.baseline].append(
            ComparisonAxisOutcomeIR(
                axis=baseline.baseline,
                kind="generic_agent",
                case_id=row.case_id,
                status=baseline.status,
                source_run_dir=run_dir.as_posix(),
                source_run_id=report.run_id,
                nested_run_id=baseline.run_id,
                report_path=baseline.report_path,
                runtime_seconds=baseline.runtime_seconds,
                notes=baseline.notes,
            )
        )
    for provider in row.prism_result.model_telemetry.providers:
        if provider not in {"openai", "anthropic"}:
            continue
        prism_axis: FirstExperimentAxis = (
            "prism-openai" if provider == "openai" else "prism-anthropic"
        )
        outcomes[prism_axis].append(
            _outcome_from_matrix(prism_axis, "prism_provider", row.prism_result, run_dir, report)
        )
    for provider in row.direct_baseline.model_telemetry.providers:
        if provider not in {"openai", "anthropic"}:
            continue
        direct_axis: AblationAxis = "direct-openai" if provider == "openai" else "direct-anthropic"
        outcomes[direct_axis].append(
            _outcome_from_matrix(direct_axis, "direct_model", row.direct_baseline, run_dir, report)
        )
    for ablation in row.prism_ablations:
        for provider in ablation.model_telemetry.providers:
            axis = _prism_ablation_axis(ablation.ablation, provider)
            if axis is None:
                continue
            outcomes[axis].append(_outcome_from_prism_ablation(axis, ablation, run_dir, report))


def _outcome_from_matrix(
    axis: FirstExperimentAxis | AblationAxis,
    kind: Literal["prism_provider", "direct_model"],
    outcome: MatrixOutcomeIR,
    run_dir: Path,
    report: BenchmarkReportIR,
) -> ComparisonAxisOutcomeIR:
    provider = _single_or_none(outcome.model_telemetry.providers)
    model = _single_or_none(outcome.model_telemetry.models)
    usage_summary = _load_usage_summary(outcome.report_path)
    return ComparisonAxisOutcomeIR(
        axis=axis,
        kind=kind,
        case_id="",
        status=outcome.status,
        max_gate=outcome.max_gate,
        evidence_confidence=outcome.evidence_confidence,
        source_run_dir=run_dir.as_posix(),
        source_run_id=report.run_id,
        nested_run_id=outcome.run_id,
        report_path=outcome.report_path,
        provider=provider,
        model=model,
        model_telemetry=outcome.model_telemetry,
        usage_summary=usage_summary,
        runtime_seconds=usage_summary.runtime_seconds if usage_summary is not None else None,
        notes=outcome.notes,
    )


def _outcome_from_prism_ablation(
    axis: AblationAxis,
    ablation: PrismAblationOutcomeIR,
    run_dir: Path,
    report: BenchmarkReportIR,
) -> ComparisonAxisOutcomeIR:
    usage_summary = _load_usage_summary_path(ablation.usage_summary_path)
    model_telemetry = ablation.model_telemetry
    provider = _single_or_none(model_telemetry.providers)
    model = _single_or_none(model_telemetry.models)
    return ComparisonAxisOutcomeIR(
        axis=axis,
        kind="prism_ablation",
        case_id="",
        status=ablation.status,
        max_gate=ablation.max_gate,
        evidence_confidence=ablation.evidence_confidence,
        source_run_dir=run_dir.as_posix(),
        source_run_id=report.run_id,
        nested_run_id=ablation.run_id,
        report_path=ablation.report_path,
        provider=provider,
        model=model,
        model_telemetry=model_telemetry,
        usage_summary=usage_summary,
        runtime_seconds=ablation.runtime_seconds,
        notes=ablation.notes,
    )


def _select_axis_outcome(
    candidates: list[ComparisonAxisOutcomeIR],
    *,
    axis: FirstExperimentAxis | AblationAxis,
    case_id: str,
    blockers: list[str],
) -> ComparisonAxisOutcomeIR:
    sorted_candidates = sorted(
        candidates,
        key=lambda item: (
            _status_rank(item.status),
            _gate_rank(item.max_gate),
            item.evidence_confidence == "paper-claimable",
        ),
        reverse=True,
    )
    selected = sorted_candidates[0].model_copy(
        update={"case_id": case_id, "source_count": len(candidates)}
    )
    if len(candidates) > 1 and selected.kind != "generic_agent":
        blockers.append(f"{case_id}: duplicate {axis} outcomes found across benchmark runs.")
    return selected


def _paper_claimable_prism_axes(
    cases: list[FirstExperimentCaseComparisonIR],
    blockers: list[str],
) -> bool:
    ok = True
    for case in cases:
        by_axis = {outcome.axis: outcome for outcome in case.first_experiment_axes}
        for axis in ("prism-openai", "prism-anthropic"):
            outcome = by_axis.get(axis)
            if outcome is None:
                ok = False
                continue
            if not (
                outcome.status == "success"
                and outcome.evidence_confidence == "paper-claimable"
                and _gate_at_least(outcome.max_gate, "synth")
            ):
                ok = False
                blockers.append(
                    f"{case.case_id}: {axis} is not paper-claimable at synth or beyond."
                )
    return ok


def _manifest_blockers(manifest_ids: list[str]) -> list[str]:
    if len(manifest_ids) <= 1:
        return []
    return [f"benchmark runs use different manifest IDs: {manifest_ids}."]


def _load_benchmark_report(run_dir: str | Path) -> tuple[Path, BenchmarkReportIR]:
    root = Path(run_dir)
    payload = json.loads((root / "success_matrix.json").read_text(encoding="utf-8"))
    return root, BenchmarkReportIR.model_validate(payload)


def _load_usage_summary(report_path: str | None) -> RunUsageSummaryIR | None:
    if report_path is None:
        return None
    usage_path = Path(report_path).parent / "usage_summary.json"
    if not usage_path.exists():
        return None
    return RunUsageSummaryIR.model_validate_json(usage_path.read_text(encoding="utf-8"))


def _load_usage_summary_path(usage_summary_path: str | None) -> RunUsageSummaryIR | None:
    if usage_summary_path is None:
        return None
    path = Path(usage_summary_path)
    if not path.exists():
        return None
    return RunUsageSummaryIR.model_validate_json(path.read_text(encoding="utf-8"))


def _prism_ablation_axis(ablation: str, provider: str) -> AblationAxis | None:
    if provider not in {"openai", "anthropic"}:
        return None
    if ablation == "prism-without-plan":
        return (
            "prism-without-plan-openai" if provider == "openai" else "prism-without-plan-anthropic"
        )
    if ablation == "prism-without-repair":
        return (
            "prism-without-repair-openai"
            if provider == "openai"
            else "prism-without-repair-anthropic"
        )
    return None


def _axis_row(outcome: ComparisonAxisOutcomeIR) -> str:
    cost = (
        outcome.usage_summary.estimated_api_cost_usd if outcome.usage_summary is not None else None
    )
    return (
        f"| `{outcome.case_id}` | `{outcome.axis}` | `{outcome.status}` | "
        f"`{outcome.max_gate}` | `{outcome.evidence_confidence}` | "
        f"`{outcome.provider or 'n/a'}` | `{outcome.model or 'n/a'}` | "
        f"`{outcome.model_telemetry.call_count}` | "
        f"`{_runtime_display(outcome)}` | `{cost or 'n/a'}` |"
    )


def _runtime_display(outcome: ComparisonAxisOutcomeIR) -> str:
    if outcome.usage_summary is not None:
        return outcome.usage_summary.runtime_display
    if outcome.runtime_seconds is None:
        return "n/a"
    return str(outcome.runtime_seconds)


def _single_or_none(values: list[str]) -> str | None:
    return values[0] if len(values) == 1 else None


def _status_rank(status: MatrixStatus) -> int:
    return {"not_attempted": 0, "failure": 1, "weak_success": 2, "success": 3}[status]


def _gate_rank(gate: str) -> int:
    return GATE_ORDER.index(gate) if gate in GATE_ORDER else 0


def _gate_at_least(actual: str, minimum: str) -> bool:
    return _gate_rank(actual) >= _gate_rank(minimum)


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"
