from __future__ import annotations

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
