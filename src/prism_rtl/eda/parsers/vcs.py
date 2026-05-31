from __future__ import annotations

import re

from prism_rtl.eda.parsers.base import (
    MetricValue,
    build_report,
    count_messages,
    extract_standard_messages,
    failure_hint_from_messages,
)
from prism_rtl.ir.eda import EdaParsedReportIR, EdaReportKind, EdaReportVerdict

_PASS_RE = re.compile(
    r"\b(?:TEST\s+PASS(?:ED)?|PASS(?:ED)?|All\s+tests\s+passed|Simulation\s+PASS)\b",
    re.IGNORECASE,
)
_FAIL_RE = re.compile(r"\b(?:TEST\s+FAIL(?:ED)?|FAIL(?:ED)?|UVM_ERROR|UVM_FATAL)\b", re.IGNORECASE)


def parse_vcs_report(
    content: str,
    *,
    source_label: str,
    report_kind: EdaReportKind = "simulation_log",
    source_path: str | None = None,
) -> EdaParsedReportIR:
    messages = extract_standard_messages(content)
    pass_markers = len(_PASS_RE.findall(content))
    fail_markers = len(_FAIL_RE.findall(content))
    error_count = count_messages(messages, "error")
    fatal_count = count_messages(messages, "fatal")

    metrics: dict[str, MetricValue] = {
        "warning_count": count_messages(messages, "warning"),
        "error_count": error_count,
        "fatal_count": fatal_count,
        "pass_marker_count": pass_markers,
        "fail_marker_count": fail_markers,
    }
    if fatal_count or error_count or fail_markers:
        verdict: EdaReportVerdict = "fail"
        failure_hint = failure_hint_from_messages(messages) or "VCS log contains failure marker."
    elif pass_markers:
        verdict = "pass"
        failure_hint = None
    else:
        verdict = "unknown"
        failure_hint = None

    return build_report(
        tool_family="vcs",
        report_kind=report_kind,
        source_label=source_label,
        source_path=source_path,
        content=content,
        metrics=metrics,
        messages=messages,
        verdict=verdict,
        failure_hint=failure_hint,
    )
