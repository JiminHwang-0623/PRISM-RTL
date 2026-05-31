from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class ModelUsageTotalsIR(PrismBaseModel):
    input_tokens: int = Field(default=0, ge=0)
    billable_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    cache_creation_input_tokens: int = Field(default=0, ge=0)
    cache_read_input_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)


class ProviderUsageSummaryIR(PrismBaseModel):
    provider: str
    model: str
    call_count: int = Field(default=0, ge=0)
    usage: ModelUsageTotalsIR = Field(default_factory=ModelUsageTotalsIR)
    estimated_cost_usd: str | None = None
    cost_source: str = "not_configured"


class RunUsageSummaryIR(PrismBaseModel):
    run_id: str
    runtime_seconds: float = Field(ge=0)
    runtime_display: str
    model_call_count: int = Field(default=0, ge=0)
    provider_model_usage: list[ProviderUsageSummaryIR] = Field(default_factory=list)
    totals: ModelUsageTotalsIR = Field(default_factory=ModelUsageTotalsIR)
    estimated_api_cost_usd: str | None = None
    cost_source: str = "not_configured"
    notes: list[str] = Field(default_factory=list)


PriceTable = Mapping[str, Mapping[str, Decimal]]


def summarize_run_usage(
    *,
    run_id: str,
    runtime_seconds: float,
    telemetry_events: Iterable[Mapping[str, Any]],
    price_table: PriceTable | None = None,
) -> RunUsageSummaryIR:
    grouped: dict[tuple[str, str], ProviderUsageSummaryIR] = {}
    totals = ModelUsageTotalsIR()
    for event in telemetry_events:
        if event.get("event") != "model_call":
            continue
        payload = event.get("payload")
        if not isinstance(payload, Mapping):
            continue
        provider = _string(payload.get("provider"), default="unknown")
        model = _string(payload.get("model"), default="unknown")
        key = (provider, model)
        if key not in grouped:
            grouped[key] = ProviderUsageSummaryIR(provider=provider, model=model)
        usage = _usage_totals(payload.get("usage"))
        grouped[key].call_count += 1
        grouped[key].usage = _add_usage(grouped[key].usage, usage)
        totals = _add_usage(totals, usage)

    cost_source = "not_configured"
    estimated_total: Decimal | None = None
    for summary in grouped.values():
        cost = _estimate_cost(summary.provider, summary.model, summary.usage, price_table)
        if cost is None:
            continue
        summary.estimated_cost_usd = _money(cost)
        summary.cost_source = "configured_price_table"
        cost_source = "configured_price_table"
        estimated_total = (estimated_total or Decimal("0")) + cost

    notes = [
        "Token usage is captured from provider responses when available.",
        (
            "Dollar cost requires PRISM pricing configuration or later reconciliation "
            "with provider admin usage/cost APIs."
        ),
    ]
    if price_table is None:
        notes.append("No PRISM price table was configured for this run.")

    return RunUsageSummaryIR(
        run_id=run_id,
        runtime_seconds=round(runtime_seconds, 3),
        runtime_display=format_duration(runtime_seconds),
        model_call_count=sum(summary.call_count for summary in grouped.values()),
        provider_model_usage=sorted(
            grouped.values(),
            key=lambda summary: (summary.provider, summary.model),
        ),
        totals=totals,
        estimated_api_cost_usd=_money(estimated_total) if estimated_total is not None else None,
        cost_source=cost_source,
        notes=notes,
    )


def format_duration(seconds: float) -> str:
    total_seconds = max(round(seconds), 0)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _usage_totals(raw_usage: object) -> ModelUsageTotalsIR:
    if not isinstance(raw_usage, Mapping):
        return ModelUsageTotalsIR()
    input_tokens = _int(raw_usage.get("input_tokens"))
    output_tokens = _int(raw_usage.get("output_tokens"))
    total_tokens = _int(raw_usage.get("total_tokens"))
    cached_tokens = _int(raw_usage.get("cached_tokens"))
    cache_creation = _int(raw_usage.get("cache_creation_input_tokens"))
    cache_read = _int(raw_usage.get("cache_read_input_tokens"))
    reasoning_tokens = _int(raw_usage.get("reasoning_tokens"))
    if total_tokens == 0:
        total_tokens = input_tokens + output_tokens + cache_creation + cache_read
    billable_input_tokens = input_tokens
    if cache_read == 0 and cached_tokens:
        billable_input_tokens = max(input_tokens - cached_tokens, 0)
    return ModelUsageTotalsIR(
        input_tokens=input_tokens,
        billable_input_tokens=billable_input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        cached_tokens=cached_tokens,
        cache_creation_input_tokens=cache_creation,
        cache_read_input_tokens=cache_read,
        reasoning_tokens=reasoning_tokens,
    )


def _add_usage(left: ModelUsageTotalsIR, right: ModelUsageTotalsIR) -> ModelUsageTotalsIR:
    return ModelUsageTotalsIR(
        input_tokens=left.input_tokens + right.input_tokens,
        billable_input_tokens=left.billable_input_tokens + right.billable_input_tokens,
        output_tokens=left.output_tokens + right.output_tokens,
        total_tokens=left.total_tokens + right.total_tokens,
        cached_tokens=left.cached_tokens + right.cached_tokens,
        cache_creation_input_tokens=(
            left.cache_creation_input_tokens + right.cache_creation_input_tokens
        ),
        cache_read_input_tokens=left.cache_read_input_tokens + right.cache_read_input_tokens,
        reasoning_tokens=left.reasoning_tokens + right.reasoning_tokens,
    )


def _estimate_cost(
    provider: str,
    model: str,
    usage: ModelUsageTotalsIR,
    price_table: PriceTable | None,
) -> Decimal | None:
    if price_table is None:
        return None
    model_prices = price_table.get(f"{provider}/{model}") or price_table.get(model)
    if model_prices is None:
        return None
    total = Decimal("0")
    total += _mtok_cost(usage.billable_input_tokens, model_prices.get("input_per_mtok"))
    total += _mtok_cost(usage.output_tokens, model_prices.get("output_per_mtok"))
    total += _mtok_cost(usage.cached_tokens, model_prices.get("cached_input_per_mtok"))
    total += _mtok_cost(
        usage.cache_creation_input_tokens,
        model_prices.get("cache_creation_input_per_mtok"),
    )
    total += _mtok_cost(
        usage.cache_read_input_tokens,
        model_prices.get("cache_read_input_per_mtok"),
    )
    return total


def _mtok_cost(tokens: int, rate: Decimal | None) -> Decimal:
    if rate is None or tokens == 0:
        return Decimal("0")
    return Decimal(tokens) * rate / Decimal(1_000_000)


def _money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))


def _int(value: object) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def _string(value: object, *, default: str) -> str:
    return value if isinstance(value, str) and value else default
