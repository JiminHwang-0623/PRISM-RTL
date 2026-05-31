from __future__ import annotations

from pathlib import Path

import pytest

from prism_rtl.cli import main
from prism_rtl.experiments.comparison import compare_first_experiment_runs
from prism_rtl.experiments.reports import (
    BenchmarkClaimReadinessIR,
    BenchmarkReportIR,
    GenericAgentBaselineOutcomeIR,
    MatrixOutcomeIR,
    ModelTelemetrySummaryIR,
    PrismAblationOutcomeIR,
    SuccessMatrixRowIR,
)
from prism_rtl.experiments.telemetry import (
    ModelUsageTotalsIR,
    ProviderUsageSummaryIR,
    RunUsageSummaryIR,
)


def test_first_experiment_comparison_combines_required_axes_and_usage(
    tmp_path: Path,
) -> None:
    openai_run = _write_benchmark_run(tmp_path, provider="openai", include_generic=True)
    anthropic_run = _write_benchmark_run(tmp_path, provider="anthropic", include_generic=False)
    output_dir = tmp_path / "comparison"

    result = compare_first_experiment_runs(
        [openai_run, anthropic_run],
        output_dir=output_dir,
    )

    case = result.cases[0]
    first_axes = {axis.axis: axis for axis in case.first_experiment_axes}
    direct_axes = {axis.axis: axis for axis in case.direct_ablation_axes}
    prism_ablation_axes = {axis.axis: axis for axis in case.prism_ablation_axes}
    report = Path(result.report_path or "").read_text(encoding="utf-8")

    assert result.ready_for_first_experiment_claim is True
    assert result.paper_claimable_prism_axes is True
    assert result.blockers == []
    assert set(first_axes) == {"codex", "claude-code", "prism-openai", "prism-anthropic"}
    assert set(direct_axes) == {"direct-openai", "direct-anthropic"}
    assert set(prism_ablation_axes) == {
        "prism-without-plan-openai",
        "prism-without-plan-anthropic",
        "prism-without-repair-openai",
        "prism-without-repair-anthropic",
    }
    assert first_axes["prism-openai"].usage_summary is not None
    assert first_axes["prism-openai"].usage_summary.runtime_display == "1m 4s"
    assert first_axes["prism-openai"].usage_summary.estimated_api_cost_usd == "0.123456"
    assert first_axes["codex"].runtime_seconds == 3.25
    assert Path(result.comparison_path or "").exists()
    assert Path(result.report_html_path or "").exists()
    assert "`prism-openai`" in report
    assert "`prism-without-plan-openai`" in report
    assert "`0.123456`" in report
    assert "`prism-local`" in report


def test_first_experiment_comparison_blocks_missing_provider_axis(
    tmp_path: Path,
) -> None:
    openai_run = _write_benchmark_run(tmp_path, provider="openai", include_generic=True)

    result = compare_first_experiment_runs([openai_run])

    blockers = "\n".join(result.blockers)
    assert result.ready_for_first_experiment_claim is False
    assert result.paper_claimable_prism_axes is False
    assert "missing first-experiment axis prism-anthropic" in blockers
    assert "missing direct model ablation axis direct-anthropic" in blockers
    assert "missing PRISM ablation axis prism-without-plan-anthropic" in blockers


def test_cli_bench_compare_writes_first_experiment_artifacts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    openai_run = _write_benchmark_run(tmp_path, provider="openai", include_generic=True)
    anthropic_run = _write_benchmark_run(tmp_path, provider="anthropic", include_generic=False)
    output_dir = tmp_path / "cli-comparison"

    result = main(
        [
            "bench",
            "compare",
            openai_run.as_posix(),
            anthropic_run.as_posix(),
            "--output-dir",
            output_dir.as_posix(),
        ]
    )

    payload = capsys.readouterr().out

    assert result == 0
    assert "openai-model" in payload
    assert (output_dir / "first_experiment_comparison.json").exists()
    assert (output_dir / "report.md").exists()
    assert (output_dir / "report.html").exists()


def _write_benchmark_run(tmp_path: Path, *, provider: str, include_generic: bool) -> Path:
    run_dir = tmp_path / f"bench-{provider}"
    prism_dir = run_dir / "runs" / f"prism-{provider}"
    direct_dir = run_dir / "runs" / f"direct-{provider}"
    prism_dir.mkdir(parents=True)
    direct_dir.mkdir(parents=True)
    (prism_dir / "report.md").write_text(f"# PRISM {provider}\n", encoding="utf-8")
    (direct_dir / "report.md").write_text(f"# Direct {provider}\n", encoding="utf-8")
    usage = RunUsageSummaryIR(
        run_id=f"prism-{provider}-run",
        runtime_seconds=64.2,
        runtime_display="1m 4s",
        model_call_count=2,
        provider_model_usage=[
            ProviderUsageSummaryIR(
                provider=provider,
                model=f"{provider}-model",
                call_count=2,
                usage=ModelUsageTotalsIR(input_tokens=100, output_tokens=50, total_tokens=150),
                estimated_cost_usd="0.123456",
                cost_source="configured_price_table",
            )
        ],
        totals=ModelUsageTotalsIR(input_tokens=100, output_tokens=50, total_tokens=150),
        estimated_api_cost_usd="0.123456",
        cost_source="configured_price_table",
    )
    (prism_dir / "usage_summary.json").write_text(
        usage.model_dump_json(indent=2) + "\n",
        encoding="utf-8",
    )

    row = SuccessMatrixRowIR(
        case_id="machsuite/aes/aes",
        task_path="benchmarks/tasks/machsuite/aes/aes/task.yaml",
        direct_baseline=_matrix_outcome(
            provider=provider,
            run_id=f"direct-{provider}-run",
            report_path=(direct_dir / "report.md").as_posix(),
            call_count=1,
        ),
        generic_agent_baselines=_generic_baselines(run_dir) if include_generic else [],
        prism_ablations=_prism_ablations(provider, prism_dir),
        prism_result=_matrix_outcome(
            provider=provider,
            run_id=f"prism-{provider}-run",
            report_path=(prism_dir / "report.md").as_posix(),
            call_count=2,
        ),
    )
    report = BenchmarkReportIR(
        manifest_id="professor_seed",
        run_id=f"bench-{provider}-run",
        run_dir=run_dir.as_posix(),
        rows=[row],
        claim_readiness=BenchmarkClaimReadinessIR(paper_claimable=True, attempted_cases=1),
        attempted_cases=1,
    )
    (run_dir / "success_matrix.json").write_text(
        report.model_dump_json(indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "report.md").write_text(f"# Benchmark {provider}\n", encoding="utf-8")
    (run_dir / "report.html").write_text("<h1>Benchmark</h1>\n", encoding="utf-8")
    return run_dir


def _matrix_outcome(
    *,
    provider: str,
    run_id: str,
    report_path: str,
    call_count: int,
) -> MatrixOutcomeIR:
    return MatrixOutcomeIR(
        status="success",
        max_gate="synth",
        evidence_confidence="paper-claimable",
        run_id=run_id,
        report_path=report_path,
        model_telemetry=ModelTelemetrySummaryIR(
            call_count=call_count,
            providers=[provider],
            models=[f"{provider}-model"],
            total_tokens=150,
        ),
    )


def _generic_baselines(run_dir: Path) -> list[GenericAgentBaselineOutcomeIR]:
    return [
        GenericAgentBaselineOutcomeIR(
            baseline="codex",
            status="weak_success",
            run_id="codex-run",
            report_path=(run_dir / "codex-report.md").as_posix(),
            command_configured=True,
            runtime_seconds=3.25,
        ),
        GenericAgentBaselineOutcomeIR(
            baseline="claude-code",
            status="weak_success",
            run_id="claude-code-run",
            report_path=(run_dir / "claude-code-report.md").as_posix(),
            command_configured=True,
            runtime_seconds=4.5,
        ),
    ]


def _prism_ablations(provider: str, prism_dir: Path) -> list[PrismAblationOutcomeIR]:
    return [
        PrismAblationOutcomeIR(
            ablation="prism-without-plan",
            status="weak_success",
            max_gate="synth",
            evidence_confidence="weak",
            run_id=f"without-plan-{provider}-run",
            report_path=(prism_dir / "without-plan-report.md").as_posix(),
            usage_summary_path=(prism_dir / "usage_summary.json").as_posix(),
            runtime_seconds=8.5,
            runtime_display="8s",
            model_telemetry=ModelTelemetrySummaryIR(
                call_count=1,
                providers=[provider],
                models=[f"{provider}-model"],
            ),
        ),
        PrismAblationOutcomeIR(
            ablation="prism-without-repair",
            status="success",
            max_gate="synth",
            evidence_confidence="paper-claimable",
            run_id=f"without-repair-{provider}-run",
            report_path=(prism_dir / "without-repair-report.md").as_posix(),
            usage_summary_path=(prism_dir / "usage_summary.json").as_posix(),
            runtime_seconds=12.0,
            runtime_display="12s",
            model_telemetry=ModelTelemetrySummaryIR(
                call_count=2,
                providers=[provider],
                models=[f"{provider}-model"],
            ),
        ),
    ]
