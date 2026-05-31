from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import Field

from prism_rtl.config import GenericAgentBaselineName, PrismAblationName
from prism_rtl.experiments.ablations import PrismAblationResultIR
from prism_rtl.experiments.baselines import BaselineResultIR
from prism_rtl.experiments.generic_agents import GenericAgentBaselineResultIR
from prism_rtl.experiments.metrics import evidence_confidence_from_statuses
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.task import ProgramTaskIR

MatrixStatus = Literal["success", "failure", "weak_success", "not_attempted"]
EvidenceConfidence = Literal["none", "fake-only", "weak", "paper-claimable"]
BenchmarkSplitName = Literal["train", "validation", "holdout"]
FailureStage = Literal[
    "program_analysis",
    "microarchitecture_plan",
    "rtl_generation",
    "verification_plan",
    "tool_flow",
    "oracle",
    "contract",
    "none",
]

GATE_ORDER = [
    "none",
    "parse",
    "compile",
    "elaborate",
    "sim_gold",
    "assert",
    "synth",
    "equiv",
    "timing",
    "ppa_target",
]


class SourceStatusIR(PrismBaseModel):
    upstream_available: bool = True
    license_checked: bool = True
    source_commit: str | None = None


class PriorClaimIR(PrismBaseModel):
    status: Literal["reported_success", "reported_failure", "mixed", "not_reported"] = (
        "not_reported"
    )
    evidence_kind: Literal["paper_table", "upstream_script", "reproduced_run", "unavailable"] = (
        "unavailable"
    )
    cited_artifact: str | None = None


class PriorReproductionIR(PrismBaseModel):
    status: Literal[
        "reproduced_success", "reproduced_failure", "not_attempted", "not_reproducible"
    ] = "not_attempted"
    tool_flow: Literal["commercial", "open", "fake", "unknown"] = "unknown"


class ModelTelemetrySummaryIR(PrismBaseModel):
    call_count: int = Field(default=0, ge=0)
    providers: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    prompt_profile_versions: list[str] = Field(default_factory=list)
    schema_names: list[str] = Field(default_factory=list)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    cached_tokens: int | None = Field(default=None, ge=0)
    cache_creation_input_tokens: int | None = Field(default=None, ge=0)
    cache_read_input_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    request_ids_observed: int = Field(default=0, ge=0)


class MatrixOutcomeIR(PrismBaseModel):
    status: MatrixStatus = "not_attempted"
    max_gate: str = "none"
    evidence_confidence: EvidenceConfidence = "none"
    run_id: str | None = None
    report_path: str | None = None
    model_telemetry: ModelTelemetrySummaryIR = Field(default_factory=ModelTelemetrySummaryIR)
    notes: str = ""


class GenericAgentBaselineOutcomeIR(PrismBaseModel):
    baseline: GenericAgentBaselineName
    status: MatrixStatus = "not_attempted"
    run_id: str | None = None
    report_path: str | None = None
    command_configured: bool = False
    command_executable: str | None = None
    command_hash: str | None = None
    prompt_path: str | None = None
    stdout_path: str | None = None
    stderr_path: str | None = None
    output_dir: str | None = None
    runtime_seconds: float = Field(default=0.0, ge=0)
    exit_code: int | None = None
    timed_out: bool = False
    notes: str = ""


class PrismAblationOutcomeIR(PrismBaseModel):
    ablation: PrismAblationName
    status: MatrixStatus = "not_attempted"
    max_gate: str = "none"
    evidence_confidence: EvidenceConfidence = "none"
    run_id: str | None = None
    report_path: str | None = None
    report_html_path: str | None = None
    usage_summary_path: str | None = None
    run_package_manifest_path: str | None = None
    runtime_seconds: float = Field(default=0.0, ge=0)
    runtime_display: str = "0s"
    model_telemetry: ModelTelemetrySummaryIR = Field(default_factory=ModelTelemetrySummaryIR)
    notes: str = ""


class FailureOwnerIR(PrismBaseModel):
    stage: FailureStage = "none"
    reason: str | None = None


class PreparedInputSummaryIR(PrismBaseModel):
    ready: bool = False
    artifact_path: str | None = None
    task_hash: str | None = None
    contract_hash: str | None = None
    source_hash_count: int = Field(default=0, ge=0)
    data_hash_count: int = Field(default=0, ge=0)
    missing_required_count: int = Field(default=0, ge=0)
    notes: list[str] = Field(default_factory=list)


class SuccessMatrixRowIR(PrismBaseModel):
    case_id: str
    task_path: str | None = None
    split: BenchmarkSplitName | None = None
    memory_writes_allowed: bool | None = None
    selection_reason: str | None = None
    source_status: SourceStatusIR = Field(default_factory=SourceStatusIR)
    prior_claim: PriorClaimIR = Field(default_factory=PriorClaimIR)
    prior_reproduction: PriorReproductionIR = Field(default_factory=PriorReproductionIR)
    direct_baseline: MatrixOutcomeIR = Field(default_factory=MatrixOutcomeIR)
    generic_agent_baselines: list[GenericAgentBaselineOutcomeIR] = Field(default_factory=list)
    prism_ablations: list[PrismAblationOutcomeIR] = Field(default_factory=list)
    prism_result: MatrixOutcomeIR = Field(default_factory=MatrixOutcomeIR)
    comparison_class: list[str] = Field(default_factory=list)
    failure_owner: FailureOwnerIR = Field(default_factory=FailureOwnerIR)
    prepared_input: PreparedInputSummaryIR = Field(default_factory=PreparedInputSummaryIR)


class BenchmarkClaimReadinessIR(PrismBaseModel):
    paper_claimable: bool = False
    attempted_cases: int = Field(default=0, ge=0)
    paper_claimable_cases: int = Field(default=0, ge=0)
    weak_success_cases: int = Field(default=0, ge=0)
    failure_cases: int = Field(default=0, ge=0)
    not_attempted_cases: int = Field(default=0, ge=0)
    direct_baseline_attempted_cases: int = Field(default=0, ge=0)
    generic_agent_baseline_attempted_cases: int = Field(default=0, ge=0)
    prism_ablation_attempted_cases: int = Field(default=0, ge=0)
    blockers: list[str] = Field(default_factory=list)


class BenchmarkReportIR(PrismBaseModel):
    manifest_id: str
    run_id: str
    run_dir: str | None = None
    rows: list[SuccessMatrixRowIR]
    claim_readiness: BenchmarkClaimReadinessIR = Field(default_factory=BenchmarkClaimReadinessIR)
    split_manifest_path: str | None = None
    selected_split: BenchmarkSplitName | None = None
    attempted_cases: int = Field(default=0, ge=0)
    skipped_cases: int = Field(default=0, ge=0)


def success_matrix_row(
    *,
    task_path: str,
    task: ProgramTaskIR,
    direct_baseline: BaselineResultIR,
    generic_agent_baselines: list[GenericAgentBaselineResultIR] | None = None,
    prism_ablations: list[PrismAblationResultIR] | None = None,
    prism_run: Mapping[str, Any],
    episode: Mapping[str, Any],
    prior: Mapping[str, Any] | None = None,
    model_telemetry: ModelTelemetrySummaryIR | None = None,
    split: BenchmarkSplitName | None = None,
    memory_writes_allowed: bool | None = None,
    selection_reason: str | None = None,
    case_id: str | None = None,
    prepared_input: PreparedInputSummaryIR | None = None,
) -> SuccessMatrixRowIR:
    prior_payload = prior or {}
    row = SuccessMatrixRowIR(
        case_id=case_id or task.task_id,
        task_path=task_path,
        split=split,
        memory_writes_allowed=memory_writes_allowed,
        selection_reason=selection_reason,
        source_status=SourceStatusIR.model_validate(prior_payload.get("source_status", {})),
        prior_claim=PriorClaimIR.model_validate(prior_payload.get("prior_claim", {})),
        prior_reproduction=PriorReproductionIR.model_validate(
            prior_payload.get("prior_reproduction", {})
        ),
        direct_baseline=_baseline_outcome(direct_baseline),
        generic_agent_baselines=[
            _generic_agent_outcome(result) for result in (generic_agent_baselines or [])
        ],
        prism_ablations=[_prism_ablation_outcome(result) for result in (prism_ablations or [])],
        prism_result=_prism_outcome(prism_run, episode, model_telemetry=model_telemetry),
        prepared_input=prepared_input or PreparedInputSummaryIR(),
    )
    row.comparison_class = _comparison_classes(row)
    row.failure_owner = _failure_owner(episode)
    return row


def skipped_success_matrix_row(
    *,
    case_id: str,
    reason: str,
    task_path: str | None = None,
    prior: Mapping[str, Any] | None = None,
    split: BenchmarkSplitName | None = None,
    memory_writes_allowed: bool | None = None,
    selection_reason: str | None = None,
) -> SuccessMatrixRowIR:
    prior_payload = prior or {}
    outcome = MatrixOutcomeIR(
        status="not_attempted",
        max_gate="none",
        evidence_confidence="none",
        notes=reason,
    )
    return SuccessMatrixRowIR(
        case_id=case_id,
        task_path=task_path,
        split=split,
        memory_writes_allowed=memory_writes_allowed,
        selection_reason=selection_reason,
        source_status=SourceStatusIR.model_validate(prior_payload.get("source_status", {})),
        prior_claim=PriorClaimIR.model_validate(prior_payload.get("prior_claim", {})),
        prior_reproduction=PriorReproductionIR.model_validate(
            prior_payload.get("prior_reproduction", {})
        ),
        direct_baseline=outcome,
        generic_agent_baselines=[],
        prism_result=outcome,
        failure_owner=FailureOwnerIR(stage="none", reason=reason),
    )


def render_success_matrix_markdown(report: BenchmarkReportIR) -> str:
    lines = [
        f"# PRISM-RTL Benchmark Report: {report.manifest_id}",
        "",
        f"- Benchmark run ID: `{report.run_id}`",
        f"- Cases: `{len(report.rows)}`",
        f"- Attempted / skipped cases: `{report.attempted_cases}` / `{report.skipped_cases}`",
    ]
    if report.split_manifest_path is not None:
        selected_split = report.selected_split or "all"
        lines.extend(
            [
                f"- Split manifest: `{report.split_manifest_path}`",
                f"- Selected split: `{selected_split}`",
            ]
        )
    lines.extend(
        [
            "",
            "## Success Matrix",
            "",
            "| Case | Split | Memory writes | Prior claim | Direct baseline | "
            "Direct gate | Direct evidence | Generic agents | PRISM ablations | "
            "PRISM result | PRISM gate | "
            "PRISM evidence | Classes |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in report.rows:
        classes = ", ".join(row.comparison_class) or "none"
        split = row.split or "unsplit"
        memory_writes = _memory_write_display(row.memory_writes_allowed)
        lines.append(
            f"| `{row.case_id}` | `{split}` | `{memory_writes}` | `{row.prior_claim.status}` | "
            f"`{row.direct_baseline.status}` | `{row.direct_baseline.max_gate}` | "
            f"`{row.direct_baseline.evidence_confidence}` | "
            f"{_generic_agent_status_display(row.generic_agent_baselines)} | "
            f"{_prism_ablation_status_display(row.prism_ablations)} | "
            f"`{row.prism_result.status}` | "
            f"`{row.prism_result.max_gate}` | `{row.prism_result.evidence_confidence}` | "
            f"{classes} |"
        )
    lines.extend(
        [
            "",
            "## Prepared Inputs",
            "",
            "| Case | Ready | Source hashes | Data hashes | Missing required | "
            "Contract hash | Artifact |",
            "| --- | --- | ---: | ---: | ---: | --- | --- |",
        ]
    )
    for row in report.rows:
        prepared = row.prepared_input
        lines.append(
            f"| `{row.case_id}` | `{_yes_no(prepared.ready)}` | "
            f"`{prepared.source_hash_count}` | `{prepared.data_hash_count}` | "
            f"`{prepared.missing_required_count}` | "
            f"`{_short_hash(prepared.contract_hash)}` | "
            f"`{_path_display(prepared.artifact_path, root=report.run_dir)}` |"
        )
    lines.extend(
        [
            "",
            "## Direct Baseline Telemetry",
            "",
            "| Case | Direct model calls | Providers | Models | Schemas | Total tokens |",
            "| --- | ---: | --- | --- | --- | ---: |",
        ]
    )
    for row in report.rows:
        telemetry = row.direct_baseline.model_telemetry
        lines.append(
            f"| `{row.case_id}` | `{telemetry.call_count}` | "
            f"{_list_display(telemetry.providers)} | {_list_display(telemetry.models)} | "
            f"{_list_display(telemetry.schema_names)} | "
            f"`{_int_display(telemetry.total_tokens)}` |"
        )
    lines.extend(
        [
            "",
            "## Generic Coding-Agent Baselines",
            "",
            "| Case | Baseline | Status | Command | Exit | Runtime |",
            "| --- | --- | --- | --- | ---: | ---: |",
        ]
    )
    for row in report.rows:
        if not row.generic_agent_baselines:
            lines.append(f"| `{row.case_id}` | `none` | `not_attempted` | `no` | `n/a` | `0.0` |")
        for baseline in row.generic_agent_baselines:
            exit_code = "n/a" if baseline.exit_code is None else str(baseline.exit_code)
            lines.append(
                f"| `{row.case_id}` | `{baseline.baseline}` | `{baseline.status}` | "
                f"`{_yes_no(baseline.command_configured)}` | `{exit_code}` | "
                f"`{baseline.runtime_seconds}` |"
            )
    lines.extend(
        [
            "",
            "## Model Telemetry",
            "",
            "| Case | PRISM model calls | Providers | Models | Schemas | Total tokens |",
            "| --- | ---: | --- | --- | --- | ---: |",
        ]
    )
    for row in report.rows:
        telemetry = row.prism_result.model_telemetry
        lines.append(
            f"| `{row.case_id}` | `{telemetry.call_count}` | "
            f"{_list_display(telemetry.providers)} | {_list_display(telemetry.models)} | "
            f"{_list_display(telemetry.schema_names)} | "
            f"`{_int_display(telemetry.total_tokens)}` |"
        )
    lines.extend(
        [
            "",
            "## PRISM Ablations",
            "",
            "| Case | Ablation | Status | Gate | Evidence | Calls | Runtime | Report |",
            "| --- | --- | --- | --- | --- | ---: | ---: | --- |",
        ]
    )
    for row in report.rows:
        if not row.prism_ablations:
            lines.append(
                f"| `{row.case_id}` | `none` | `not_attempted` | `none` | "
                "`none` | `0` | `0s` | `none` |"
            )
        for ablation in row.prism_ablations:
            lines.append(
                f"| `{row.case_id}` | `{ablation.ablation}` | `{ablation.status}` | "
                f"`{ablation.max_gate}` | `{ablation.evidence_confidence}` | "
                f"`{ablation.model_telemetry.call_count}` | `{ablation.runtime_display}` | "
                f"`{_path_display(ablation.report_path, root=report.run_dir)}` |"
            )
    lines.extend(
        [
            "",
            "## Evidence Scope",
            "",
            "Rows marked `weak_success` are not paper-claimable. They indicate "
            "fake-only evidence or real-but-limited evidence such as open-source "
            "simulation without paper-claimable synthesis, equivalence, timing, or PPA gates. "
            "Use the max gate and model telemetry columns to scope any claim.",
            "",
            "## Claim Readiness",
            "",
            f"- Paper-claimable matrix: `{_yes_no(report.claim_readiness.paper_claimable)}`",
            f"- Paper-claimable cases: `{report.claim_readiness.paper_claimable_cases}`",
            f"- Weak-success cases: `{report.claim_readiness.weak_success_cases}`",
            f"- Failure cases: `{report.claim_readiness.failure_cases}`",
            f"- Not-attempted cases: `{report.claim_readiness.not_attempted_cases}`",
            "- Direct baseline attempted cases: "
            f"`{report.claim_readiness.direct_baseline_attempted_cases}`",
            "- Generic agent baseline attempted cases: "
            f"`{report.claim_readiness.generic_agent_baseline_attempted_cases}`",
            "- PRISM ablation attempted cases: "
            f"`{report.claim_readiness.prism_ablation_attempted_cases}`",
            "",
        ]
    )
    if report.claim_readiness.blockers:
        lines.extend(["Claim blockers:", ""])
        for blocker in report.claim_readiness.blockers:
            lines.append(f"- {blocker}")
        lines.append("")
    lines.extend(
        [
            "## Case Artifacts",
            "",
        ]
    )
    for row in report.rows:
        direct_report = _path_display(row.direct_baseline.report_path, root=report.run_dir)
        prism_report = _path_display(row.prism_result.report_path, root=report.run_dir)
        generic_reports = _generic_agent_reports_display(row, root=report.run_dir)
        lines.extend(
            [
                f"- Case `{row.case_id}`",
                f"- Direct report: `{direct_report}`",
                f"- Generic agent reports: {generic_reports}",
                "- PRISM ablation reports: "
                f"{_prism_ablation_reports_display(row, root=report.run_dir)}",
                f"- PRISM report: `{prism_report}`",
                f"- Failure owner: `{row.failure_owner.stage}`"
                + (
                    f" ({row.failure_owner.reason})" if row.failure_owner.reason is not None else ""
                ),
                f"- Direct notes: {_note_display(row.direct_baseline.notes)}",
                f"- PRISM notes: {_note_display(row.prism_result.notes)}",
                "",
            ]
        )
    return "\n".join(lines)


def _memory_write_display(value: bool | None) -> str:
    if value is None:
        return "n/a"
    return "yes" if value else "no"


def model_telemetry_from_events(
    events: Iterable[Mapping[str, Any]],
) -> ModelTelemetrySummaryIR:
    calls = [
        event.get("payload")
        for event in events
        if event.get("event") == "model_call" and isinstance(event.get("payload"), Mapping)
    ]
    payloads = [call for call in calls if isinstance(call, Mapping)]
    return ModelTelemetrySummaryIR(
        call_count=len(payloads),
        providers=_unique_strings(payload.get("provider") for payload in payloads),
        models=_unique_strings(payload.get("model") for payload in payloads),
        prompt_profile_versions=_unique_strings(
            payload.get("prompt_profile_version") for payload in payloads
        ),
        schema_names=_unique_strings(payload.get("schema_name") for payload in payloads),
        input_tokens=_sum_usage(payloads, "input_tokens"),
        output_tokens=_sum_usage(payloads, "output_tokens"),
        total_tokens=_sum_usage(payloads, "total_tokens"),
        cached_tokens=_sum_usage(payloads, "cached_tokens"),
        cache_creation_input_tokens=_sum_usage(payloads, "cache_creation_input_tokens"),
        cache_read_input_tokens=_sum_usage(payloads, "cache_read_input_tokens"),
        reasoning_tokens=_sum_usage(payloads, "reasoning_tokens"),
        request_ids_observed=sum(1 for payload in payloads if payload.get("request_id")),
    )


def benchmark_claim_readiness(
    rows: Iterable[SuccessMatrixRowIR],
) -> BenchmarkClaimReadinessIR:
    row_list = list(rows)
    attempted_rows = [row for row in row_list if row.prism_result.status != "not_attempted"]
    blockers: list[str] = []
    paper_claimable_cases = 0
    weak_success_cases = 0
    failure_cases = 0
    not_attempted_cases = 0
    direct_baseline_attempted_cases = 0
    generic_agent_baseline_attempted_cases = 0
    prism_ablation_attempted_cases = 0
    for row in row_list:
        direct_attempted = (
            row.direct_baseline.run_id is not None
            or row.direct_baseline.model_telemetry.call_count > 0
        )
        if direct_attempted:
            direct_baseline_attempted_cases += 1
        generic_by_name = {item.baseline: item for item in row.generic_agent_baselines}
        for required_baseline in ("codex", "claude-code"):
            generic = generic_by_name.get(required_baseline)
            if generic is None:
                blockers.append(
                    f"{row.case_id}: {required_baseline} generic-agent baseline is missing."
                )
                continue
            generic_attempted = generic.run_id is not None and generic.status != "not_attempted"
            if generic_attempted:
                generic_agent_baseline_attempted_cases += 1
            else:
                blockers.append(
                    f"{row.case_id}: {required_baseline} generic-agent baseline was not attempted."
                )
        ablation_by_name = {item.ablation: item for item in row.prism_ablations}
        for required_ablation in ("prism-without-plan", "prism-without-repair"):
            ablation = ablation_by_name.get(required_ablation)
            if ablation is None:
                blockers.append(f"{row.case_id}: {required_ablation} ablation is missing.")
                continue
            ablation_attempted = (
                ablation.run_id is not None
                and ablation.status != "not_attempted"
                and ablation.model_telemetry.call_count > 0
            )
            if ablation_attempted:
                prism_ablation_attempted_cases += 1
            else:
                blockers.append(f"{row.case_id}: {required_ablation} ablation was not attempted.")
        if row.prism_result.status == "success":
            if row.prism_result.evidence_confidence == "paper-claimable" and _gate_at_least(
                row.prism_result.max_gate, "synth"
            ):
                paper_claimable_cases += 1
            else:
                if row.prism_result.evidence_confidence != "paper-claimable":
                    blockers.append(
                        f"{row.case_id}: success lacks paper-claimable evidence confidence."
                    )
                if not _gate_at_least(row.prism_result.max_gate, "synth"):
                    blockers.append(
                        f"{row.case_id}: PRISM max gate {row.prism_result.max_gate} is "
                        "below backend claim gate synth."
                    )
        elif row.prism_result.status == "weak_success":
            weak_success_cases += 1
            blockers.append(
                f"{row.case_id}: PRISM reached {row.prism_result.max_gate} with "
                f"{row.prism_result.evidence_confidence} evidence."
            )
        elif row.prism_result.status == "failure":
            failure_cases += 1
            blockers.append(f"{row.case_id}: PRISM result failed.")
        else:
            not_attempted_cases += 1
            blockers.append(f"{row.case_id}: PRISM was not attempted.")
        if row.direct_baseline.status == "not_attempted":
            blockers.append(f"{row.case_id}: direct/raw baseline was not attempted.")
        elif not direct_attempted:
            blockers.append(f"{row.case_id}: direct/raw baseline lacks run or model telemetry.")
        elif "fake" in row.direct_baseline.model_telemetry.providers:
            blockers.append(f"{row.case_id}: direct/raw baseline used fake provider.")
    paper_claimable = (
        bool(attempted_rows)
        and paper_claimable_cases == len(attempted_rows)
        and not failure_cases
        and not not_attempted_cases
        and not blockers
    )
    return BenchmarkClaimReadinessIR(
        paper_claimable=paper_claimable,
        attempted_cases=len(attempted_rows),
        paper_claimable_cases=paper_claimable_cases,
        weak_success_cases=weak_success_cases,
        failure_cases=failure_cases,
        not_attempted_cases=not_attempted_cases,
        direct_baseline_attempted_cases=direct_baseline_attempted_cases,
        generic_agent_baseline_attempted_cases=generic_agent_baseline_attempted_cases,
        prism_ablation_attempted_cases=prism_ablation_attempted_cases,
        blockers=blockers,
    )


def _gate_at_least(actual: str, minimum: str) -> bool:
    try:
        return GATE_ORDER.index(actual) >= GATE_ORDER.index(minimum)
    except ValueError:
        return False


def _unique_strings(values: Iterable[object]) -> list[str]:
    return sorted({str(value) for value in values if isinstance(value, str) and value})


def _sum_usage(payloads: Iterable[Mapping[str, Any]], key: str) -> int | None:
    values: list[int] = []
    for payload in payloads:
        usage = payload.get("usage")
        if not isinstance(usage, Mapping):
            continue
        value = usage.get(key)
        if isinstance(value, int):
            values.append(value)
    if not values:
        return None
    return sum(values)


def _list_display(values: list[str]) -> str:
    if not values:
        return "`none`"
    return ", ".join(f"`{value}`" for value in values)


def _int_display(value: int | None) -> str:
    return "n/a" if value is None else str(value)


def _path_display(value: str | None, *, root: str | None = None) -> str:
    if not value:
        return "none"
    if root:
        try:
            return Path(value).relative_to(Path(root)).as_posix()
        except ValueError:
            pass
    return value


def _note_display(value: str) -> str:
    if not value:
        return "`none`"
    normalized = " ".join(value.split())
    if len(normalized) <= 320:
        return normalized
    return normalized[:317] + "..."


def _generic_agent_status_display(
    baselines: list[GenericAgentBaselineOutcomeIR],
) -> str:
    if not baselines:
        return "`none`"
    return ", ".join(f"`{item.baseline}:{item.status}`" for item in baselines)


def _generic_agent_reports_display(row: SuccessMatrixRowIR, *, root: str | None) -> str:
    if not row.generic_agent_baselines:
        return "`none`"
    return ", ".join(
        f"`{item.baseline}={_path_display(item.report_path, root=root)}`"
        for item in row.generic_agent_baselines
    )


def _prism_ablation_status_display(
    ablations: list[PrismAblationOutcomeIR],
) -> str:
    if not ablations:
        return "`none`"
    return ", ".join(f"`{item.ablation}:{item.status}`" for item in ablations)


def _prism_ablation_reports_display(row: SuccessMatrixRowIR, *, root: str | None) -> str:
    if not row.prism_ablations:
        return "`none`"
    return ", ".join(
        f"`{item.ablation}={_path_display(item.report_path, root=root)}`"
        for item in row.prism_ablations
    )


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"


def _short_hash(value: str | None) -> str:
    if not value:
        return "none"
    return value[:12]


def _baseline_outcome(result: BaselineResultIR) -> MatrixOutcomeIR:
    return MatrixOutcomeIR(
        status=result.status,
        max_gate=result.max_gate,
        evidence_confidence=result.evidence_confidence,
        run_id=result.run_id,
        report_path=result.report_path,
        model_telemetry=ModelTelemetrySummaryIR(
            call_count=result.model_call_count,
            providers=result.model_providers,
            models=result.models,
            prompt_profile_versions=result.prompt_profile_versions,
            schema_names=result.schema_names,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            total_tokens=result.total_tokens,
            cached_tokens=result.cached_tokens,
            cache_creation_input_tokens=result.cache_creation_input_tokens,
            cache_read_input_tokens=result.cache_read_input_tokens,
            reasoning_tokens=result.reasoning_tokens,
            request_ids_observed=result.request_ids_observed,
        ),
        notes=result.notes,
    )


def _generic_agent_outcome(
    result: GenericAgentBaselineResultIR,
) -> GenericAgentBaselineOutcomeIR:
    return GenericAgentBaselineOutcomeIR(
        baseline=result.baseline,
        status=result.status,
        run_id=result.run_id,
        report_path=result.report_path,
        command_configured=result.command_configured,
        command_executable=result.command_executable,
        command_hash=result.command_hash,
        prompt_path=result.prompt_path,
        stdout_path=result.stdout_path,
        stderr_path=result.stderr_path,
        output_dir=result.output_dir,
        runtime_seconds=result.runtime_seconds,
        exit_code=result.exit_code,
        timed_out=result.timed_out,
        notes=result.notes,
    )


def _prism_ablation_outcome(
    result: PrismAblationResultIR,
) -> PrismAblationOutcomeIR:
    return PrismAblationOutcomeIR(
        ablation=result.ablation,
        status=result.status,
        max_gate=result.max_gate,
        evidence_confidence=result.evidence_confidence,
        run_id=result.run_id,
        report_path=result.report_path,
        report_html_path=result.report_html_path,
        usage_summary_path=result.usage_summary_path,
        run_package_manifest_path=result.run_package_manifest_path,
        runtime_seconds=result.runtime_seconds,
        runtime_display=result.runtime_display,
        model_telemetry=ModelTelemetrySummaryIR(
            call_count=result.model_call_count,
            providers=result.model_providers,
            models=result.models,
            prompt_profile_versions=result.prompt_profile_versions,
            schema_names=result.schema_names,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            total_tokens=result.total_tokens,
            cached_tokens=result.cached_tokens,
            cache_creation_input_tokens=result.cache_creation_input_tokens,
            cache_read_input_tokens=result.cache_read_input_tokens,
            reasoning_tokens=result.reasoning_tokens,
            request_ids_observed=result.request_ids_observed,
        ),
        notes=result.notes,
    )


def _prism_outcome(
    prism_run: Mapping[str, Any],
    episode: Mapping[str, Any],
    *,
    model_telemetry: ModelTelemetrySummaryIR | None = None,
) -> MatrixOutcomeIR:
    evidence_items = [
        evidence
        for candidate in episode.get("candidates", [])
        if isinstance(candidate, dict)
        for evidence in candidate.get("evidence", [])
        if isinstance(evidence, dict)
    ]
    confidence = _evidence_confidence(evidence_items)
    verdict = prism_run.get("verdict")
    if verdict == "pass":
        status: MatrixStatus = "success" if confidence == "paper-claimable" else "weak_success"
    elif verdict == "fail":
        status = "failure"
    else:
        status = "not_attempted"
    notes = "Fake-only evidence is not paper-claimable." if confidence == "fake-only" else ""
    return MatrixOutcomeIR(
        status=status,
        max_gate=_max_gate(evidence_items),
        evidence_confidence=confidence,
        run_id=str(prism_run.get("run_id")) if prism_run.get("run_id") else None,
        report_path=str(prism_run.get("report_path")) if prism_run.get("report_path") else None,
        model_telemetry=model_telemetry or ModelTelemetrySummaryIR(),
        notes=notes,
    )


def _evidence_confidence(evidence_items: list[dict[str, Any]]) -> EvidenceConfidence:
    return evidence_confidence_from_statuses(item.get("status") for item in evidence_items)


def _max_gate(evidence_items: list[dict[str, Any]]) -> str:
    gates = [
        str(item.get("gate_level", "none"))
        for item in evidence_items
        if item.get("status") not in {"skipped", "stale"}
    ]
    return max(
        gates or ["none"], key=lambda gate: GATE_ORDER.index(gate) if gate in GATE_ORDER else 0
    )


def _comparison_classes(row: SuccessMatrixRowIR) -> list[str]:
    classes: list[str] = []
    prism_succeeded = row.prism_result.status in {"success", "weak_success"}
    direct_succeeded = row.direct_baseline.status in {"success", "weak_success"}
    if row.prior_claim.status == "reported_success" and prism_succeeded:
        classes.append("prior_success_prism_success")
    if row.prior_claim.status == "reported_success" and row.prism_result.status == "failure":
        classes.append("prior_success_prism_failure")
    if row.prior_claim.status in {"reported_failure", "mixed"} and prism_succeeded:
        classes.append("prior_failure_prism_success")
    if (
        row.prior_claim.status in {"reported_failure", "mixed"}
        and row.prism_result.status == "failure"
    ):
        classes.append("prior_failure_prism_failure")
    if row.direct_baseline.status == "failure" and prism_succeeded:
        classes.append("raw_failure_prism_success")
    if direct_succeeded and prism_succeeded:
        classes.append("raw_success_prism_no_gain")
    return classes


def _failure_owner(episode: Mapping[str, Any]) -> FailureOwnerIR:
    for candidate in episode.get("candidates", []):
        if not isinstance(candidate, dict):
            continue
        failures = candidate.get("failures", [])
        if failures and isinstance(failures[0], dict):
            stage = str(failures[0].get("blamed_stage", "tool_flow"))
            if stage not in {
                "program_analysis",
                "microarchitecture_plan",
                "rtl_generation",
                "verification_plan",
                "tool_flow",
                "oracle",
                "contract",
                "none",
            }:
                stage = "tool_flow"
            reason = str(failures[0].get("failure_id")) if failures[0].get("failure_id") else None
            return FailureOwnerIR(stage=cast(FailureStage, stage), reason=reason)
    return FailureOwnerIR()
