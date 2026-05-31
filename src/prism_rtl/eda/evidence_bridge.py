from __future__ import annotations

from typing import Literal

from pydantic import Field

from prism_rtl.eda.failure_normalizer import FailureNormalizer
from prism_rtl.eda.probes import EdaProbeResultIR
from prism_rtl.ir.base import PrismBaseModel, stable_json_hash
from prism_rtl.ir.eda import (
    EdaParsedReportIR,
    EdaReportVerdict,
    EdaToolFamily,
    EdaTrajectoryIR,
    ShellCommandIR,
)
from prism_rtl.ir.evidence import (
    EvidenceStatus,
    EvidenceVerdict,
    FailureCardIR,
    GateLevel,
    ToolRunEvidenceIR,
)
from prism_rtl.ir.runboard import RunBoardIR

ToolFlow = Literal["fake", "commercial", "open"]
MetricValue = int | float | str


class EdaEvidenceBundleIR(PrismBaseModel):
    evidence: ToolRunEvidenceIR
    parsed_reports: list[EdaParsedReportIR] = Field(default_factory=list)
    failures: list[FailureCardIR] = Field(default_factory=list)


def evidence_bundle_from_probe_result(
    probe: EdaProbeResultIR,
    *,
    run_id: str,
    candidate_id: str | None = None,
    tool_flow: ToolFlow = "commercial",
    contract_hash: str = "",
    tool_config_hash: str = "",
    environment_fingerprint: dict[str, str] | None = None,
    runboard: RunBoardIR | None = None,
) -> EdaEvidenceBundleIR:
    trajectory = trajectory_from_probe_result(probe, run_id=run_id)
    artifact_hashes = {**probe.input_artifact_hashes, **probe.output_artifact_hashes}
    return evidence_bundle_from_trajectory(
        trajectory,
        candidate_id=candidate_id or probe.phase,
        tool_flow=tool_flow,
        parsed_reports=probe.parsed_reports,
        artifact_hashes=artifact_hashes,
        contract_hash=contract_hash,
        tool_config_hash=tool_config_hash,
        environment_fingerprint=environment_fingerprint,
        runboard=runboard,
    )


def trajectory_from_probe_result(probe: EdaProbeResultIR, *, run_id: str) -> EdaTrajectoryIR:
    command = [probe.tool_name, "probe", probe.phase]
    final_command = probe.commands[-1] if probe.commands else None
    trajectory_hash = stable_json_hash({"probe_id": probe.probe_id, "run_id": run_id})
    return EdaTrajectoryIR(
        trajectory_id=f"eda-{trajectory_hash[:12]}",
        run_id=run_id,
        tool_family=_probe_tool_family(probe.tool_name),
        shell_command=ShellCommandIR(
            command_id=probe.probe_id,
            command=command,
            cwd=probe.work_dir,
            reason=f"{probe.phase} probe",
            timeout_seconds=1,
            return_code=final_command.return_code if final_command is not None else None,
            stdout_bytes=len(final_command.stdout_excerpt) if final_command is not None else 0,
            stderr_bytes=len(final_command.stderr_excerpt) if final_command is not None else 0,
            output_artifacts=list(probe.output_artifact_hashes),
        ),
        input_artifacts=list(probe.input_artifact_hashes),
        output_artifacts=list(probe.output_artifact_hashes),
        parsed_report_ids=[report.report_id for report in probe.parsed_reports],
        metrics={
            "probe_status": probe.status,
            "probe_execute": "true" if probe.execute else "false",
            "probe_available": "true" if probe.available else "false",
            "probe_command_count": len(probe.commands),
        },
        verdict=_probe_verdict(probe.status),
        failure_hint="; ".join(probe.notes) if probe.status in {"fail", "skipped"} else None,
        replayable=probe.manifest_path is not None,
    )


def evidence_bundle_from_trajectory(
    trajectory: EdaTrajectoryIR,
    *,
    candidate_id: str,
    tool_flow: ToolFlow,
    parsed_reports: list[EdaParsedReportIR] | None = None,
    artifact_hashes: dict[str, str] | None = None,
    contract_hash: str = "",
    tool_config_hash: str = "",
    environment_fingerprint: dict[str, str] | None = None,
    status: EvidenceStatus | None = None,
    runboard: RunBoardIR | None = None,
) -> EdaEvidenceBundleIR:
    reports = parsed_reports or []
    evidence = evidence_from_trajectory(
        trajectory,
        candidate_id=candidate_id,
        tool_flow=tool_flow,
        parsed_reports=reports,
        artifact_hashes=artifact_hashes,
        contract_hash=contract_hash,
        tool_config_hash=tool_config_hash,
        environment_fingerprint=environment_fingerprint,
        status=status,
    )
    failures = [FailureNormalizer().normalize(evidence)] if evidence.verdict == "fail" else []
    bundle = EdaEvidenceBundleIR(evidence=evidence, parsed_reports=reports, failures=failures)
    if runboard is not None:
        runboard.record_evidence(evidence)
        for failure in failures:
            runboard.record_failure(failure)
    return bundle


def evidence_from_trajectory(
    trajectory: EdaTrajectoryIR,
    *,
    candidate_id: str,
    tool_flow: ToolFlow,
    parsed_reports: list[EdaParsedReportIR] | None = None,
    artifact_hashes: dict[str, str] | None = None,
    contract_hash: str = "",
    tool_config_hash: str = "",
    environment_fingerprint: dict[str, str] | None = None,
    status: EvidenceStatus | None = None,
) -> ToolRunEvidenceIR:
    reports = parsed_reports or []
    metrics = _metrics_from_trajectory(trajectory, reports)
    verdict = _evidence_verdict(trajectory.verdict, reports)
    failure_summary = _failure_summary(trajectory, reports)
    tool_name = _tool_name(trajectory)
    gate_level = _gate_level(trajectory.tool_family, reports, tool_name)
    input_hashes = _artifact_hash_subset(trajectory.input_artifacts, artifact_hashes or {})
    output_hashes = _artifact_hash_subset(trajectory.output_artifacts, artifact_hashes or {})
    return ToolRunEvidenceIR(
        run_id=trajectory.run_id,
        candidate_id=candidate_id,
        tool_flow=tool_flow,
        tool_name=tool_name,
        gate_level=gate_level,
        command=trajectory.shell_command.command,
        cwd=trajectory.shell_command.cwd,
        redacted_env={},
        timeout_seconds=trajectory.shell_command.timeout_seconds,
        return_code=trajectory.shell_command.return_code,
        verdict=verdict,
        status=status or _default_status(tool_flow, verdict),
        contract_hash=contract_hash,
        tool_config_hash=tool_config_hash,
        environment_fingerprint=environment_fingerprint or {},
        input_artifact_hashes=input_hashes,
        output_artifact_hashes=output_hashes,
        metrics=metrics,
        log_digest=_log_digest(trajectory, reports, verdict, failure_summary),
        failure_summary=failure_summary,
    )


def _metrics_from_trajectory(
    trajectory: EdaTrajectoryIR,
    reports: list[EdaParsedReportIR],
) -> dict[str, MetricValue]:
    metrics: dict[str, MetricValue] = dict(trajectory.metrics)
    for report in reports:
        metrics.update(report.metrics)
    metrics["parsed_report_count"] = len(reports)
    if reports:
        metrics["first_parsed_report_id"] = reports[0].report_id
    if trajectory.parsed_report_ids:
        metrics["trajectory_parsed_report_count"] = len(trajectory.parsed_report_ids)
    return metrics


def _evidence_verdict(
    trajectory_verdict: EdaReportVerdict,
    reports: list[EdaParsedReportIR],
) -> EvidenceVerdict:
    report_verdicts = [report.verdict for report in reports]
    if trajectory_verdict == "fail" or "fail" in report_verdicts:
        return "fail"
    if trajectory_verdict == "skip" or "skip" in report_verdicts:
        return "skip"
    if trajectory_verdict == "pass" or "pass" in report_verdicts:
        return "pass"
    return "unknown"


def _failure_summary(
    trajectory: EdaTrajectoryIR,
    reports: list[EdaParsedReportIR],
) -> str | None:
    if trajectory.failure_hint:
        return trajectory.failure_hint
    for report in reports:
        if report.failure_hint:
            return report.failure_hint
    return None


def _default_status(tool_flow: ToolFlow, verdict: EvidenceVerdict) -> EvidenceStatus:
    if verdict == "skip":
        return "skipped"
    if tool_flow == "fake":
        return "fake-only"
    return "current"


def _tool_name(trajectory: EdaTrajectoryIR) -> str:
    command = trajectory.shell_command.command
    if command:
        return command[0].rsplit("/", maxsplit=1)[-1]
    if trajectory.tool_family == "design_compiler":
        return "dc_shell"
    if trajectory.tool_family == "formality":
        return "fm_shell"
    if trajectory.tool_family == "primetime":
        return "pt_shell"
    if trajectory.tool_family == "memory_compiler":
        return "memory_compiler"
    return trajectory.tool_family


def _gate_level(
    tool_family: EdaToolFamily,
    reports: list[EdaParsedReportIR],
    tool_name: str,
) -> GateLevel:
    if any(report.report_kind == "compile_log" for report in reports):
        return "compile"
    if any(report.report_kind == "simulation_log" for report in reports):
        return "sim_gold"
    if tool_family == "vcs":
        return "sim_gold"
    if tool_family == "design_compiler":
        return "synth"
    if tool_family == "formality":
        return "equiv"
    if tool_family == "primetime":
        return "timing"
    if tool_family == "memory_compiler":
        return "synth"
    if tool_name in {"iverilog", "verilator"}:
        return "compile"
    if tool_name == "vvp":
        return "sim_gold"
    if tool_name == "yosys":
        return "synth"
    return "parse"


def _artifact_hash_subset(paths: list[str], artifact_hashes: dict[str, str]) -> dict[str, str]:
    return {path: artifact_hashes[path] for path in paths if path in artifact_hashes}


def _probe_tool_family(tool_name: str) -> EdaToolFamily:
    if tool_name == "vcs":
        return "vcs"
    if tool_name == "dc_shell":
        return "design_compiler"
    if tool_name == "fm_shell":
        return "formality"
    if tool_name == "pt_shell":
        return "primetime"
    return "unknown"


def _probe_verdict(status: str) -> EdaReportVerdict:
    if status == "pass":
        return "pass"
    if status == "fail":
        return "fail"
    if status == "skipped":
        return "skip"
    return "unknown"


def _log_digest(
    trajectory: EdaTrajectoryIR,
    reports: list[EdaParsedReportIR],
    verdict: EvidenceVerdict,
    failure_summary: str | None,
) -> str:
    return stable_json_hash(
        {
            "trajectory_id": trajectory.trajectory_id,
            "tool_family": trajectory.tool_family,
            "command": trajectory.shell_command.command,
            "return_code": trajectory.shell_command.return_code,
            "report_ids": [report.report_id for report in reports],
            "report_hashes": [report.content_hash for report in reports],
            "verdict": verdict,
            "failure_summary": failure_summary,
        }
    )
