from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, cast

from pydantic import Field

from prism_rtl.experiments.baselines import BaselineResultIR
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


class MatrixOutcomeIR(PrismBaseModel):
    status: MatrixStatus = "not_attempted"
    max_gate: str = "none"
    evidence_confidence: EvidenceConfidence = "none"
    run_id: str | None = None
    report_path: str | None = None
    notes: str = ""


class FailureOwnerIR(PrismBaseModel):
    stage: FailureStage = "none"
    reason: str | None = None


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
    prism_result: MatrixOutcomeIR = Field(default_factory=MatrixOutcomeIR)
    comparison_class: list[str] = Field(default_factory=list)
    failure_owner: FailureOwnerIR = Field(default_factory=FailureOwnerIR)


class BenchmarkReportIR(PrismBaseModel):
    manifest_id: str
    run_id: str
    rows: list[SuccessMatrixRowIR]
    split_manifest_path: str | None = None
    selected_split: BenchmarkSplitName | None = None
    attempted_cases: int = Field(default=0, ge=0)
    skipped_cases: int = Field(default=0, ge=0)


def success_matrix_row(
    *,
    task_path: str,
    task: ProgramTaskIR,
    direct_baseline: BaselineResultIR,
    prism_run: Mapping[str, Any],
    episode: Mapping[str, Any],
    prior: Mapping[str, Any] | None = None,
    split: BenchmarkSplitName | None = None,
    memory_writes_allowed: bool | None = None,
    selection_reason: str | None = None,
) -> SuccessMatrixRowIR:
    prior_payload = prior or {}
    row = SuccessMatrixRowIR(
        case_id=task.task_id,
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
        prism_result=_prism_outcome(prism_run, episode),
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
            "PRISM result | Max gate | Classes |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in report.rows:
        classes = ", ".join(row.comparison_class) or "none"
        split = row.split or "unsplit"
        memory_writes = _memory_write_display(row.memory_writes_allowed)
        lines.append(
            f"| `{row.case_id}` | `{split}` | `{memory_writes}` | `{row.prior_claim.status}` | "
            f"`{row.direct_baseline.status}` | `{row.prism_result.status}` | "
            f"`{row.prism_result.max_gate}` | {classes} |"
        )
    lines.extend(
        [
            "",
            "## Evidence Scope",
            "",
            "Rows marked `weak_success` are not paper-claimable. They indicate "
            "fake-only or otherwise weak evidence that is useful for harness plumbing, "
            "but real claims require provider/model telemetry and verifier-backed EDA evidence.",
            "",
        ]
    )
    return "\n".join(lines)


def _memory_write_display(value: bool | None) -> str:
    if value is None:
        return "n/a"
    return "yes" if value else "no"


def _baseline_outcome(result: BaselineResultIR) -> MatrixOutcomeIR:
    return MatrixOutcomeIR(
        status=result.status,
        max_gate=result.max_gate,
        evidence_confidence=result.evidence_confidence,
        notes=result.notes,
    )


def _prism_outcome(prism_run: Mapping[str, Any], episode: Mapping[str, Any]) -> MatrixOutcomeIR:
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
        notes=notes,
    )


def _evidence_confidence(evidence_items: list[dict[str, Any]]) -> EvidenceConfidence:
    statuses = {item.get("status") for item in evidence_items}
    if not statuses:
        return "none"
    if "fake-only" in statuses:
        return "fake-only"
    if statuses == {"paper-claimable"}:
        return "paper-claimable"
    return "weak"


def _max_gate(evidence_items: list[dict[str, Any]]) -> str:
    gates = [str(item.get("gate_level", "none")) for item in evidence_items]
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
