from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.eda.evidence_ledger import evidence_replay_metadata_blockers
from prism_rtl.experiments.baselines import BaselineResultIR
from prism_rtl.experiments.generic_agents import GenericAgentBaselineResultIR
from prism_rtl.experiments.reports import (
    BenchmarkClaimReadinessIR,
    BenchmarkReportIR,
    GenericAgentBaselineOutcomeIR,
    MatrixOutcomeIR,
    benchmark_claim_readiness,
)
from prism_rtl.harness.work_order_context import WorkOrderAgentContextManifestIR
from prism_rtl.ir.base import PrismBaseModel, sha256_file
from prism_rtl.ir.episode import CandidateEpisodeIR
from prism_rtl.ir.evidence import ToolRunEvidenceIR
from prism_rtl.ir.package import RunPackageManifestIR
from prism_rtl.ir.transaction import HarnessStateIR, WorkOrderIR
from prism_rtl.reports.markdown import GATE_ORDER

AuditKind = Literal["run", "benchmark"]
CheckKind = Literal[
    "required_file", "artifact", "evidence_input", "evidence_output", "linked_report"
]
CheckStatus = Literal["ok", "missing", "hash_mismatch", "not_checked"]

FORBIDDEN_TELEMETRY_KEYS = frozenset(
    {
        "api_key",
        "authorization",
        "base_url",
        "endpoint_url",
        "raw_prompt",
        "raw_response",
        "system_prompt",
        "user_prompt",
    }
)
LIKELY_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{30,}\b"),
    re.compile(r"\bsk-(?!test)[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
)

REQUIRED_RUN_FILES = (
    "episode.json",
    "artifacts.json",
    "work_orders.json",
    "work_order_agent_contexts.json",
    "state.json",
    "report.md",
    "report.html",
    "telemetry.jsonl",
    "usage_summary.json",
    "run_package_manifest.json",
)
REQUIRED_BENCHMARK_FILES = ("success_matrix.json", "report.md", "report.html")


class RunArtifactCheckIR(PrismBaseModel):
    kind: CheckKind
    status: CheckStatus
    path: str
    resolved_path: str | None = None
    expected_sha256: str | None = None
    actual_sha256: str | None = None
    source: str


class RunAuditIR(PrismBaseModel):
    audit_kind: AuditKind = "run"
    run_dir: str
    run_id: str | None = None
    ok: bool
    required_files: list[RunArtifactCheckIR] = Field(default_factory=list)
    artifact_checks: list[RunArtifactCheckIR] = Field(default_factory=list)
    evidence_checks: list[RunArtifactCheckIR] = Field(default_factory=list)
    report_checks: list[RunArtifactCheckIR] = Field(default_factory=list)
    schema_errors: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    benchmark_rows: int = Field(default=0, ge=0)
    linked_reports_checked: int = Field(default=0, ge=0)
    nested_runs_checked: int = Field(default=0, ge=0)
    candidates: int = Field(default=0, ge=0)
    evidence_items: int = Field(default=0, ge=0)
    conflicts: int = Field(default=0, ge=0)
    max_gate: str = "none"
    evidence_statuses: dict[str, int] = Field(default_factory=dict)
    paper_claimable_evidence: int = Field(default=0, ge=0)
    claim_readiness: BenchmarkClaimReadinessIR | None = None
    artifact_hashes_checked: int = Field(default=0, ge=0)
    evidence_hashes_checked: int = Field(default=0, ge=0)
    telemetry_events: int = Field(default=0, ge=0)
    work_orders: int = Field(default=0, ge=0)
    active_work_orders: int = Field(default=0, ge=0)
    completed_work_orders: int = Field(default=0, ge=0)
    agent_contexts: int = Field(default=0, ge=0)
    prompt_layout_readiness: dict[str, int] = Field(default_factory=dict)


def audit_run_directory(run_dir: str | Path) -> RunAuditIR:
    root = Path(run_dir)
    if (root / "success_matrix.json").exists():
        return _audit_benchmark_directory(root)
    return _audit_prism_run_directory(root)


def _audit_prism_run_directory(root: Path) -> RunAuditIR:
    required_checks = [_required_file_check(root, name) for name in REQUIRED_RUN_FILES]
    blockers = [
        f"missing required run file: {check.path}"
        for check in required_checks
        if check.status == "missing"
    ]
    schema_errors: list[str] = []
    run_id: str | None = None
    state_hash: str | None = None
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

    conflicts = 0
    contract_hash = ""
    state: HarnessStateIR | None = None
    state_payload = _read_json(root / "state.json", schema_errors)
    if isinstance(state_payload, Mapping):
        try:
            state = HarnessStateIR.model_validate(state_payload)
            conflicts = len(state.conflicts)
            contract_hash = state.contract_hash
            state_hash = state.state_hash
            if run_id is None:
                run_id = state.run_id
        except Exception as exc:
            schema_errors.append(f"state.json: {exc}")

    (
        work_order_count,
        active_work_order_count,
        completed_work_order_count,
        agent_context_count,
        prompt_layout_readiness,
        work_order_blockers,
    ) = _work_order_context_blockers(
        root=root,
        run_id=run_id,
        state=state,
        schema_errors=schema_errors,
    )

    telemetry_events, telemetry_blockers = _audit_telemetry_file(
        root, schema_errors, required=False
    )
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
    package_manifest = _read_run_package_manifest(root, schema_errors)
    package_checks = [
        _hash_check(
            root=root,
            run_id=run_id,
            kind="artifact",
            source=f"run_package_manifest:{source}",
            path=path,
            expected_sha256=expected_sha256,
        )
        for source, path, expected_sha256 in _package_manifest_hash_entries(package_manifest)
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
    blockers.extend(_check_blockers("run package artifact", package_checks))
    blockers.extend(_check_blockers("evidence", evidence_checks))
    blockers.extend(telemetry_blockers)
    blockers.extend(
        _run_package_manifest_blockers(
            manifest=package_manifest,
            root=root,
            run_id=run_id,
            state_hash=state_hash,
            candidates=candidates,
            evidence=evidence,
        )
    )
    blockers.extend(
        evidence_replay_metadata_blockers(
            evidence,
            expected_contract_hash=contract_hash,
            require_state_contract=True,
        )
    )
    blockers.extend(work_order_blockers)
    blockers.extend(f"schema validation failed: {error}" for error in schema_errors)

    artifact_hashes_checked = sum(1 for check in artifact_checks if check.status == "ok")
    evidence_hashes_checked = sum(1 for check in evidence_checks if check.status == "ok")
    evidence_statuses = Counter(item.status for item in evidence)
    max_gate = _max_gate(
        item.gate_level for item in evidence if item.status not in {"skipped", "stale"}
    )
    ok = not blockers
    return RunAuditIR(
        audit_kind="run",
        run_dir=root.as_posix(),
        run_id=run_id,
        ok=ok,
        required_files=required_checks,
        artifact_checks=artifact_checks + package_checks,
        evidence_checks=evidence_checks,
        schema_errors=schema_errors,
        blockers=blockers,
        candidates=len(candidates),
        evidence_items=len(evidence),
        conflicts=conflicts,
        max_gate=max_gate,
        evidence_statuses=dict(sorted(evidence_statuses.items())),
        paper_claimable_evidence=sum(1 for item in evidence if item.status == "paper-claimable"),
        artifact_hashes_checked=artifact_hashes_checked
        + sum(1 for check in package_checks if check.status == "ok"),
        evidence_hashes_checked=evidence_hashes_checked,
        telemetry_events=telemetry_events,
        work_orders=work_order_count,
        active_work_orders=active_work_order_count,
        completed_work_orders=completed_work_order_count,
        agent_contexts=agent_context_count,
        prompt_layout_readiness=dict(sorted(prompt_layout_readiness.items())),
    )


def _audit_benchmark_directory(root: Path) -> RunAuditIR:
    required_checks = [_required_file_check(root, name) for name in REQUIRED_BENCHMARK_FILES]
    blockers = [
        f"missing required benchmark file: {check.path}"
        for check in required_checks
        if check.status == "missing"
    ]
    schema_errors: list[str] = []
    matrix_payload = _read_json(root / "success_matrix.json", schema_errors)
    report: BenchmarkReportIR | None = None
    run_id: str | None = None
    if isinstance(matrix_payload, Mapping):
        run_id = _string_or_none(matrix_payload.get("run_id"))
        try:
            report = BenchmarkReportIR.model_validate(matrix_payload)
            run_id = report.run_id
        except Exception as exc:
            schema_errors.append(f"success_matrix.json: {exc}")

    report_checks: list[RunArtifactCheckIR] = []
    nested_audits: list[RunAuditIR] = []
    direct_baseline_evidence_checks: list[RunArtifactCheckIR] = []
    direct_baseline_evidence: list[ToolRunEvidenceIR] = []
    direct_baseline_telemetry_events = 0
    generic_agent_telemetry_events = 0
    claim_readiness: BenchmarkClaimReadinessIR | None = None
    if report is not None:
        claim_readiness = benchmark_claim_readiness(report.rows)
        if claim_readiness.model_dump(mode="json") != report.claim_readiness.model_dump(
            mode="json"
        ):
            blockers.append("benchmark claim readiness does not match recomputed rows.")
        if report.attempted_cases != claim_readiness.attempted_cases:
            blockers.append(
                "benchmark attempted_cases does not match recomputed attempted row count."
            )
        if report.skipped_cases != claim_readiness.not_attempted_cases:
            blockers.append(
                "benchmark skipped_cases does not match recomputed not-attempted row count."
            )
        report_checks = _benchmark_report_checks(root=root, run_id=run_id, report=report)
        blockers.extend(_check_blockers("linked report", report_checks))
        nested_audits = _nested_prism_run_audits(report_checks)
        blockers.extend(
            _benchmark_link_identity_blockers(
                report=report,
                report_checks=report_checks,
                nested_audits=nested_audits,
                schema_errors=schema_errors,
            )
        )
        (
            direct_baseline_evidence_checks,
            direct_baseline_evidence,
            direct_baseline_blockers,
            direct_baseline_telemetry_events,
        ) = _direct_baseline_evidence_audit(
            report=report,
            report_checks=report_checks,
            schema_errors=schema_errors,
        )
        blockers.extend(direct_baseline_blockers)
        generic_agent_telemetry_events, generic_agent_blockers = _generic_agent_baseline_audit(
            report=report,
            report_checks=report_checks,
            schema_errors=schema_errors,
        )
        blockers.extend(generic_agent_blockers)
        for nested in nested_audits:
            if nested.ok:
                continue
            source = _source_from_report_check(report_checks, nested.run_dir)
            blockers.extend(
                f"{source}: nested PRISM run audit failed: {blocker}" for blocker in nested.blockers
            )

    blockers.extend(f"schema validation failed: {error}" for error in schema_errors)
    evidence_statuses = Counter(
        status
        for nested in nested_audits
        for status, count in nested.evidence_statuses.items()
        for _ in range(count)
    )
    evidence_statuses.update(item.status for item in direct_baseline_evidence)
    prompt_layout_readiness = Counter(
        status
        for nested in nested_audits
        for status, count in nested.prompt_layout_readiness.items()
        for _ in range(count)
    )
    ok = not blockers
    return RunAuditIR(
        audit_kind="benchmark",
        run_dir=root.as_posix(),
        run_id=run_id,
        ok=ok,
        required_files=required_checks,
        evidence_checks=direct_baseline_evidence_checks,
        report_checks=report_checks,
        schema_errors=schema_errors,
        blockers=blockers,
        benchmark_rows=len(report.rows) if report is not None else 0,
        linked_reports_checked=sum(1 for check in report_checks if check.status == "ok"),
        nested_runs_checked=len(nested_audits),
        candidates=sum(nested.candidates for nested in nested_audits),
        evidence_items=sum(nested.evidence_items for nested in nested_audits)
        + len(direct_baseline_evidence),
        conflicts=sum(nested.conflicts for nested in nested_audits),
        max_gate=_max_gate(
            row.prism_result.max_gate
            for row in (report.rows if report is not None else [])
            if row.prism_result.status != "not_attempted"
        ),
        evidence_statuses=dict(sorted(evidence_statuses.items())),
        paper_claimable_evidence=sum(nested.paper_claimable_evidence for nested in nested_audits)
        + sum(1 for item in direct_baseline_evidence if item.status == "paper-claimable"),
        claim_readiness=claim_readiness,
        artifact_hashes_checked=sum(nested.artifact_hashes_checked for nested in nested_audits),
        evidence_hashes_checked=sum(nested.evidence_hashes_checked for nested in nested_audits)
        + sum(1 for check in direct_baseline_evidence_checks if check.status == "ok"),
        telemetry_events=sum(nested.telemetry_events for nested in nested_audits)
        + direct_baseline_telemetry_events
        + generic_agent_telemetry_events,
        work_orders=sum(nested.work_orders for nested in nested_audits),
        active_work_orders=sum(nested.active_work_orders for nested in nested_audits),
        completed_work_orders=sum(nested.completed_work_orders for nested in nested_audits),
        agent_contexts=sum(nested.agent_contexts for nested in nested_audits),
        prompt_layout_readiness=dict(sorted(prompt_layout_readiness.items())),
    )


def _read_json(path: Path, schema_errors: list[str]) -> object:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        schema_errors.append(f"{path.name}: invalid JSON at line {exc.lineno}: {exc.msg}")
        return None


def _audit_telemetry_file(
    root: Path, schema_errors: list[str], *, required: bool
) -> tuple[int, list[str]]:
    telemetry_path = root / "telemetry.jsonl"
    if not telemetry_path.exists():
        if required:
            return 0, ["telemetry.jsonl missing"]
        return 0, []

    blockers: list[str] = []
    event_count = 0
    for line_number, line in enumerate(
        telemetry_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            schema_errors.append(f"telemetry.jsonl line {line_number}: invalid JSON: {exc.msg}")
            continue
        if not isinstance(row, Mapping):
            schema_errors.append(f"telemetry.jsonl line {line_number}: expected object")
            continue
        event_count += 1
        event = row.get("event")
        if not isinstance(event, str) or not event:
            schema_errors.append(
                f"telemetry.jsonl line {line_number}: event must be a non-empty string"
            )
        payload = row.get("payload")
        if "payload" in row and not isinstance(payload, Mapping):
            schema_errors.append(f"telemetry.jsonl line {line_number}: payload must be an object")
        blockers.extend(_telemetry_privacy_blockers(row, line_number=line_number))
    if event_count == 0:
        blockers.append("telemetry.jsonl has no events")
    return event_count, blockers


def _telemetry_privacy_blockers(value: object, *, line_number: int, path: str = "$") -> list[str]:
    blockers: list[str] = []
    if isinstance(value, Mapping):
        for key, child in value.items():
            key_text = str(key)
            normalized = key_text.lower().replace("-", "_")
            child_path = f"{path}.{key_text}"
            if _is_forbidden_telemetry_key(normalized):
                blockers.append(
                    f"telemetry.jsonl line {line_number}: forbidden telemetry key {child_path}"
                )
            blockers.extend(
                _telemetry_privacy_blockers(
                    child,
                    line_number=line_number,
                    path=child_path,
                )
            )
    elif isinstance(value, list):
        for index, child in enumerate(value):
            blockers.extend(
                _telemetry_privacy_blockers(
                    child,
                    line_number=line_number,
                    path=f"{path}[{index}]",
                )
            )
    elif isinstance(value, str) and any(
        pattern.search(value) for pattern in LIKELY_SECRET_PATTERNS
    ):
        blockers.append(f"telemetry.jsonl line {line_number}: likely secret value at {path}")
    return blockers


def _is_forbidden_telemetry_key(normalized_key: str) -> bool:
    return (
        normalized_key in FORBIDDEN_TELEMETRY_KEYS
        or normalized_key.endswith("_api_key")
        or normalized_key.endswith("_password")
        or normalized_key.endswith("_secret")
    )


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


def _read_run_package_manifest(root: Path, schema_errors: list[str]) -> RunPackageManifestIR | None:
    payload = _read_json(root / "run_package_manifest.json", schema_errors)
    if not isinstance(payload, Mapping):
        return None
    try:
        return RunPackageManifestIR.model_validate(payload)
    except Exception as exc:
        schema_errors.append(f"run_package_manifest.json: {exc}")
        return None


def _package_manifest_hash_entries(
    manifest: RunPackageManifestIR | None,
) -> list[tuple[str, str, str]]:
    if manifest is None:
        return []
    return [
        (f"artifact_hashes[{path}]", path, digest)
        for path, digest in sorted(manifest.artifact_hashes.items())
    ]


def _run_package_manifest_blockers(
    *,
    manifest: RunPackageManifestIR | None,
    root: Path,
    run_id: str | None,
    state_hash: str | None,
    candidates: list[CandidateEpisodeIR],
    evidence: list[ToolRunEvidenceIR],
) -> list[str]:
    if manifest is None:
        return []
    blockers: list[str] = []
    if run_id is not None and manifest.run_id != run_id:
        blockers.append(
            "run_package_manifest.json run_id mismatch: "
            f"manifest={manifest.run_id!r} run={run_id!r}."
        )
    if state_hash is not None and manifest.runboard_hash != state_hash:
        blockers.append(
            "run_package_manifest.json runboard_hash mismatch: "
            f"manifest={manifest.runboard_hash!r} state={state_hash!r}."
        )
    try:
        manifest_root = Path(manifest.root).resolve()
        run_root = root.resolve()
    except OSError:
        return blockers
    if manifest_root != run_root and manifest_root.name != run_root.name:
        blockers.append(
            "run_package_manifest.json root mismatch: "
            f"manifest={manifest.root!r} run={root.as_posix()!r}."
        )
    expected_candidate_ids = [candidate.candidate_id for candidate in candidates]
    if manifest.microarchitecture_candidate_ids != expected_candidate_ids:
        blockers.append(
            "run_package_manifest.json microarchitecture candidate IDs mismatch: "
            f"manifest={manifest.microarchitecture_candidate_ids!r} "
            f"episode={expected_candidate_ids!r}."
        )
    expected_by_gate = dict(sorted(Counter(item.gate_level for item in evidence).items()))
    if manifest.evidence_by_gate != expected_by_gate:
        blockers.append(
            "run_package_manifest.json evidence gate summary mismatch: "
            f"manifest={manifest.evidence_by_gate!r} episode={expected_by_gate!r}."
        )
    expected_statuses = dict(sorted(Counter(item.status for item in evidence).items()))
    if manifest.evidence_statuses != expected_statuses:
        blockers.append(
            "run_package_manifest.json evidence status summary mismatch: "
            f"manifest={manifest.evidence_statuses!r} episode={expected_statuses!r}."
        )
    expected_tool_flows = sorted({item.tool_flow for item in evidence})
    if manifest.evidence_tool_flows != expected_tool_flows:
        blockers.append(
            "run_package_manifest.json evidence tool flow summary mismatch: "
            f"manifest={manifest.evidence_tool_flows!r} episode={expected_tool_flows!r}."
        )
    expected_max_gate = _max_gate(item.gate_level for item in evidence if item.status != "skipped")
    if manifest.max_gate != expected_max_gate:
        blockers.append(
            "run_package_manifest.json max evidence gate mismatch: "
            f"manifest={manifest.max_gate!r} episode={expected_max_gate!r}."
        )
    return blockers


def _work_order_context_blockers(
    *,
    root: Path,
    run_id: str | None,
    state: HarnessStateIR | None,
    schema_errors: list[str],
) -> tuple[int, int, int, int, Counter[str], list[str]]:
    blockers: list[str] = []
    work_orders = _read_work_orders(
        root,
        run_id=run_id,
        schema_errors=schema_errors,
        blockers=blockers,
    )
    active_work_orders, completed_work_orders = _read_work_order_status_lists(
        root,
        run_id=run_id,
        schema_errors=schema_errors,
        blockers=blockers,
    )
    contexts = _read_work_order_contexts(
        root,
        run_id=run_id,
        schema_errors=schema_errors,
        blockers=blockers,
    )

    work_order_ids = [item.work_order_id for item in work_orders]
    work_order_id_set = set(work_order_ids)
    duplicate_work_orders = _duplicates(work_order_ids)
    if duplicate_work_orders:
        blockers.append(
            "work_orders.json contains duplicate work_order_id values: "
            + ", ".join(duplicate_work_orders)
        )

    active_set = set(active_work_orders)
    completed_set = set(completed_work_orders)
    unknown_active = sorted(active_set - work_order_id_set)
    unknown_completed = sorted(completed_set - work_order_id_set)
    if unknown_active:
        blockers.append(
            "work_orders.json active_work_orders references unknown IDs: "
            + ", ".join(unknown_active)
        )
    if unknown_completed:
        blockers.append(
            "work_orders.json completed_work_orders references unknown IDs: "
            + ", ".join(unknown_completed)
        )
    if active_work_orders:
        blockers.append(
            "work_orders.json has active work orders in a finalized RunPackage: "
            + ", ".join(sorted(active_work_orders))
        )
    incomplete = sorted(work_order_id_set - completed_set)
    if incomplete:
        blockers.append(
            "work_orders.json is missing completed_work_orders entries: " + ", ".join(incomplete)
        )

    if state is not None:
        state_work_order_ids = {item.work_order_id for item in state.work_orders}
        if state_work_order_ids != work_order_id_set:
            blockers.append("work_orders.json does not match state.json work_order IDs.")
        if set(state.active_work_orders) != active_set:
            blockers.append("work_orders.json active_work_orders does not match state.json.")
        if set(state.completed_work_orders) != completed_set:
            blockers.append("work_orders.json completed_work_orders does not match state.json.")

    context_ids = [item.work_order_id for item in contexts]
    duplicate_contexts = _duplicates(context_ids)
    if duplicate_contexts:
        blockers.append(
            "work_order_agent_contexts.json contains duplicate work_order_id values: "
            + ", ".join(duplicate_contexts)
        )
    context_id_set = set(context_ids)
    missing_contexts = sorted(work_order_id_set - context_id_set)
    extra_contexts = sorted(context_id_set - work_order_id_set)
    if missing_contexts:
        blockers.append(
            "work_order_agent_contexts.json is missing contexts for work orders: "
            + ", ".join(missing_contexts)
        )
    if extra_contexts:
        blockers.append(
            "work_order_agent_contexts.json has contexts for unknown work orders: "
            + ", ".join(extra_contexts)
        )

    work_orders_by_id = {item.work_order_id: item for item in work_orders}
    prompt_layout_readiness: Counter[str] = Counter()
    for context in contexts:
        prompt_layout_readiness[context.layout_audit.readiness] += 1
        work_order = work_orders_by_id.get(context.work_order_id)
        blockers.extend(_context_manifest_blockers(context, work_order=work_order))

    return (
        len(work_orders),
        len(active_work_orders),
        len(completed_work_orders),
        len(contexts),
        prompt_layout_readiness,
        blockers,
    )


def _read_work_orders(
    root: Path,
    *,
    run_id: str | None,
    schema_errors: list[str],
    blockers: list[str],
) -> list[WorkOrderIR]:
    payload = _read_json(root / "work_orders.json", schema_errors)
    if payload is None:
        return []
    if not isinstance(payload, Mapping):
        schema_errors.append("work_orders.json: expected object")
        return []
    payload_run_id = _string_or_none(payload.get("run_id"))
    if run_id is not None and payload_run_id != run_id:
        blockers.append(
            f"work_orders.json run_id mismatch: work_orders={payload_run_id!r} run={run_id!r}."
        )
    raw_work_orders = payload.get("work_orders", [])
    if not isinstance(raw_work_orders, list):
        schema_errors.append("work_orders.json work_orders: expected list")
        return []
    work_orders: list[WorkOrderIR] = []
    for index, raw_work_order in enumerate(raw_work_orders):
        try:
            work_orders.append(WorkOrderIR.model_validate(raw_work_order))
        except Exception as exc:
            schema_errors.append(f"work_orders.json work_orders[{index}]: {exc}")
    return work_orders


def _read_work_order_status_lists(
    root: Path,
    *,
    run_id: str | None,
    schema_errors: list[str],
    blockers: list[str],
) -> tuple[list[str], list[str]]:
    payload = _read_json(root / "work_orders.json", schema_errors)
    if not isinstance(payload, Mapping):
        return [], []
    payload_run_id = _string_or_none(payload.get("run_id"))
    if run_id is not None and payload_run_id != run_id:
        return [], []
    active = _strings_from_json_array(
        payload.get("active_work_orders"),
        source="work_orders.json active_work_orders",
        schema_errors=schema_errors,
    )
    completed = _strings_from_json_array(
        payload.get("completed_work_orders"),
        source="work_orders.json completed_work_orders",
        schema_errors=schema_errors,
    )
    return active, completed


def _read_work_order_contexts(
    root: Path,
    *,
    run_id: str | None,
    schema_errors: list[str],
    blockers: list[str],
) -> list[WorkOrderAgentContextManifestIR]:
    payload = _read_json(root / "work_order_agent_contexts.json", schema_errors)
    if payload is None:
        return []
    if not isinstance(payload, Mapping):
        schema_errors.append("work_order_agent_contexts.json: expected object")
        return []
    payload_run_id = _string_or_none(payload.get("run_id"))
    if run_id is not None and payload_run_id != run_id:
        blockers.append(
            "work_order_agent_contexts.json run_id mismatch: "
            f"contexts={payload_run_id!r} run={run_id!r}."
        )
    raw_contexts = payload.get("contexts", [])
    if not isinstance(raw_contexts, list):
        schema_errors.append("work_order_agent_contexts.json contexts: expected list")
        return []
    contexts: list[WorkOrderAgentContextManifestIR] = []
    for index, raw_context in enumerate(raw_contexts):
        try:
            contexts.append(WorkOrderAgentContextManifestIR.model_validate(raw_context))
        except Exception as exc:
            schema_errors.append(f"work_order_agent_contexts.json contexts[{index}]: {exc}")
    return contexts


def _context_manifest_blockers(
    context: WorkOrderAgentContextManifestIR,
    *,
    work_order: WorkOrderIR | None,
) -> list[str]:
    blockers: list[str] = []
    source = f"work_order_agent_contexts.json:{context.work_order_id}"
    if context.layout_audit.readiness == "blocked":
        blockers.append(
            f"{source}: prompt layout is blocked: " + "; ".join(context.layout_audit.blockers)
        )
    if context.omitted_allowed_tools:
        blockers.append(
            f"{source}: allowed tools omitted from visible tool catalog: "
            + ", ".join(context.omitted_allowed_tools)
        )
    if work_order is not None:
        if sorted(context.allowed_tools) != sorted(work_order.allowed_tools):
            blockers.append(f"{source}: allowed_tools does not match work_orders.json.")
        if context.run_id != work_order.run_id:
            blockers.append(f"{source}: run_id does not match work_orders.json.")
        if context.agent_role != work_order.agent_role:
            blockers.append(f"{source}: agent_role does not match work_orders.json.")
        if context.output_schema != work_order.expected_output_schema:
            blockers.append(f"{source}: output_schema does not match work_orders.json.")
    if context.provider == "openai" and context.prompt_cache_key is None:
        blockers.append(f"{source}: OpenAI context is missing prompt_cache_key.")
    if context.provider in {"openai", "anthropic"} and context.cache_plan is None:
        blockers.append(f"{source}: provider context is missing cache_plan.")
    if context.provider == "anthropic" and isinstance(context.cache_plan, Mapping):
        cache_control_slice_ids = context.cache_plan.get("cache_control_slice_ids")
        if not cache_control_slice_ids:
            blockers.append(f"{source}: Anthropic context is missing cache_control slices.")
    if not context.context_slice_ids:
        blockers.append(f"{source}: context_slice_ids is empty.")
    if not context.stable_prefix_hash:
        blockers.append(f"{source}: stable_prefix_hash is empty.")
    if not context.dynamic_suffix_hash:
        blockers.append(f"{source}: dynamic_suffix_hash is empty.")
    return blockers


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


def _presence_check(
    *,
    root: Path,
    run_id: str | None,
    kind: CheckKind,
    source: str,
    path: str,
) -> RunArtifactCheckIR:
    resolved = _resolve_recorded_path(path, root, run_id)
    status: CheckStatus = "ok" if resolved.exists() else "missing"
    return RunArtifactCheckIR(
        kind=kind,
        status=status,
        path=path,
        resolved_path=resolved.as_posix(),
        source=source,
    )


def _resolve_recorded_path(path: str, root: Path, run_id: str | None) -> Path:
    recorded = Path(path)
    if not recorded.is_absolute():
        return root / recorded
    if run_id is not None:
        parts = recorded.parts
        if run_id in parts:
            index = len(parts) - 1 - list(reversed(parts)).index(run_id)
            suffix_parts = parts[index + 1 :]
            suffix = Path(*suffix_parts) if suffix_parts else Path()
            return root / suffix
    return recorded


def _benchmark_report_checks(
    *, root: Path, run_id: str | None, report: BenchmarkReportIR
) -> list[RunArtifactCheckIR]:
    checks: list[RunArtifactCheckIR] = []
    for row in report.rows:
        for label, outcome in (
            ("direct_baseline", row.direct_baseline),
            ("prism_result", row.prism_result),
        ):
            if outcome.report_path is None:
                continue
            checks.append(
                _presence_check(
                    root=root,
                    run_id=run_id,
                    kind="linked_report",
                    source=f"case:{row.case_id}:{label}",
                    path=outcome.report_path,
                )
            )
        for generic_outcome in row.generic_agent_baselines:
            if generic_outcome.report_path is None:
                continue
            checks.append(
                _presence_check(
                    root=root,
                    run_id=run_id,
                    kind="linked_report",
                    source=(
                        f"case:{row.case_id}:generic_agent_baseline:{generic_outcome.baseline}"
                    ),
                    path=generic_outcome.report_path,
                )
            )
    return checks


def _nested_prism_run_audits(report_checks: Iterable[RunArtifactCheckIR]) -> list[RunAuditIR]:
    audits: list[RunAuditIR] = []
    for check in report_checks:
        if check.status != "ok" or check.resolved_path is None:
            continue
        if not check.source.endswith(":prism_result"):
            continue
        audits.append(_audit_prism_run_directory(Path(check.resolved_path).parent))
    return audits


def _benchmark_link_identity_blockers(
    *,
    report: BenchmarkReportIR,
    report_checks: Iterable[RunArtifactCheckIR],
    nested_audits: Iterable[RunAuditIR],
    schema_errors: list[str],
) -> list[str]:
    blockers: list[str] = []
    checks_by_source = {check.source: check for check in report_checks}
    nested_by_dir = {Path(nested.run_dir).as_posix(): nested for nested in nested_audits}
    for row in report.rows:
        for label, outcome in (
            ("direct_baseline", row.direct_baseline),
            ("prism_result", row.prism_result),
        ):
            if outcome.report_path is None:
                continue
            source = f"case:{row.case_id}:{label}"
            check = checks_by_source.get(source)
            if check is None or check.status != "ok" or check.resolved_path is None:
                continue
            report_dir = Path(check.resolved_path).parent
            report_kind = "PRISM" if label == "prism_result" else "direct baseline"
            if outcome.run_id is None:
                blockers.append(f"{source}: linked {report_kind} report is missing run_id.")
                continue
            if report_dir.name != outcome.run_id:
                blockers.append(
                    f"{source}: linked {report_kind} report run_id mismatch: "
                    f"matrix has {outcome.run_id!r}, report directory is {report_dir.name!r}."
                )
            if label == "prism_result":
                nested = nested_by_dir.get(report_dir.as_posix())
                if nested is not None and nested.run_id != outcome.run_id:
                    blockers.append(
                        f"{source}: linked PRISM report run_id mismatch: "
                        f"matrix has {outcome.run_id!r}, nested run has {nested.run_id!r}."
                    )
            else:
                baseline_payload = _read_json(report_dir / "baseline_result.json", schema_errors)
                if not isinstance(baseline_payload, Mapping):
                    blockers.append(f"{source}: linked direct baseline report lacks metadata.")
                    continue
                try:
                    baseline_result = BaselineResultIR.model_validate(baseline_payload)
                except Exception as exc:
                    schema_errors.append(f"{source}: baseline_result.json: {exc}")
                    continue
                if baseline_result.run_id != outcome.run_id:
                    blockers.append(
                        f"{source}: linked direct baseline report run_id mismatch: "
                        f"matrix has {outcome.run_id!r}, metadata has "
                        f"{baseline_result.run_id!r}."
                    )
                blockers.extend(
                    f"{source}: direct baseline outcome mismatch: {mismatch}"
                    for mismatch in _direct_baseline_outcome_mismatches(baseline_result, outcome)
                )
        for generic_outcome in row.generic_agent_baselines:
            if generic_outcome.report_path is None:
                continue
            source = f"case:{row.case_id}:generic_agent_baseline:{generic_outcome.baseline}"
            check = checks_by_source.get(source)
            if check is None or check.status != "ok" or check.resolved_path is None:
                continue
            report_dir = Path(check.resolved_path).parent
            if generic_outcome.run_id is None:
                blockers.append(
                    f"{source}: linked generic agent baseline report is missing run_id."
                )
                continue
            if report_dir.name != generic_outcome.run_id:
                blockers.append(
                    f"{source}: linked generic agent baseline report run_id mismatch: "
                    f"matrix has {generic_outcome.run_id!r}, "
                    f"report directory is {report_dir.name!r}."
                )
            payload = _read_json(
                report_dir / "generic_agent_baseline_result.json",
                schema_errors,
            )
            if not isinstance(payload, Mapping):
                blockers.append(f"{source}: linked generic agent baseline report lacks metadata.")
                continue
            try:
                result = GenericAgentBaselineResultIR.model_validate(payload)
            except Exception as exc:
                schema_errors.append(f"{source}: generic_agent_baseline_result.json: {exc}")
                continue
            blockers.extend(
                f"{source}: generic agent baseline outcome mismatch: {mismatch}"
                for mismatch in _generic_agent_baseline_mismatches(result, generic_outcome)
            )
    return blockers


def _direct_baseline_outcome_mismatches(
    baseline_result: BaselineResultIR, outcome: MatrixOutcomeIR
) -> list[str]:
    fields: list[tuple[str, object, object]] = [
        ("status", baseline_result.status, outcome.status),
        ("max_gate", baseline_result.max_gate, outcome.max_gate),
        ("evidence_confidence", baseline_result.evidence_confidence, outcome.evidence_confidence),
        ("run_id", baseline_result.run_id, outcome.run_id),
        ("report_path", baseline_result.report_path, outcome.report_path),
        ("notes", baseline_result.notes, outcome.notes),
    ]
    telemetry = outcome.model_telemetry
    fields.extend(
        [
            (
                "model_telemetry.call_count",
                baseline_result.model_call_count,
                telemetry.call_count,
            ),
            (
                "model_telemetry.providers",
                baseline_result.model_providers,
                telemetry.providers,
            ),
            (
                "model_telemetry.models",
                baseline_result.models,
                telemetry.models,
            ),
            (
                "model_telemetry.prompt_profile_versions",
                baseline_result.prompt_profile_versions,
                telemetry.prompt_profile_versions,
            ),
            (
                "model_telemetry.schema_names",
                baseline_result.schema_names,
                telemetry.schema_names,
            ),
            (
                "model_telemetry.input_tokens",
                baseline_result.input_tokens,
                telemetry.input_tokens,
            ),
            (
                "model_telemetry.output_tokens",
                baseline_result.output_tokens,
                telemetry.output_tokens,
            ),
            (
                "model_telemetry.total_tokens",
                baseline_result.total_tokens,
                telemetry.total_tokens,
            ),
            (
                "model_telemetry.cached_tokens",
                baseline_result.cached_tokens,
                telemetry.cached_tokens,
            ),
            (
                "model_telemetry.cache_creation_input_tokens",
                baseline_result.cache_creation_input_tokens,
                telemetry.cache_creation_input_tokens,
            ),
            (
                "model_telemetry.cache_read_input_tokens",
                baseline_result.cache_read_input_tokens,
                telemetry.cache_read_input_tokens,
            ),
            (
                "model_telemetry.reasoning_tokens",
                baseline_result.reasoning_tokens,
                telemetry.reasoning_tokens,
            ),
            (
                "model_telemetry.request_ids_observed",
                baseline_result.request_ids_observed,
                telemetry.request_ids_observed,
            ),
        ]
    )
    return [
        f"{name} matrix={actual!r} baseline_result={expected!r}"
        for name, expected, actual in fields
        if actual != expected
    ]


def _generic_agent_baseline_mismatches(
    result: GenericAgentBaselineResultIR,
    outcome: GenericAgentBaselineOutcomeIR,
) -> list[str]:
    fields: list[tuple[str, object, object]] = [
        ("baseline", result.baseline, outcome.baseline),
        ("status", result.status, outcome.status),
        ("run_id", result.run_id, outcome.run_id),
        ("report_path", result.report_path, outcome.report_path),
        ("command_configured", result.command_configured, outcome.command_configured),
        ("command_executable", result.command_executable, outcome.command_executable),
        ("command_hash", result.command_hash, outcome.command_hash),
        ("prompt_path", result.prompt_path, outcome.prompt_path),
        ("stdout_path", result.stdout_path, outcome.stdout_path),
        ("stderr_path", result.stderr_path, outcome.stderr_path),
        ("output_dir", result.output_dir, outcome.output_dir),
        ("runtime_seconds", result.runtime_seconds, outcome.runtime_seconds),
        ("exit_code", result.exit_code, outcome.exit_code),
        ("timed_out", result.timed_out, outcome.timed_out),
        ("notes", result.notes, outcome.notes),
    ]
    return [
        f"{name} matrix={actual!r} generic_agent_result={expected!r}"
        for name, expected, actual in fields
        if actual != expected
    ]


def _direct_baseline_evidence_audit(
    *,
    report: BenchmarkReportIR,
    report_checks: Iterable[RunArtifactCheckIR],
    schema_errors: list[str],
) -> tuple[list[RunArtifactCheckIR], list[ToolRunEvidenceIR], list[str], int]:
    checks: list[RunArtifactCheckIR] = []
    evidence_items: list[ToolRunEvidenceIR] = []
    blockers: list[str] = []
    telemetry_events = 0
    checks_by_source = {check.source: check for check in report_checks}
    for row in report.rows:
        outcome = row.direct_baseline
        if outcome.report_path is None:
            continue
        source = f"case:{row.case_id}:direct_baseline"
        check = checks_by_source.get(source)
        if check is None or check.status != "ok" or check.resolved_path is None:
            continue
        report_dir = Path(check.resolved_path).parent
        row_telemetry_events, row_telemetry_blockers = _audit_telemetry_file(
            report_dir, schema_errors, required=outcome.run_id is not None
        )
        telemetry_events += row_telemetry_events
        blockers.extend(f"{source}: {blocker}" for blocker in row_telemetry_blockers)
        payload = _read_json(report_dir / "tool_evidence.json", schema_errors)
        if not isinstance(payload, Mapping):
            if outcome.max_gate != "none":
                blockers.append(
                    f"{source}: linked direct baseline report lacks tool_evidence.json."
                )
            continue
        raw_evidence = payload.get("evidence", [])
        if not isinstance(raw_evidence, list):
            blockers.append(f"{source}: linked direct baseline tool_evidence.json is invalid.")
            continue
        parsed_evidence: list[ToolRunEvidenceIR] = []
        for index, raw_item in enumerate(raw_evidence):
            try:
                parsed_evidence.append(ToolRunEvidenceIR.model_validate(raw_item))
            except Exception as exc:
                schema_errors.append(f"{source}: tool_evidence.json evidence[{index}]: {exc}")
        evidence_items.extend(parsed_evidence)
        row_checks: list[RunArtifactCheckIR] = []
        for kind, evidence_source, path, expected_sha256 in _evidence_hash_entries(parsed_evidence):
            row_checks.append(
                _hash_check(
                    root=report_dir,
                    run_id=outcome.run_id,
                    kind=kind,
                    source=f"{source}:{evidence_source}",
                    path=path,
                    expected_sha256=expected_sha256,
                )
            )
        checks.extend(row_checks)
        blockers.extend(_check_blockers("direct baseline evidence", row_checks))
        blockers.extend(evidence_replay_metadata_blockers(parsed_evidence))
    return checks, evidence_items, blockers, telemetry_events


def _generic_agent_baseline_audit(
    *,
    report: BenchmarkReportIR,
    report_checks: Iterable[RunArtifactCheckIR],
    schema_errors: list[str],
) -> tuple[int, list[str]]:
    telemetry_events = 0
    blockers: list[str] = []
    checks_by_source = {check.source: check for check in report_checks}
    for row in report.rows:
        for outcome in row.generic_agent_baselines:
            if outcome.report_path is None:
                continue
            source = f"case:{row.case_id}:generic_agent_baseline:{outcome.baseline}"
            check = checks_by_source.get(source)
            if check is None or check.status != "ok" or check.resolved_path is None:
                continue
            report_dir = Path(check.resolved_path).parent
            row_events, row_blockers = _audit_telemetry_file(
                report_dir,
                schema_errors,
                required=outcome.run_id is not None,
            )
            telemetry_events += row_events
            blockers.extend(f"{source}: {blocker}" for blocker in row_blockers)
    return telemetry_events, blockers


def _source_from_report_check(report_checks: Iterable[RunArtifactCheckIR], run_dir: str) -> str:
    for check in report_checks:
        if (
            check.resolved_path is not None
            and Path(check.resolved_path).parent.as_posix() == run_dir
        ):
            return check.source
    return run_dir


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


def _duplicates(items: Iterable[str]) -> list[str]:
    counts = Counter(items)
    return sorted(item for item, count in counts.items() if count > 1)


def _strings_from_json_array(
    value: object,
    *,
    source: str,
    schema_errors: list[str],
) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        schema_errors.append(f"{source}: expected list")
        return []
    items: list[str] = []
    for index, item in enumerate(value):
        if isinstance(item, str):
            items.append(item)
        else:
            schema_errors.append(f"{source}[{index}]: expected string")
    return items


def _string_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None
