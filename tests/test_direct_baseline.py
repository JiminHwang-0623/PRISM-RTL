from __future__ import annotations

import json
from pathlib import Path

from prism_rtl.config import RunConfig
from prism_rtl.experiments.baselines import run_direct_baseline
from prism_rtl.harness.task_loader import load_task


def test_direct_baseline_records_model_tool_and_report_artifacts(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")

    result = run_direct_baseline(
        task,
        RunConfig(provider="fake", dry_run=False, tool_flow="fake", run_root=str(tmp_path)),
    )

    assert result.status == "weak_success"
    assert result.max_gate == "sim_gold"
    assert result.evidence_confidence == "fake-only"
    assert result.run_id is not None
    assert result.report_path is not None
    assert result.model_call_count == 1
    assert result.model_providers == ["fake"]
    assert result.schema_names == ["DirectRTLModelOutputIR"]
    assert "without PRISM program-analysis" in result.notes

    run_dir = Path(result.report_path).parent
    report = Path(result.report_path).read_text(encoding="utf-8")
    telemetry_lines = [
        json.loads(line)
        for line in (run_dir / "telemetry.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    evidence = json.loads((run_dir / "tool_evidence.json").read_text(encoding="utf-8"))

    assert (run_dir / "baseline_result.json").exists()
    assert (run_dir / "model_output.json").exists()
    assert (run_dir / "verification_plan.json").exists()
    assert any(row["event"] == "model_call" for row in telemetry_lines)
    assert any(row["event"] == "tool_evidence" for row in telemetry_lines)
    assert {item["gate_level"] for item in evidence["evidence"]} == {
        "parse",
        "compile",
        "elaborate",
        "sim_gold",
    }
    assert "PRISM-RTL Direct Baseline Report" in report
    assert "Direct raw RTL baseline" in report


def test_fake_direct_baseline_output_preserves_external_task_ports(tmp_path: Path) -> None:
    task = load_task("benchmarks/tasks/machsuite/aes/aes/task.yaml")

    result = run_direct_baseline(
        task,
        RunConfig(provider="fake", dry_run=False, tool_flow="fake", run_root=str(tmp_path)),
    )

    assert result.report_path is not None
    run_dir = Path(result.report_path).parent
    model_output = json.loads((run_dir / "model_output.json").read_text(encoding="utf-8"))
    content = model_output["files"][0]["content"]
    assert "module prism_machsuite_aes256_ecb" in content
    assert "input logic start" in content
    assert "input logic [255:0] key" in content
    assert "input logic [127:0] block_in" in content
    assert "output logic done" in content
    assert "output logic [127:0] block_out" in content
