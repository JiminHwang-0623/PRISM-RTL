from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Protocol

from prism_rtl.ir.base import sha256_file, stable_json_hash
from prism_rtl.ir.episode import CandidateEpisodeIR
from prism_rtl.ir.evidence import ToolRunEvidenceIR
from prism_rtl.ir.package import RunPackageManifestIR
from prism_rtl.reports.markdown import GATE_ORDER

RTL_SUFFIXES = {".sv", ".svh", ".v", ".vh"}
SCRIPT_SUFFIXES = {".tcl", ".sh", ".mk"}
REPORT_SUFFIXES = {".html", ".json", ".log", ".md", ".rpt", ".txt", ".out"}
TOP_LEVEL_IR_SNAPSHOTS = (
    "episode.json",
    "artifacts.json",
    "work_orders.json",
    "work_order_agent_contexts.json",
    "state.json",
)
TOP_LEVEL_REPORTS = ("report.md", "report.html")
TOP_LEVEL_TELEMETRY = ("telemetry.jsonl",)
TOP_LEVEL_SUMMARIES = ("usage_summary.json",)


class ProbeParsedReportLike(Protocol):
    @property
    def report_id(self) -> str: ...

    @property
    def source_path(self) -> str | None: ...


class ProbeResultLike(Protocol):
    @property
    def probe_id(self) -> str: ...

    @property
    def work_dir(self) -> str: ...

    @property
    def manifest_path(self) -> str | None: ...

    @property
    def input_artifact_hashes(self) -> Mapping[str, str]: ...

    @property
    def output_artifact_hashes(self) -> Mapping[str, str]: ...

    @property
    def parsed_reports(self) -> Sequence[ProbeParsedReportLike]: ...


def build_probe_run_package_manifest(probe_result: ProbeResultLike) -> RunPackageManifestIR:
    """Promote an EDA probe result into a reproducible RunPackage manifest."""

    root = Path(probe_result.work_dir)
    artifact_hashes = _relative_artifact_hashes(
        root=root,
        artifact_hashes={
            **probe_result.input_artifact_hashes,
            **probe_result.output_artifact_hashes,
        },
    )

    if probe_result.manifest_path is not None:
        manifest_path = Path(probe_result.manifest_path)
        manifest_relative_path = _relative_to_root(root, probe_result.manifest_path)
        if manifest_path.exists():
            artifact_hashes[manifest_relative_path] = sha256_file(manifest_path)

    rtl_files, script_files, report_files = _classify_artifacts(artifact_hashes)

    for parsed_report in probe_result.parsed_reports:
        if parsed_report.source_path is not None:
            report_files.append(_relative_to_root(root, parsed_report.source_path))

    return RunPackageManifestIR(
        run_id=probe_result.probe_id,
        runboard_hash=stable_json_hash(
            {
                "probe_id": probe_result.probe_id,
                "input_artifact_hashes": probe_result.input_artifact_hashes,
                "output_artifact_hashes": probe_result.output_artifact_hashes,
                "parsed_report_ids": [
                    parsed_report.report_id for parsed_report in probe_result.parsed_reports
                ],
            }
        ),
        root=root.as_posix(),
        rtl_files=rtl_files,
        script_files=script_files,
        report_files=sorted(set(report_files)),
        artifact_hashes=artifact_hashes,
        evidence_ids=[parsed_report.report_id for parsed_report in probe_result.parsed_reports],
    )


def build_run_package_manifest(
    *,
    run_id: str,
    run_root: Path,
    runboard_hash: str,
    episodes: Sequence[CandidateEpisodeIR],
) -> RunPackageManifestIR:
    """Build a reproducible manifest for a completed PRISM run directory."""

    artifact_hashes: dict[str, str] = {}
    rtl_files: set[str] = set()
    testbench_files: set[str] = set()
    script_files: set[str] = set()
    report_files: set[str] = set()
    ir_snapshot_files: set[str] = set()
    telemetry_files: set[str] = set()
    summary_files: set[str] = set()

    for path in TOP_LEVEL_IR_SNAPSHOTS:
        _add_existing_file(
            root=run_root,
            relative_path=path,
            artifact_hashes=artifact_hashes,
            target=ir_snapshot_files,
        )
    for path in TOP_LEVEL_REPORTS:
        _add_existing_file(
            root=run_root,
            relative_path=path,
            artifact_hashes=artifact_hashes,
            target=report_files,
        )
    for path in TOP_LEVEL_TELEMETRY:
        _add_existing_file(
            root=run_root,
            relative_path=path,
            artifact_hashes=artifact_hashes,
            target=telemetry_files,
        )
    for path in TOP_LEVEL_SUMMARIES:
        _add_existing_file(
            root=run_root,
            relative_path=path,
            artifact_hashes=artifact_hashes,
            target=summary_files,
        )

    evidence_ids: list[str] = []
    failure_ids: list[str] = []
    repair_ids: list[str] = []
    evidence_items: list[ToolRunEvidenceIR] = []
    for episode in episodes:
        _add_existing_file(
            root=run_root,
            relative_path=f"candidates/{episode.candidate_id}/episode.json",
            artifact_hashes=artifact_hashes,
            target=ir_snapshot_files,
        )
        if episode.rtl is not None:
            for artifact in episode.rtl.files:
                _add_recorded_artifact(
                    root=run_root,
                    path=artifact.path,
                    recorded_hash=artifact.sha256,
                    artifact_hashes=artifact_hashes,
                    target=rtl_files,
                )
        if episode.verification_plan is not None:
            for artifact in [
                *episode.verification_plan.testbenches,
                *episode.verification_plan.assertions,
            ]:
                target = testbench_files if artifact.kind != "script" else script_files
                _add_recorded_artifact(
                    root=run_root,
                    path=artifact.path,
                    recorded_hash=artifact.sha256,
                    artifact_hashes=artifact_hashes,
                    target=target,
                )
        for index, evidence in enumerate(episode.evidence):
            evidence_ids.append(_evidence_id(evidence, index))
            evidence_items.append(evidence)
            _add_evidence_artifacts(
                root=run_root,
                evidence=evidence,
                artifact_hashes=artifact_hashes,
                script_files=script_files,
                report_files=report_files,
                rtl_files=rtl_files,
            )
        failure_ids.extend(failure.failure_id for failure in episode.failures)
        repair_ids.extend(repair.attempt_id for repair in episode.repair_attempts)

    classified_rtl, classified_scripts, classified_reports = _classify_artifacts(artifact_hashes)
    rtl_files.update(classified_rtl)
    script_files.update(classified_scripts)
    report_files.update(classified_reports)

    return RunPackageManifestIR(
        run_id=run_id,
        runboard_hash=runboard_hash,
        root=run_root.as_posix(),
        microarchitecture_candidate_ids=[episode.candidate_id for episode in episodes],
        evidence_by_gate=_count_by_gate(evidence_items),
        evidence_statuses=_count_by_status(evidence_items),
        evidence_tool_flows=sorted({item.tool_flow for item in evidence_items}),
        max_gate=_max_gate(item.gate_level for item in evidence_items if item.status != "skipped"),
        rtl_files=sorted(rtl_files),
        testbench_files=sorted(testbench_files),
        script_files=sorted(script_files),
        report_files=sorted(report_files),
        ir_snapshot_files=sorted(ir_snapshot_files),
        telemetry_files=sorted(telemetry_files),
        summary_files=sorted(summary_files),
        artifact_hashes=dict(sorted(artifact_hashes.items())),
        evidence_ids=sorted(evidence_ids),
        failure_ids=sorted(set(failure_ids)),
        repair_ids=sorted(set(repair_ids)),
    )


def _relative_artifact_hashes(
    *,
    root: Path,
    artifact_hashes: Mapping[str, str],
) -> dict[str, str]:
    return {
        _relative_to_root(root, path): digest for path, digest in sorted(artifact_hashes.items())
    }


def _classify_artifacts(
    artifact_hashes: Mapping[str, str],
) -> tuple[list[str], list[str], list[str]]:
    rtl_files: list[str] = []
    script_files: list[str] = []
    report_files: list[str] = []
    for artifact_path in sorted(artifact_hashes):
        suffix = Path(artifact_path).suffix
        if suffix in RTL_SUFFIXES:
            rtl_files.append(artifact_path)
        elif suffix in SCRIPT_SUFFIXES:
            script_files.append(artifact_path)
        elif suffix in REPORT_SUFFIXES:
            report_files.append(artifact_path)
    return rtl_files, script_files, report_files


def _relative_to_root(root: Path, path: str) -> str:
    artifact_path = Path(path)
    try:
        return artifact_path.relative_to(root).as_posix()
    except ValueError:
        return artifact_path.as_posix()


def _add_existing_file(
    *,
    root: Path,
    relative_path: str,
    artifact_hashes: dict[str, str],
    target: set[str],
) -> None:
    path = root / relative_path
    if not path.exists() or not path.is_file():
        return
    artifact_hashes[relative_path] = sha256_file(path)
    target.add(relative_path)


def _add_recorded_artifact(
    *,
    root: Path,
    path: str,
    recorded_hash: str,
    artifact_hashes: dict[str, str],
    target: set[str],
) -> None:
    relative_path = _relative_to_root(root, path)
    artifact_hashes[relative_path] = recorded_hash
    target.add(relative_path)


def _add_evidence_artifacts(
    *,
    root: Path,
    evidence: ToolRunEvidenceIR,
    artifact_hashes: dict[str, str],
    script_files: set[str],
    report_files: set[str],
    rtl_files: set[str],
) -> None:
    for path, digest in _iter_evidence_artifact_hashes(evidence):
        relative_path = _relative_to_root(root, path)
        artifact_hashes[relative_path] = digest
        suffix = Path(relative_path).suffix
        if suffix in SCRIPT_SUFFIXES:
            script_files.add(relative_path)
        elif suffix in RTL_SUFFIXES:
            rtl_files.add(relative_path)
        elif suffix in REPORT_SUFFIXES:
            report_files.add(relative_path)


def _iter_evidence_artifact_hashes(evidence: ToolRunEvidenceIR) -> Iterable[tuple[str, str]]:
    yield from evidence.input_artifact_hashes.items()
    yield from evidence.output_artifact_hashes.items()


def _evidence_id(evidence: ToolRunEvidenceIR, index: int) -> str:
    return f"{evidence.candidate_id}:{evidence.gate_level}:{evidence.tool_name}:{index}"


def _count_by_gate(evidence: Iterable[ToolRunEvidenceIR]) -> dict[str, int]:
    return dict(sorted(Counter(item.gate_level for item in evidence).items()))


def _count_by_status(evidence: Iterable[ToolRunEvidenceIR]) -> dict[str, int]:
    return dict(sorted(Counter(item.status for item in evidence).items()))


def _max_gate(gates: Iterable[str]) -> str:
    gate_list = list(gates)
    return max(
        gate_list or ["none"],
        key=lambda gate: GATE_ORDER.index(gate) if gate in GATE_ORDER else 0,
    )
