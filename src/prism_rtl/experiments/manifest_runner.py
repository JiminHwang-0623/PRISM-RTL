from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import yaml

from prism_rtl.config import RunConfig
from prism_rtl.experiments.baselines import run_direct_baseline
from prism_rtl.experiments.reports import (
    BenchmarkReportIR,
    SuccessMatrixRowIR,
    render_success_matrix_markdown,
    success_matrix_row,
)
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.team_leader import TeamLeader
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.reports.html import render_html


class BenchmarkRunIR(PrismBaseModel):
    manifest_id: str
    run_id: str
    run_dir: str
    report_path: str
    report_html_path: str
    success_matrix_path: str
    rows: list[SuccessMatrixRowIR]


def load_manifest(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def run_benchmark_manifest(
    manifest_path: str | Path,
    config: RunConfig,
    *,
    limit: int | None = None,
) -> BenchmarkRunIR:
    manifest = load_manifest(manifest_path)
    manifest_id = str(manifest.get("manifest_id") or Path(manifest_path).stem)
    run_id = f"bench-{uuid.uuid4().hex[:12]}"
    run_dir = config.run_root_path / run_id
    case_run_root = run_dir / "runs"
    case_run_root.mkdir(parents=True, exist_ok=True)

    cases = list(manifest.get("cases", []))
    if limit is not None:
        cases = cases[:limit]
    prior_rows = _prior_rows_by_case(manifest)

    rows: list[SuccessMatrixRowIR] = []
    for case_path in cases:
        task = load_task(case_path)
        case_config = config.model_copy(update={"run_root": case_run_root.as_posix()})
        direct_baseline = run_direct_baseline(task, case_config)
        prism_result = TeamLeader(case_config).run(task)
        episode = json.loads(
            (Path(prism_result.run_dir) / "episode.json").read_text(encoding="utf-8")
        )
        rows.append(
            success_matrix_row(
                task_path=str(case_path),
                task=task,
                direct_baseline=direct_baseline,
                prism_run=prism_result.__dict__,
                episode=episode,
                prior=prior_rows.get(task.task_id) or prior_rows.get(str(case_path)),
            )
        )

    report = BenchmarkReportIR(manifest_id=manifest_id, run_id=run_id, rows=rows)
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
