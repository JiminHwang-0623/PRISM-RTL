from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol

from prism_rtl.ir.base import sha256_file, stable_json_hash
from prism_rtl.ir.package import RunPackageManifestIR

RTL_SUFFIXES = {".sv", ".svh", ".v", ".vh"}
SCRIPT_SUFFIXES = {".tcl", ".sh", ".mk"}
REPORT_SUFFIXES = {".json", ".log", ".rpt", ".txt", ".out"}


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
