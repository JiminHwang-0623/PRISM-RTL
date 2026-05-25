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
