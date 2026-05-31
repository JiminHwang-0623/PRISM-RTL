from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import yaml

from prism_rtl.benchmarks.input import PreparedProgramInputIR, prepare_program_input
from prism_rtl.config import RunConfig
from prism_rtl.datasets.splits import BenchmarkSplitCaseIR, BenchmarkSplitRunIR, SplitName
from prism_rtl.experiments.ablations import run_prism_ablation_baselines
from prism_rtl.experiments.baselines import run_direct_baseline
from prism_rtl.experiments.generic_agents import run_generic_agent_baselines
from prism_rtl.experiments.reports import (
    BenchmarkClaimReadinessIR,
    BenchmarkReportIR,
    PreparedInputSummaryIR,
    SuccessMatrixRowIR,
    benchmark_claim_readiness,
    model_telemetry_from_events,
    render_success_matrix_markdown,
    skipped_success_matrix_row,
    success_matrix_row,
)
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.team_leader import TeamLeader
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.reports.html import render_html


class BenchmarkRunIR(PrismBaseModel):
    manifest_id: str
    run_id: str
    run_dir: str
    report_path: str
    report_html_path: str
    success_matrix_path: str
    split_manifest_path: str | None = None
    selected_split: SplitName | None = None
    attempted_cases: int = 0
    skipped_cases: int = 0
    claim_readiness: BenchmarkClaimReadinessIR
    rows: list[SuccessMatrixRowIR]


def load_manifest(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def run_benchmark_manifest(
    manifest_path: str | Path,
    config: RunConfig,
    *,
    limit: int | None = None,
    split_manifest_path: str | Path | None = None,
    split: SplitName | None = None,
) -> BenchmarkRunIR:
    if split is not None and split_manifest_path is None:
        raise ValueError("--split requires --split-manifest.")

    manifest = load_manifest(manifest_path)
    manifest_id = str(manifest.get("manifest_id") or Path(manifest_path).stem)
    run_id = f"bench-{uuid.uuid4().hex[:12]}"
    run_dir = config.run_root_path / run_id
    case_run_root = run_dir / "runs"
    case_run_root.mkdir(parents=True, exist_ok=True)

    prior_rows = _prior_rows_by_case(manifest)

    rows: list[SuccessMatrixRowIR] = []
    attempted_cases = 0
    skipped_cases = 0
    resolved_split_manifest_path: str | None = None
    if split_manifest_path is None:
        cases = list(manifest.get("cases", []))
        if limit is not None:
            cases = cases[:limit]
        for case_path in cases:
            rows.append(
                _run_case(
                    case_path=str(case_path),
                    benchmark_run_id=run_id,
                    config=config,
                    case_run_root=case_run_root,
                    prior_rows=prior_rows,
                )
            )
            attempted_cases += 1
    else:
        resolved_split_manifest_path = Path(split_manifest_path).as_posix()
        split_run = _load_split_manifest(split_manifest_path)
        if split_run.manifest_id != manifest_id:
            raise ValueError(
                "Split manifest does not match benchmark manifest: "
                f"{split_run.manifest_id} != {manifest_id}."
            )
        for split_case in _selected_split_cases(split_run, split):
            prior = _prior_for_split_case(split_case, prior_rows)
            if split_case.status != "ready" or split_case.task_path is None:
                rows.append(
                    skipped_success_matrix_row(
                        case_id=split_case.case_id,
                        task_path=split_case.task_path,
                        prior=prior,
                        split=split_case.split,
                        memory_writes_allowed=split_case.memory_writes_allowed,
                        selection_reason=split_case.selection_reason,
                        reason=(
                            "Split case is not runnable yet; benchmark import status is "
                            f"{split_case.status}."
                        ),
                    )
                )
                skipped_cases += 1
                continue
            if limit is not None and attempted_cases >= limit:
                rows.append(
                    skipped_success_matrix_row(
                        case_id=split_case.case_id,
                        task_path=split_case.task_path,
                        prior=prior,
                        split=split_case.split,
                        memory_writes_allowed=split_case.memory_writes_allowed,
                        selection_reason=split_case.selection_reason,
                        reason=(
                            "Runnable case skipped by --limit after "
                            f"{attempted_cases} attempted case(s)."
                        ),
                    )
                )
                skipped_cases += 1
                continue
            if config.mode == "train" and not split_case.memory_writes_allowed:
                rows.append(
                    skipped_success_matrix_row(
                        case_id=split_case.case_id,
                        task_path=split_case.task_path,
                        prior=prior,
                        split=split_case.split,
                        memory_writes_allowed=split_case.memory_writes_allowed,
                        selection_reason=split_case.selection_reason,
                        reason=(
                            "Train mode may only run cases whose split policy allows "
                            "memory writes; rerun this case in inference mode."
                        ),
                    )
                )
                skipped_cases += 1
                continue
            rows.append(
                _run_case(
                    case_path=split_case.task_path,
                    benchmark_run_id=run_id,
                    config=config,
                    case_run_root=case_run_root,
                    prior_rows=prior_rows,
                    split_case=split_case,
                    prior=prior,
                )
            )
            attempted_cases += 1

    claim_readiness = benchmark_claim_readiness(rows)
    report = BenchmarkReportIR(
        manifest_id=manifest_id,
        run_id=run_id,
        run_dir=run_dir.as_posix(),
        rows=rows,
        claim_readiness=claim_readiness,
        split_manifest_path=resolved_split_manifest_path,
        selected_split=split,
        attempted_cases=attempted_cases,
        skipped_cases=skipped_cases,
    )
    success_matrix_path = run_dir / "success_matrix.json"
    report_path = run_dir / "report.md"
    report_html_path = run_dir / "report.html"
    report_markdown = render_success_matrix_markdown(report)
    success_matrix_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    report_path.write_text(report_markdown, encoding="utf-8")
    report_html_path.write_text(
        render_html(report_markdown, title=f"PRISM-RTL Benchmark Report: {manifest_id}"),
        encoding="utf-8",
    )
    return BenchmarkRunIR(
        manifest_id=manifest_id,
        run_id=run_id,
        run_dir=run_dir.as_posix(),
        report_path=report_path.as_posix(),
        report_html_path=report_html_path.as_posix(),
        success_matrix_path=success_matrix_path.as_posix(),
        split_manifest_path=resolved_split_manifest_path,
        selected_split=split,
        attempted_cases=attempted_cases,
        skipped_cases=skipped_cases,
        claim_readiness=claim_readiness,
        rows=rows,
    )


def _prior_rows_by_case(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = manifest.get("rows", [])
    if not isinstance(rows, list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("case_id"), str):
            result[row["case_id"]] = row
    return result


def _load_split_manifest(path: str | Path) -> BenchmarkSplitRunIR:
    return BenchmarkSplitRunIR.model_validate_json(Path(path).read_text(encoding="utf-8"))


def _selected_split_cases(
    split_run: BenchmarkSplitRunIR,
    split: SplitName | None,
) -> list[BenchmarkSplitCaseIR]:
    if split is None:
        return list(split_run.cases)
    return [case for case in split_run.cases if case.split == split]


def _prior_for_split_case(
    split_case: BenchmarkSplitCaseIR,
    prior_rows: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    prior = prior_rows.get(split_case.case_id)
    if prior is not None:
        return prior
    return {
        "source_status": {
            "upstream_available": split_case.upstream_available,
            "license_checked": split_case.license_checked,
            "source_commit": split_case.source_commit,
        }
    }


def _run_case(
    *,
    case_path: str,
    benchmark_run_id: str,
    config: RunConfig,
    case_run_root: Path,
    prior_rows: dict[str, dict[str, Any]],
    split_case: BenchmarkSplitCaseIR | None = None,
    prior: dict[str, Any] | None = None,
) -> SuccessMatrixRowIR:
    task = load_task(case_path)
    case_id = split_case.case_id if split_case else task.task_id
    prepared_input = _prepare_case_input(
        benchmark_run_id=benchmark_run_id,
        case_id=case_id,
        case_path=case_path,
        task=task,
        case_run_root=case_run_root,
        split_case=split_case,
    )
    case_config = config.model_copy(update={"run_root": case_run_root.as_posix()})
    direct_baseline = run_direct_baseline(task, case_config)
    generic_agent_baselines = run_generic_agent_baselines(
        task,
        case_config,
        task_path=case_path,
    )
    prism_ablations = run_prism_ablation_baselines(task, case_config)
    prism_result = TeamLeader(case_config).run(task)
    episode = json.loads((Path(prism_result.run_dir) / "episode.json").read_text(encoding="utf-8"))
    telemetry_events = _load_jsonl(Path(prism_result.run_dir) / "telemetry.jsonl")
    return success_matrix_row(
        task_path=case_path,
        task=task,
        direct_baseline=direct_baseline,
        generic_agent_baselines=generic_agent_baselines,
        prism_ablations=prism_ablations,
        prism_run=prism_result.__dict__,
        episode=episode,
        prior=prior
        if prior is not None
        else prior_rows.get(task.task_id) or prior_rows.get(case_path),
        model_telemetry=model_telemetry_from_events(telemetry_events),
        split=split_case.split if split_case else None,
        memory_writes_allowed=split_case.memory_writes_allowed if split_case else None,
        selection_reason=split_case.selection_reason if split_case else None,
        case_id=case_id,
        prepared_input=_prepared_input_summary(prepared_input),
    )


def _prepare_case_input(
    *,
    benchmark_run_id: str,
    case_id: str,
    case_path: str,
    task: ProgramTaskIR,
    case_run_root: Path,
    split_case: BenchmarkSplitCaseIR | None,
) -> PreparedProgramInputIR:
    reference_parent = (Path(task.root) / task.reference.path).parent
    prepared = prepare_program_input(
        run_id=benchmark_run_id,
        case_id=case_id,
        task_path=case_path,
        benchmark_suite=split_case.source_name
        if split_case is not None
        else task.metadata.get("source"),
        external_case=split_case.external_case
        if split_case is not None
        else task.metadata.get("upstream_case"),
        data_root=reference_parent,
        data_files=_data_files_for_case(case_id),
    )
    output_dir = case_run_root.parent / "prepared_inputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{_safe_case_id(case_id)}.json"
    prepared = prepared.model_copy(update={"artifact_path": output_path.as_posix()})
    output_path.write_text(prepared.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return prepared


def _prepared_input_summary(prepared: PreparedProgramInputIR) -> PreparedInputSummaryIR:
    missing_required = sum(file.required and not file.exists for file in prepared.files)
    return PreparedInputSummaryIR(
        ready=prepared.ready,
        artifact_path=prepared.artifact_path,
        task_hash=prepared.task_hash,
        contract_hash=prepared.contract_hash,
        source_hash_count=len(prepared.source_hashes()),
        data_hash_count=len(prepared.data_hashes()),
        missing_required_count=missing_required,
        notes=prepared.notes,
    )


def _data_files_for_case(case_id: str) -> list[str]:
    if case_id.startswith("machsuite/"):
        return ["input.data", "check.data"]
    return []


def _safe_case_id(case_id: str) -> str:
    return "".join(char if char.isalnum() or char in {"-", "_"} else "-" for char in case_id)


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            rows.append(payload)
    return rows
