from __future__ import annotations

import json
from pathlib import Path

import pytest

from prism_rtl.datasets.splits import split_benchmark_manifest


def test_benchmark_split_policy_is_deterministic_and_gates_memory(
    tmp_path: Path,
) -> None:
    first = split_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path="benchmarks/sources.yaml",
        lock_path="benchmarks/lock.yaml",
        run_root=tmp_path / "first",
    )
    second = split_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path="benchmarks/sources.yaml",
        lock_path="benchmarks/lock.yaml",
        run_root=tmp_path / "second",
    )

    assert first.summary.total_cases == 8
    assert first.summary.train_cases == 5
    assert first.summary.validation_cases == 2
    assert first.summary.holdout_cases == 1
    assert first.summary.memory_write_cases == 5

    first_splits = {case.case_id: case.split for case in first.cases}
    second_splits = {case.case_id: case.split for case in second.cases}
    assert first_splits == second_splits

    for case in first.cases:
        assert case.memory_writes_allowed is (case.split == "train")

    split_manifest = Path(first.split_manifest_path)
    report = Path(first.report_path)
    report_html = Path(first.report_html_path)
    assert split_manifest.exists()
    assert report.exists()
    assert report_html.exists()
    payload = json.loads(split_manifest.read_text(encoding="utf-8"))
    assert payload["policy"]["memory_writes_allowed"]["holdout"] is False
    assert "Memory writes are allowed only for `train`" in report.read_text(encoding="utf-8")
    html = report_html.read_text(encoding="utf-8")
    assert "<table>" in html
    assert 'class="status-holdout"' in html


def test_benchmark_split_rejects_ratios_that_do_not_sum_to_one(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"Split ratios must sum to 1\.0"):
        split_benchmark_manifest(
            "benchmarks/manifests/professor_seed.yaml",
            sources_path="benchmarks/sources.yaml",
            lock_path="benchmarks/lock.yaml",
            run_root=tmp_path,
            train_ratio=0.5,
            validation_ratio=0.3,
            holdout_ratio=0.3,
        )
