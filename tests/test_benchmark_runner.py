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
    assert matrix["rows"][0]["prepared_input"]["ready"] is True
    assert matrix["rows"][0]["prepared_input"]["source_hash_count"] == 1
    assert matrix["rows"][0]["prepared_input"]["contract_hash"] is not None
    assert Path(matrix["rows"][0]["prepared_input"]["artifact_path"]).exists()
    assert matrix["rows"][0]["direct_baseline"]["status"] == "weak_success"
    assert [item["baseline"] for item in matrix["rows"][0]["generic_agent_baselines"]] == [
        "codex",
        "claude-code",
    ]
    assert {item["status"] for item in matrix["rows"][0]["generic_agent_baselines"]} == {
        "not_attempted"
    }
    assert [item["ablation"] for item in matrix["rows"][0]["prism_ablations"]] == [
        "prism-without-plan",
        "prism-without-repair",
    ]
    assert {item["status"] for item in matrix["rows"][0]["prism_ablations"]} == {"not_attempted"}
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
    assert matrix["claim_readiness"]["generic_agent_baseline_attempted_cases"] == 0
    assert matrix["claim_readiness"]["prism_ablation_attempted_cases"] == 0
    assert "raw_success_prism_no_gain" in matrix["rows"][0]["comparison_class"]
    assert "## Success Matrix" in report
    assert "## Prepared Inputs" in report
    assert "Generic agents" in report
    assert "Direct gate" in report
    assert "PRISM evidence" in report
    assert "## Direct Baseline Telemetry" in report
    assert "## Generic Coding-Agent Baselines" in report
    assert "## PRISM Ablations" in report
    assert "## Model Telemetry" in report
    assert "## Claim Readiness" in report
    assert "## Case Artifacts" in report
    assert "| `gcd` | `unsplit` | `n/a` |" in report
    assert "| `gcd` | `2` | `fake` | `deterministic` |" in report
    assert "weak_success" in report
    assert "Direct report:" in report
    assert "Generic agent reports:" in report
    assert "PRISM report:" in report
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
    generic = matrix["rows"][0]["generic_agent_baselines"]
    ablations = matrix["rows"][0]["prism_ablations"]
    direct_report_relative = (
        Path(direct["report_path"]).relative_to(Path(result.run_dir)).as_posix()
    )
    prism_report_relative = (
        Path(matrix["rows"][0]["prism_result"]["report_path"])
        .relative_to(Path(result.run_dir))
        .as_posix()
    )

    assert matrix["run_dir"] == result.run_dir
    assert direct["status"] == "weak_success"
    assert [item["baseline"] for item in generic] == ["codex", "claude-code"]
    assert all(item["status"] == "not_attempted" for item in generic)
    assert all(Path(item["report_path"]).exists() for item in generic)
    assert [item["ablation"] for item in ablations] == [
        "prism-without-plan",
        "prism-without-repair",
    ]
    assert {item["status"] for item in ablations} == {"weak_success"}
    assert {item["model_telemetry"]["call_count"] for item in ablations} == {1, 2}
    assert all(Path(item["report_path"]).exists() for item in ablations)
    assert direct["max_gate"] == "sim_gold"
    assert direct["run_id"] is not None
    assert Path(direct["report_path"]).exists()
    assert direct["model_telemetry"]["call_count"] == 1
    assert direct["model_telemetry"]["providers"] == ["fake"]
    assert direct["model_telemetry"]["schema_names"] == ["DirectRTLModelOutputIR"]
    assert matrix["claim_readiness"]["direct_baseline_attempted_cases"] == 1
    assert matrix["claim_readiness"]["generic_agent_baseline_attempted_cases"] == 0
    assert matrix["claim_readiness"]["prism_ablation_attempted_cases"] == 2
    assert "| `gcd` | `1` | `fake` | `deterministic` |" in report
    assert f"Direct report: `{direct_report_relative}`" in report
    assert f"PRISM report: `{prism_report_relative}`" in report
    assert "PRISM ablation reports:" in report
    assert tmp_path.as_posix() not in report


def test_benchmark_manifest_run_filters_split_and_records_skips(tmp_path: Path) -> None:
    sources_path = _write_sources_with_clone_root(tmp_path, tmp_path / "missing-external")
    split_run = split_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path=sources_path,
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
    sources_path = _write_sources_with_clone_root(tmp_path, tmp_path / "missing-external")
    split_run = split_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path=sources_path,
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


def test_benchmark_manifest_run_preserves_ready_external_case_metadata(
    tmp_path: Path,
) -> None:
    kernel = tmp_path / "external" / "toybench" / "kernels" / "toy"
    kernel.mkdir(parents=True)
    (kernel / "kernel.c").write_text("int toy(int x) { return x; }\n", encoding="utf-8")
    task_path = tmp_path / "toy_task.yaml"
    task_path.write_text(
        "\n".join(
            [
                "task_id: toybench_toy",
                "name: Toy external kernel",
                "language: c",
                "sources:",
                f"  - {(kernel / 'kernel.c').as_posix()}",
                "reference:",
                f"  path: {(kernel / 'kernel.c').as_posix()}",
                '  runner: "cc kernel.c && ./a.out"',
                "  determinism: external",
                "hardware_contract:",
                "  top_module: prism_toybench_toy",
                "  interface_protocol: start_done",
                "  input_ports:",
                "    - {name: in_value, width: 8, direction: input}",
                "  output_ports:",
                "    - {name: result, width: 8, direction: output}",
                "  latency:",
                "    kind: fixed",
                "    cycles: 1",
                "  throughput:",
                "    initiation_interval: 1",
                "  test_vectors:",
                "    - {in_value: 7, result: 7}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    sources_path = tmp_path / "sources.yaml"
    sources_path.write_text(
        "\n".join(
            [
                f"clone_root: {(tmp_path / 'external').as_posix()}",
                "sources:",
                "  toybench:",
                "    url: https://example.invalid/toybench.git",
                "    license_note: Local test fixture.",
                "    citation: Local test fixture.",
                "    priority: 1",
                "    selected:",
                "      - kernels/toy",
                "",
            ]
        ),
        encoding="utf-8",
    )
    manifest_path = tmp_path / "manifest.yaml"
    manifest_path.write_text(
        "\n".join(
            [
                "manifest_id: external_ready",
                "cases: []",
                "external_cases:",
                "  - toybench/kernels/toy",
                "external_tasks:",
                f"  toybench/kernels/toy: {task_path.as_posix()}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    lock_path = tmp_path / "lock.yaml"
    lock_path.write_text(
        "\n".join(["sources:", "  toybench:", "    revision: test-revision-123", ""]),
        encoding="utf-8",
    )
    split_run = split_benchmark_manifest(
        manifest_path,
        sources_path=sources_path,
        lock_path=lock_path,
        run_root=tmp_path / "splits",
    )

    result = run_benchmark_manifest(
        manifest_path,
        RunConfig(provider="fake", dry_run=True, run_root=str(tmp_path / "runs")),
        split_manifest_path=split_run.split_manifest_path,
    )

    matrix = json.loads(Path(result.success_matrix_path).read_text(encoding="utf-8"))
    assert matrix["attempted_cases"] == 1
    assert matrix["rows"][0]["case_id"] == "toybench/kernels/toy"
    assert matrix["rows"][0]["task_path"] == task_path.as_posix()
    assert matrix["rows"][0]["prepared_input"]["ready"] is True
    assert matrix["rows"][0]["prepared_input"]["source_hash_count"] == 1
    assert matrix["rows"][0]["prepared_input"]["data_hash_count"] == 0
    assert Path(matrix["rows"][0]["prepared_input"]["artifact_path"]).exists()
    assert matrix["rows"][0]["source_status"]["upstream_available"] is True
    assert matrix["rows"][0]["source_status"]["license_checked"] is False
    assert matrix["rows"][0]["source_status"]["source_commit"] == "test-revision-123"
    assert matrix["rows"][0]["prism_result"]["status"] == "weak_success"


def test_benchmark_manifest_run_requires_split_manifest_for_split(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="--split requires --split-manifest"):
        run_benchmark_manifest(
            "benchmarks/manifests/professor_seed.yaml",
            RunConfig(provider="fake", dry_run=True, run_root=str(tmp_path)),
            split="train",
        )


def _write_sources_with_clone_root(tmp_path: Path, clone_root: Path) -> Path:
    sources_path = tmp_path / "sources.yaml"
    sources_path.write_text(
        Path("benchmarks/sources.yaml")
        .read_text(encoding="utf-8")
        .replace("clone_root: benchmarks/external", f"clone_root: {clone_root.as_posix()}"),
        encoding="utf-8",
    )
    return sources_path
