from __future__ import annotations

from pathlib import Path

from prism_rtl.config import RunConfig
from prism_rtl.experiments.baselines import BaselineResultIR
from prism_rtl.experiments.reports import (
    benchmark_claim_readiness,
    model_telemetry_from_events,
    success_matrix_row,
)
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.team_leader import TeamLeader
from prism_rtl.ir.episode import CandidateEpisodeIR, CandidateReviewIR
from prism_rtl.ir.evidence import ToolRunEvidenceIR
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanIR, PipelineStageIR
from prism_rtl.ir.program import ProgramAnalysisIR
from prism_rtl.ir.transaction import HarnessStateIR
from prism_rtl.reports.html import render_html
from prism_rtl.reports.markdown import render_run_report


def test_report_states_fake_evidence_scope(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")
    result = TeamLeader(RunConfig(provider="fake", dry_run=True, run_root=str(tmp_path))).run(task)

    with open(result.report_path, encoding="utf-8") as handle:
        report = handle.read()

    assert "Fake tool evidence validates harness plumbing only" in report
    assert "<unknown>" not in report
    assert "verify/golden_vectors.json" in report
    assert "verify/tb_prism_gcd.sv" in report


def test_report_states_current_non_fake_evidence_scope() -> None:
    task = load_task("examples/gcd/task.yaml")
    analysis = ProgramAnalysisIR(task_id="gcd", language="python", source_hashes={})
    plan = MicroarchitecturePlanIR(
        candidate_id="gcd-open",
        task_id="gcd",
        summary="iterative",
        pipeline_stages=[
            PipelineStageIR(stage_id="s0", operations=["mod"], latency_cycles=1),
        ],
    )
    evidence = ToolRunEvidenceIR(
        run_id="run-open",
        candidate_id="gcd-open",
        tool_flow="open",
        tool_name="vvp",
        gate_level="sim_gold",
        command=["vvp", "sim.out"],
        cwd="/tmp",
        timeout_seconds=60,
        return_code=0,
        verdict="pass",
        status="current",
        log_digest="abc123",
    )
    state = HarnessStateIR(
        run_id="run-open",
        task_id="gcd",
        task_hash="task-hash",
        accepted_analysis=analysis,
    )
    report = render_run_report(
        task,
        state,
        [
            CandidateEpisodeIR(
                run_id="run-open",
                candidate_id="gcd-open",
                analysis=analysis,
                plan=plan,
                evidence=[evidence],
                review=CandidateReviewIR(
                    candidate_id="gcd-open",
                    verdict="pass",
                    evidence_confidence="weak",
                ),
            )
        ],
    )

    assert "Current non-fake tool evidence is present for `open:vvp@sim_gold`." in report
    assert "Fake tool evidence validates harness plumbing only" not in report
    assert "not paper-claimable PPA or timing proof" in report


def test_html_report_renderer_escapes_and_renders_tables() -> None:
    html = render_html(
        "\n".join(
            [
                "# Dangerous <Title>",
                "",
                "| Case | Status |",
                "| --- | --- |",
                "| `gcd` | `weak_success` |",
            ]
        ),
        title="PRISM <Report>",
    )

    assert "<title>PRISM &lt;Report&gt;</title>" in html
    assert "Dangerous &lt;Title&gt;" in html
    assert "<table>" in html
    assert 'class="status-weak_success"' in html


def test_model_telemetry_summary_redacts_to_provider_model_schema_usage() -> None:
    summary = model_telemetry_from_events(
        [
            {
                "event": "tool_evidence",
                "payload": {
                    "provider": "not-a-model-provider",
                    "usage": {"total_tokens": 999},
                },
            },
            {
                "event": "model_call",
                "payload": {
                    "provider": "openai",
                    "model": "gpt-test",
                    "prompt_profile_version": "openai-program-analyzer-v1",
                    "schema_name": "ProgramAnalysisIR",
                    "request_id": "req_123",
                    "usage": {
                        "input_tokens": 11,
                        "output_tokens": 7,
                        "total_tokens": 18,
                        "cached_tokens": 3,
                    },
                    "raw_prompt": "must not be copied",
                },
            },
            {
                "event": "model_call",
                "payload": {
                    "provider": "openai",
                    "model": "gpt-test",
                    "prompt_profile_version": "openai-planner-v1",
                    "schema_name": "MicroarchitecturePlanSetIR",
                    "request_id": None,
                    "usage": {
                        "input_tokens": 13,
                        "output_tokens": 5,
                        "total_tokens": 18,
                    },
                    "api_key": "must not be copied",
                },
            },
        ]
    )

    assert summary.call_count == 2
    assert summary.providers == ["openai"]
    assert summary.models == ["gpt-test"]
    assert summary.prompt_profile_versions == [
        "openai-planner-v1",
        "openai-program-analyzer-v1",
    ]
    assert summary.schema_names == ["MicroarchitecturePlanSetIR", "ProgramAnalysisIR"]
    assert summary.input_tokens == 24
    assert summary.output_tokens == 12
    assert summary.total_tokens == 36
    assert summary.cached_tokens == 3
    assert summary.request_ids_observed == 1
    assert "api_key" not in summary.model_dump_json()
    assert "raw_prompt" not in summary.model_dump_json()


def test_success_matrix_max_gate_ignores_skipped_evidence() -> None:
    task = load_task("examples/gcd/task.yaml")

    row = success_matrix_row(
        task_path="examples/gcd/task.yaml",
        task=task,
        direct_baseline=BaselineResultIR(
            case_id="gcd",
            baseline="direct_prompt",
            status="not_attempted",
        ),
        prism_run={"verdict": "pass"},
        episode={
            "candidates": [
                {
                    "evidence": [
                        {"gate_level": "compile", "status": "current", "verdict": "pass"},
                        {"gate_level": "sim_gold", "status": "current", "verdict": "pass"},
                        {"gate_level": "synth", "status": "skipped", "verdict": "skip"},
                    ]
                }
            ]
        },
    )

    assert row.prism_result.max_gate == "sim_gold"


def test_benchmark_claim_readiness_blocks_weak_evidence() -> None:
    task = load_task("examples/gcd/task.yaml")
    row = success_matrix_row(
        task_path="examples/gcd/task.yaml",
        task=task,
        direct_baseline=BaselineResultIR(
            case_id="gcd",
            baseline="direct_prompt",
            status="weak_success",
            max_gate="sim_gold",
            evidence_confidence="weak",
            run_id="baseline-run",
            model_call_count=1,
            model_providers=["openai"],
            models=["gpt-test"],
            schema_names=["DirectRTLModelOutputIR"],
        ),
        prism_run={"verdict": "pass"},
        episode={
            "candidates": [
                {
                    "evidence": [
                        {"gate_level": "sim_gold", "status": "current", "verdict": "pass"},
                    ]
                }
            ]
        },
    )

    readiness = benchmark_claim_readiness([row])

    assert readiness.paper_claimable is False
    assert readiness.weak_success_cases == 1
    assert readiness.direct_baseline_attempted_cases == 1
    assert "gcd: PRISM reached sim_gold with weak evidence." in readiness.blockers


def test_success_matrix_treats_paper_backend_with_supporting_current_evidence_as_claimable() -> (
    None
):
    task = load_task("examples/gcd/task.yaml")

    row = success_matrix_row(
        task_path="examples/gcd/task.yaml",
        task=task,
        direct_baseline=BaselineResultIR(
            case_id="gcd",
            baseline="direct_prompt",
            status="success",
            max_gate="timing",
            evidence_confidence="paper-claimable",
            run_id="baseline-run",
            model_call_count=1,
            model_providers=["openai"],
            models=["gpt-test"],
            schema_names=["DirectRTLModelOutputIR"],
        ),
        prism_run={"verdict": "pass", "run_id": "prism-run"},
        episode={
            "candidates": [
                {
                    "evidence": [
                        {"gate_level": "compile", "status": "current", "verdict": "pass"},
                        {"gate_level": "sim_gold", "status": "current", "verdict": "pass"},
                        {"gate_level": "synth", "status": "paper-claimable", "verdict": "pass"},
                        {"gate_level": "equiv", "status": "paper-claimable", "verdict": "pass"},
                        {"gate_level": "timing", "status": "paper-claimable", "verdict": "pass"},
                    ]
                }
            ]
        },
    )

    readiness = benchmark_claim_readiness([row])

    assert row.prism_result.status == "success"
    assert row.prism_result.max_gate == "timing"
    assert row.prism_result.evidence_confidence == "paper-claimable"
    assert readiness.paper_claimable is True
    assert readiness.paper_claimable_cases == 1
    assert readiness.blockers == []
