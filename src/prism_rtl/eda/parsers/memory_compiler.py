from __future__ import annotations

import re

from prism_rtl.eda.parsers.base import (
    MetricValue,
    bool_metric,
    build_report,
    count_messages,
    extract_standard_messages,
    failure_hint_from_messages,
)
from prism_rtl.ir.eda import EdaParsedReportIR, EdaReportKind, EdaReportVerdict

_STRING_PATTERNS = {
    "macro_name": re.compile(
        r"\b(?:macro|memory|sram)\s+(?:name|cell|instance)\s*[:=]\s*([A-Za-z0-9_.\-/]+)",
        re.IGNORECASE,
    ),
    "port_configuration": re.compile(
        r"\b(?:ports?|port\s+configuration)\s*[:=]\s*([A-Za-z0-9_+\-/]+)",
        re.IGNORECASE,
    ),
}
_INTEGER_PATTERNS = {
    "depth": re.compile(
        r"\b(?:depth|words?|word\s+depth|num\s+words)\s*[:=]\s*(\d+)",
        re.IGNORECASE,
    ),
    "width": re.compile(
        r"\b(?:width|bits?|word\s+width|data\s+width)\s*[:=]\s*(\d+)",
        re.IGNORECASE,
    ),
    "banks": re.compile(r"\bbanks?\s*[:=]\s*(\d+)", re.IGNORECASE),
    "mux": re.compile(r"\bmux\s*[:=]\s*(\d+)", re.IGNORECASE),
}
_FLOAT_PATTERNS = {
    "macro_area": re.compile(
        r"\b(?:macro\s+area|total\s+area|area)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)",
        re.IGNORECASE,
    ),
    "access_time_ns": re.compile(
        r"\baccess\s+time\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)\s*ns\b",
        re.IGNORECASE,
    ),
    "cycle_time_ns": re.compile(
        r"\bcycle\s+time\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)\s*ns\b",
        re.IGNORECASE,
    ),
    "leakage_power_mw": re.compile(
        r"\bleakage\s+(?:power)?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)\s*mw\b",
        re.IGNORECASE,
    ),
}
_SUCCESS_RE = re.compile(
    r"\b(?:generation|compile|compiler|macro)\b.*\b(?:completed|succeeded|successful|generated)\b",
    re.IGNORECASE,
)


def parse_memory_compiler_report(
    content: str,
    *,
    source_label: str,
    report_kind: EdaReportKind = "area_report",
    source_path: str | None = None,
) -> EdaParsedReportIR:
    messages = extract_standard_messages(content)
    metrics: dict[str, MetricValue] = {
        "warning_count": count_messages(messages, "warning"),
        "error_count": count_messages(messages, "error"),
        "fatal_count": count_messages(messages, "fatal"),
    }
    metrics.update(_extract_string_metrics(content))
    metrics.update(_extract_integer_metrics(content))
    metrics.update(_extract_float_metrics(content))

    if "depth" in metrics and "width" in metrics:
        metrics["capacity_bits"] = int(metrics["depth"]) * int(metrics["width"])
    generated = bool(_SUCCESS_RE.search(content))
    metrics["macro_generated"] = bool_metric(generated)

    if metrics["error_count"] or metrics["fatal_count"]:
        verdict: EdaReportVerdict = "fail"
        failure_hint = failure_hint_from_messages(messages)
    elif generated or {"macro_name", "depth", "width"} <= set(metrics):
        verdict = "pass"
        failure_hint = None
    else:
        verdict = "unknown"
        failure_hint = None

    return build_report(
        tool_family="memory_compiler",
        report_kind=report_kind,
        source_label=source_label,
        source_path=source_path,
        content=content,
        metrics=metrics,
        messages=messages,
        verdict=verdict,
        failure_hint=failure_hint,
    )


def _extract_string_metrics(content: str) -> dict[str, str]:
    metrics: dict[str, str] = {}
    for metric_name, pattern in _STRING_PATTERNS.items():
        match = pattern.search(content)
        if match is not None:
            metrics[metric_name] = match.group(1)
    return metrics


def _extract_integer_metrics(content: str) -> dict[str, int]:
    metrics: dict[str, int] = {}
    for metric_name, pattern in _INTEGER_PATTERNS.items():
        match = pattern.search(content)
        if match is not None:
            metrics[metric_name] = int(match.group(1))
    return metrics


def _extract_float_metrics(content: str) -> dict[str, float]:
    metrics: dict[str, float] = {}
    for metric_name, pattern in _FLOAT_PATTERNS.items():
        match = pattern.search(content)
        if match is not None:
            metrics[metric_name] = float(match.group(1))
    return metrics
