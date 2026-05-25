from __future__ import annotations

import json
from pathlib import Path

import pytest

from prism_rtl.cli import main
from prism_rtl.datasets.splits import split_benchmark_manifest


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
    assert payload["claim_readiness"]["paper_claimable"] is False


def test_cli_bench_run_accepts_split_filter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    split_run = split_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path="benchmarks/sources.yaml",
        lock_path="benchmarks/lock.yaml",
        run_root=tmp_path / "splits",
    )

    result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/professor_seed.yaml",
            "--split-manifest",
            split_run.split_manifest_path,
            "--split",
            "holdout",
            "--dry-run",
            "--run-root",
            str(tmp_path / "runs"),
            "--max-candidates",
            "1",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["manifest_id"] == "professor_seed"
    assert payload["selected_split"] == "holdout"
    assert payload["attempted_cases"] == 0
    assert payload["skipped_cases"] == 1
    assert payload["rows"][0]["case_id"] == "machsuite/gemm/blocked"
    assert payload["rows"][0]["prism_result"]["status"] == "not_attempted"


def test_cli_memory_list_initializes_base_version(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory_db = tmp_path / "memory.sqlite"

    result = main(["memory", "list", "--memory-db", memory_db.as_posix()])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["memory_db_path"] == memory_db.as_posix()
    assert payload["base_version_id"] == 1
    assert payload["versions"][0]["label"] == "base-empty"


def test_cli_tools_doctor_open_reports_gate_scopes(capsys: pytest.CaptureFixture[str]) -> None:
    result = main(["tools", "doctor", "--open"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert [(row["tool"], row["gate_level"]) for row in payload["tools"]] == [
        ("verilator", "compile"),
        ("iverilog", "compile"),
        ("vvp", "sim_gold"),
        ("yosys", "synth"),
    ]
    assert {row["tool_flow"] for row in payload["tools"]} == {"open"}


def test_cli_evolve_propose_and_eval_skip_regression(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = tmp_path / "runs" / "run-a"
    run_dir.mkdir(parents=True)
    (run_dir / "episode.json").write_text(
        json.dumps(
            {
                "run_id": "run-a",
                "candidates": [
                    {
                        "candidate_id": "cand-a",
                        "review": {"verdict": "pass"},
                        "evidence": [{"status": "fake-only"}],
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    propose_result = main(
        [
            "evolve",
            "propose",
            str(tmp_path / "runs"),
            "--output-dir",
            str(tmp_path / "proposals"),
        ]
    )
    proposed = json.loads(capsys.readouterr().out)
    proposal_path = proposed["proposal_paths"][0]

    eval_result = main(["evolve", "eval", proposal_path, "--skip-regression"])
    evaluated = json.loads(capsys.readouterr().out)

    assert propose_result == 0
    assert eval_result == 0
    assert Path(proposal_path).exists()
    assert evaluated["passed"] is True
    assert evaluated["skipped_regression"] is True
