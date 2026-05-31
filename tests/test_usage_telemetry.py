from __future__ import annotations

from decimal import Decimal

from prism_rtl.experiments.telemetry import format_duration, summarize_run_usage


def test_usage_summary_groups_provider_models_and_estimates_configured_cost() -> None:
    summary = summarize_run_usage(
        run_id="run-usage",
        runtime_seconds=3723.4,
        telemetry_events=[
            {
                "event": "model_call",
                "payload": {
                    "provider": "openai",
                    "model": "gpt-test",
                    "usage": {
                        "input_tokens": 1000,
                        "output_tokens": 200,
                        "total_tokens": 1200,
                        "cached_tokens": 300,
                        "reasoning_tokens": 25,
                    },
                },
            },
            {
                "event": "model_call",
                "payload": {
                    "provider": "anthropic",
                    "model": "claude-test",
                    "usage": {
                        "input_tokens": 500,
                        "output_tokens": 50,
                        "cache_creation_input_tokens": 100,
                        "cache_read_input_tokens": 400,
                    },
                },
            },
            {"event": "tool_evidence", "payload": {"usage": {"input_tokens": 9999}}},
        ],
        price_table={
            "openai/gpt-test": {
                "input_per_mtok": Decimal("2"),
                "output_per_mtok": Decimal("10"),
                "cached_input_per_mtok": Decimal("0.2"),
            },
            "anthropic/claude-test": {
                "input_per_mtok": Decimal("3"),
                "output_per_mtok": Decimal("15"),
                "cache_creation_input_per_mtok": Decimal("3.75"),
                "cache_read_input_per_mtok": Decimal("0.3"),
            },
        },
    )

    assert summary.runtime_display == "1h 2m 3s"
    assert summary.model_call_count == 2
    assert summary.totals.input_tokens == 1500
    assert summary.totals.billable_input_tokens == 1200
    assert summary.totals.output_tokens == 250
    assert summary.totals.cached_tokens == 300
    assert summary.totals.cache_creation_input_tokens == 100
    assert summary.totals.cache_read_input_tokens == 400
    assert summary.totals.reasoning_tokens == 25
    assert summary.estimated_api_cost_usd == "0.006205"
    assert [item.cost_source for item in summary.provider_model_usage] == [
        "configured_price_table",
        "configured_price_table",
    ]


def test_usage_summary_without_price_table_keeps_tokens_for_later_reconciliation() -> None:
    summary = summarize_run_usage(
        run_id="run-no-cost",
        runtime_seconds=2.2,
        telemetry_events=[
            {
                "event": "model_call",
                "payload": {
                    "provider": "fake",
                    "model": "deterministic",
                    "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
                },
            }
        ],
    )

    assert summary.runtime_display == "2s"
    assert summary.estimated_api_cost_usd is None
    assert summary.cost_source == "not_configured"
    assert "No PRISM price table was configured" in " ".join(summary.notes)


def test_format_duration_uses_human_readable_units() -> None:
    assert format_duration(59.4) == "59s"
    assert format_duration(61) == "1m 1s"
    assert format_duration(3661) == "1h 1m 1s"
