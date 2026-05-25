from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel, sha256_file
from prism_rtl.ir.episode import CandidateEpisodeIR
from prism_rtl.ir.evidence import ToolRunEvidenceIR
from prism_rtl.reports.markdown import GATE_ORDER

CheckKind = Literal["required_file", "artifact", "evidence_input", "evidence_output"]
CheckStatus = Literal["ok", "missing", "hash_mismatch", "not_checked"]

REQUIRED_RUN_FILES = (
    "episode.json",
    "artifacts.json",
    "state.json",
    "report.md",
    "report.html",
    "telemetry.jsonl",
)


class RunArtifactCheckIR(PrismBaseModel):
    kind: CheckKind
    status: CheckStatus
    path: str
    resolved_path: str | None = None
    expected_sha256: str | None = None
    actual_sha256: str | None = None
    source: str


class RunAuditIR(PrismBaseModel):
    run_dir: str
    run_id: str | None = None
    ok: bool
    required_files: list[RunArtifactCheckIR] = Field(default_factory=list)
    artifact_checks: list[RunArtifactCheckIR] = Field(default_factory=list)
    evidence_checks: list[RunArtifactCheckIR] = Field(default_factory=list)
    schema_errors: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    candidates: int = Field(default=0, ge=0)
    evidence_items: int = Field(default=0, ge=0)
    max_gate: str = "none"
    evidence_statuses: dict[str, int] = Field(default_factory=dict)
    paper_claimable_evidence: int = Field(default=0, ge=0)
    artifact_hashes_checked: int = Field(default=0, ge=0)
    evidence_hashes_checked: int = Field(default=0, ge=0)


def audit_run_directory(run_dir: str | Path) -> RunAuditIR:
    root = Path(run_dir)
    required_checks = [_required_file_check(root, name) for name in REQUIRED_RUN_FILES]
    blockers = [
        f"missing required run file: {check.path}"
        for check in required_checks
        if check.status == "missing"
    ]
    schema_errors: list[str] = []
    run_id: str | None = None
    candidates: list[CandidateEpisodeIR] = []

    episode_payload = _read_json(root / "episode.json", schema_errors)
    if isinstance(episode_payload, Mapping):
        run_id = _string_or_none(episode_payload.get("run_id"))
        raw_candidates = episode_payload.get("candidates", [])
        if isinstance(raw_candidates, list):
            for index, raw_candidate in enumerate(raw_candidates):
                try:
                    candidates.append(CandidateEpisodeIR.model_validate(raw_candidate))
                except Exception as exc:
                    schema_errors.append(f"episode.json candidates[{index}]: {exc}")
        else:
            schema_errors.append("episode.json candidates: expected list")

    artifacts_payload = _read_json(root / "artifacts.json", schema_errors)
    if isinstance(artifacts_payload, Mapping) and run_id is None:
        run_id = _string_or_none(artifacts_payload.get("run_id"))

    artifact_checks = [
        _hash_check(
            root=root,
            run_id=run_id,
            kind="artifact",
            source=source,
            path=path,
            expected_sha256=expected_sha256,
        )
        for source, path, expected_sha256 in _artifact_hash_entries(artifacts_payload)
    ]
    evidence = [item for candidate in candidates for item in candidate.evidence]
    evidence_checks = [
        _hash_check(
            root=root,
            run_id=run_id,
            kind=kind,
            source=source,
            path=path,
            expected_sha256=expected_sha256,
        )
        for kind, source, path, expected_sha256 in _evidence_hash_entries(evidence)
    ]

    blockers.extend(_check_blockers("artifact", artifact_checks))
    blockers.extend(_check_blockers("evidence", evidence_checks))
    blockers.extend(f"schema validation failed: {error}" for error in schema_errors)

    artifact_hashes_checked = sum(1 for check in artifact_checks if check.status == "ok")
    evidence_hashes_checked = sum(1 for check in evidence_checks if check.status == "ok")
    evidence_statuses = Counter(item.status for item in evidence)
    max_gate = _max_gate(
        item.gate_level for item in evidence if item.status not in {"skipped", "stale"}
    )
    ok = not blockers
    return RunAuditIR(
        run_dir=root.as_posix(),
        run_id=run_id,
        ok=ok,
        required_files=required_checks,
        artifact_checks=artifact_checks,
        evidence_checks=evidence_checks,
        schema_errors=schema_errors,
        blockers=blockers,
        candidates=len(candidates),
        evidence_items=len(evidence),
        max_gate=max_gate,
        evidence_statuses=dict(sorted(evidence_statuses.items())),
        paper_claimable_evidence=sum(1 for item in evidence if item.status == "paper-claimable"),
        artifact_hashes_checked=artifact_hashes_checked,
        evidence_hashes_checked=evidence_hashes_checked,
    )


def _read_json(path: Path, schema_errors: list[str]) -> object:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        schema_errors.append(f"{path.name}: invalid JSON at line {exc.lineno}: {exc.msg}")
        return None


def _required_file_check(root: Path, name: str) -> RunArtifactCheckIR:
    path = root / name
    status: CheckStatus = "ok" if path.exists() else "missing"
    return RunArtifactCheckIR(
        kind="required_file",
        status=status,
        path=name,
        resolved_path=path.as_posix() if path.exists() else None,
        source="run_directory",
    )


def _artifact_hash_entries(payload: object) -> list[tuple[str, str, str]]:
    if not isinstance(payload, Mapping):
        return []
    artifacts = payload.get("artifacts", [])
    if not isinstance(artifacts, list):
        return []
    entries: list[tuple[str, str, str]] = []
    for artifact_index, artifact in enumerate(artifacts):
        entries.extend(_artifact_entries_from_value(artifact, f"artifacts[{artifact_index}]"))
    return entries


def _artifact_entries_from_value(value: object, source: str) -> list[tuple[str, str, str]]:
    if isinstance(value, Mapping):
        path = value.get("path")
        sha256 = value.get("sha256")
        entries: list[tuple[str, str, str]] = []
        if isinstance(path, str) and isinstance(sha256, str):
            entries.append((source, path, sha256))
        for key in ("files", "testbenches", "assertions"):
            child = value.get(key)
            if isinstance(child, list):
                for index, item in enumerate(child):
                    entries.extend(_artifact_entries_from_value(item, f"{source}.{key}[{index}]"))
        return entries
    return []


def _evidence_hash_entries(
    evidence: Iterable[ToolRunEvidenceIR],
) -> list[tuple[CheckKind, str, str, str]]:
    entries: list[tuple[CheckKind, str, str, str]] = []
    for evidence_index, item in enumerate(evidence):
        source = f"evidence[{evidence_index}]:{item.candidate_id}:{item.gate_level}"
        for path, digest in sorted(item.input_artifact_hashes.items()):
            entries.append(("evidence_input", source, path, digest))
        for path, digest in sorted(item.output_artifact_hashes.items()):
            entries.append(("evidence_output", source, path, digest))
    return entries


def _hash_check(
    *,
    root: Path,
    run_id: str | None,
    kind: CheckKind,
    source: str,
    path: str,
    expected_sha256: str,
) -> RunArtifactCheckIR:
    resolved = _resolve_recorded_path(path, root, run_id)
    if not resolved.exists():
        return RunArtifactCheckIR(
            kind=kind,
            status="missing",
            path=path,
            resolved_path=resolved.as_posix(),
            expected_sha256=expected_sha256,
            source=source,
        )
    actual = sha256_file(resolved)
    status: CheckStatus = "ok" if actual == expected_sha256 else "hash_mismatch"
    return RunArtifactCheckIR(
        kind=kind,
        status=status,
        path=path,
        resolved_path=resolved.as_posix(),
        expected_sha256=expected_sha256,
        actual_sha256=actual,
        source=source,
    )


def _resolve_recorded_path(path: str, root: Path, run_id: str | None) -> Path:
    recorded = Path(path)
    if recorded.exists():
        return recorded
    if not recorded.is_absolute():
        return root / recorded
    if run_id is not None:
        parts = recorded.parts
        if run_id in parts:
            index = parts.index(run_id)
            suffix = Path(*parts[index + 1 :])
            return root / suffix
    return recorded


def _check_blockers(scope: str, checks: Iterable[RunArtifactCheckIR]) -> list[str]:
    blockers: list[str] = []
    for check in checks:
        if check.status == "missing":
            blockers.append(f"{scope} file missing: {check.path}")
        elif check.status == "hash_mismatch":
            blockers.append(f"{scope} hash mismatch: {check.path}")
    return blockers


def _max_gate(gates: Iterable[str]) -> str:
    gate_list = list(gates)
    return max(
        gate_list or ["none"],
        key=lambda gate: GATE_ORDER.index(gate) if gate in GATE_ORDER else 0,
    )


def _string_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None
