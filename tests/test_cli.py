from __future__ import annotations

import json
from pathlib import Path

import pytest

from prism_rtl.cli import main


def test_cli_help_builds_all_nested_parsers(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    captured = capsys.readouterr()
    assert exc.value.code == 0
    assert "PRISM-RTL program-to-RTL harness" in captured.out


def test_cli_bench_fetch_dry_run(capsys: pytest.CaptureFixture[str]) -> None:
    result = main(
        [
            "bench",
            "fetch",
            "benchmarks/sources.yaml",
            "--dest",
            "benchmarks/external",
            "--dry-run",
        ]
    )

    captured = capsys.readouterr()
    assert result == 0
    assert "machsuite" in captured.out


def test_cli_bench_import_writes_metadata_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = main(
        [
            "bench",
            "import",
            "benchmarks/manifests/professor_seed.yaml",
            "--sources",
            "benchmarks/sources.yaml",
            "--lock",
            "benchmarks/lock.yaml",
            "--run-root",
            str(tmp_path),
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["manifest_id"] == "professor_seed"
    assert payload["summary"]["ready_cases"] == 3
    assert payload["summary"]["pending_cases"] == 5
    assert Path(payload["import_manifest_path"]).exists()
    assert Path(payload["report_path"]).exists()
    assert Path(payload["report_html_path"]).exists()


def test_cli_bench_split_writes_split_manifest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = main(
        [
            "bench",
            "split",
            "benchmarks/manifests/professor_seed.yaml",
            "--sources",
            "benchmarks/sources.yaml",
            "--lock",
            "benchmarks/lock.yaml",
            "--run-root",
            str(tmp_path),
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["manifest_id"] == "professor_seed"
    assert payload["summary"]["train_cases"] == 5
    assert payload["summary"]["validation_cases"] == 2
    assert payload["summary"]["holdout_cases"] == 1
    assert Path(payload["split_manifest_path"]).exists()
    assert Path(payload["report_path"]).exists()
    assert Path(payload["report_html_path"]).exists()


def test_cli_bench_run_writes_matrix(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["manifest_id"] == "smoke"
    assert payload["rows"][0]["prism_result"]["status"] == "weak_success"
