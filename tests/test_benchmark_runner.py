from __future__ import annotations

import json
from pathlib import Path

from prism_rtl.config import RunConfig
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
    assert matrix["rows"][0]["case_id"] == "gcd"
    assert matrix["rows"][0]["direct_baseline"]["status"] == "weak_success"
    assert matrix["rows"][0]["prism_result"]["status"] == "weak_success"
    assert matrix["rows"][0]["prism_result"]["max_gate"] == "sim_gold"
    assert "raw_success_prism_no_gain" in matrix["rows"][0]["comparison_class"]
    assert "## Success Matrix" in report
    assert "weak_success" in report
    assert "<table>" in report_html
    assert 'class="status-weak_success"' in report_html
