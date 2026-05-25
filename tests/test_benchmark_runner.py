from __future__ import annotations

import json
from pathlib import Path

import pytest

from prism_rtl.config import RunConfig
from prism_rtl.datasets.splits import split_benchmark_manifest
from prism_rtl.experiments.manifest_runner import run_benchmark_manifest


def test_benchmark_manifest_run_writes_success_matrix(tmp_path: Path) -> None:
    result = run_benchmark_manifest(
        "benchmarks/manifests/smoke.yaml",
        RunConfig(provider="fake", dry_run=True, run_root=str(tmp_path), max_candidates=1),
        limit=1,
    )

    run_dir = Path(result.run_dir)
    matrix = json.loads(Path(result.success_matrix_path).read_text(encoding="utf-8"))
    report = Path(result.report_path).read_text(encoding="utf-8")
    report_html = Path(result.report_html_path).read_text(encoding="utf-8")

    assert run_dir.exists()
    assert Path(result.report_html_path).exists()
    assert matrix["manifest_id"] == "smoke"
    assert matrix["attempted_cases"] == 1
    assert matrix["skipped_cases"] == 0
    assert matrix["rows"][0]["case_id"] == "gcd"
    assert matrix["rows"][0]["split"] is None
    assert matrix["rows"][0]["direct_baseline"]["status"] == "weak_success"
    assert matrix["rows"][0]["prism_result"]["status"] == "weak_success"
    assert matrix["rows"][0]["prism_result"]["max_gate"] == "sim_gold"
    assert matrix["rows"][0]["prism_result"]["model_telemetry"]["call_count"] == 2
    assert matrix["rows"][0]["prism_result"]["model_telemetry"]["providers"] == ["fake"]
    assert matrix["rows"][0]["prism_result"]["model_telemetry"]["models"] == ["deterministic"]
    assert matrix["rows"][0]["prism_result"]["model_telemetry"]["schema_names"] == [
        "MicroarchitecturePlanSetIR",
        "ProgramAnalysisModelOutputIR",
    ]
    assert matrix["rows"][0]["prism_result"]["model_telemetry"]["total_tokens"] == 0
    assert matrix["claim_readiness"]["paper_claimable"] is False
    assert matrix["claim_readiness"]["weak_success_cases"] == 1
    assert matrix["claim_readiness"]["direct_baseline_attempted_cases"] == 0
    assert "raw_success_prism_no_gain" in matrix["rows"][0]["comparison_class"]
    assert "## Success Matrix" in report
    assert "## Direct Baseline Telemetry" in report
    assert "## Model Telemetry" in report
    assert "## Claim Readiness" in report
    assert "| `gcd` | `unsplit` | `n/a` |" in report
    assert "| `gcd` | `2` | `fake` | `deterministic` |" in report
    assert "weak_success" in report
    assert "<table>" in report_html
    assert 'class="status-weak_success"' in report_html


def test_benchmark_manifest_run_records_direct_baseline_artifacts(tmp_path: Path) -> None:
    result = run_benchmark_manifest(
        "benchmarks/manifests/smoke.yaml",
        RunConfig(
            provider="fake",
            dry_run=False,
            tool_flow="fake",
            run_root=str(tmp_path),
            max_candidates=1,
            max_repairs=0,
        ),
        limit=1,
    )

    matrix = json.loads(Path(result.success_matrix_path).read_text(encoding="utf-8"))
    report = Path(result.report_path).read_text(encoding="utf-8")
    direct = matrix["rows"][0]["direct_baseline"]

    assert direct["status"] == "weak_success"
    assert direct["max_gate"] == "sim_gold"
    assert direct["run_id"] is not None
    assert Path(direct["report_path"]).exists()
    assert direct["model_telemetry"]["call_count"] == 1
    assert direct["model_telemetry"]["providers"] == ["fake"]
    assert direct["model_telemetry"]["schema_names"] == ["DirectRTLModelOutputIR"]
    assert matrix["claim_readiness"]["direct_baseline_attempted_cases"] == 1
    assert "| `gcd` | `1` | `fake` | `deterministic` |" in report


def test_benchmark_manifest_run_filters_split_and_records_skips(tmp_path: Path) -> None:
    split_run = split_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path="benchmarks/sources.yaml",
        lock_path="benchmarks/lock.yaml",
        run_root=tmp_path / "splits",
    )

    result = run_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        RunConfig(provider="fake", dry_run=True, run_root=str(tmp_path / "runs")),
        split_manifest_path=split_run.split_manifest_path,
        split="holdout",
    )

    matrix = json.loads(Path(result.success_matrix_path).read_text(encoding="utf-8"))
    report = Path(result.report_path).read_text(encoding="utf-8")
    report_html = Path(result.report_html_path).read_text(encoding="utf-8")

    assert result.selected_split == "holdout"
    assert result.attempted_cases == 0
    assert result.skipped_cases == 1
    assert matrix["split_manifest_path"] == split_run.split_manifest_path
    assert matrix["selected_split"] == "holdout"
    assert matrix["attempted_cases"] == 0
    assert matrix["skipped_cases"] == 1
    assert matrix["rows"][0]["case_id"] == "machsuite/gemm/blocked"
    assert matrix["rows"][0]["split"] == "holdout"
    assert matrix["rows"][0]["memory_writes_allowed"] is False
    assert matrix["rows"][0]["source_status"]["license_checked"] is False
    assert matrix["rows"][0]["prism_result"]["status"] == "not_attempted"
    assert "pending_checkout" in matrix["rows"][0]["prism_result"]["notes"]
    assert "| `machsuite/gemm/blocked` | `holdout` | `no` |" in report
    assert "not_attempted" in report_html


def test_benchmark_manifest_run_limit_counts_attempted_split_cases(tmp_path: Path) -> None:
    split_run = split_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path="benchmarks/sources.yaml",
        lock_path="benchmarks/lock.yaml",
        run_root=tmp_path / "splits",
    )

    result = run_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        RunConfig(provider="fake", dry_run=True, run_root=str(tmp_path / "runs")),
        limit=1,
        split_manifest_path=split_run.split_manifest_path,
        split="train",
    )

    rows = {row.case_id: row for row in result.rows}
    assert result.attempted_cases == 1
    assert result.skipped_cases == 4
    assert rows["fir_16tap"].prism_result.status == "weak_success"
    assert rows["gcd"].prism_result.status == "not_attempted"
    assert "--limit" in rows["gcd"].prism_result.notes
    assert rows["machsuite/aes/aes"].prism_result.status == "not_attempted"
    assert "pending_checkout" in rows["machsuite/aes/aes"].prism_result.notes


def test_benchmark_manifest_run_requires_split_manifest_for_split(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="--split requires --split-manifest"):
        run_benchmark_manifest(
            "benchmarks/manifests/professor_seed.yaml",
            RunConfig(provider="fake", dry_run=True, run_root=str(tmp_path)),
            split="train",
        )
