from __future__ import annotations

import re

from prism_rtl.eda.parsers.base import (
    MetricValue,
    bool_metric,
    build_report,
    count_messages,
    extract_standard_messages,
    failure_hint_from_messages,
    worst_slack_from_text,
)
from prism_rtl.ir.eda import EdaParsedReportIR, EdaReportKind, EdaReportVerdict

_AREA_PATTERNS = {
    "total_cell_area": re.compile(r"\bTotal\s+cell\s+area:\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE),
    "combinational_area": re.compile(
        r"\bCombinational\s+area:\s*([0-9]+(?:\.[0-9]+)?)",
        re.IGNORECASE,
    ),
    "noncombinational_area": re.compile(
        r"\bNoncombinational\s+area:\s*([0-9]+(?:\.[0-9]+)?)",
        re.IGNORECASE,
    ),
}
_SUCCESS_RE = re.compile(r"\b(?:compile|synthesis)\b.*\b(?:succeeded|successful)\b", re.IGNORECASE)


def parse_dc_report(
    content: str,
    *,
    source_label: str,
    report_kind: EdaReportKind = "synthesis_report",
    source_path: str | None = None,
) -> EdaParsedReportIR:
    messages = extract_standard_messages(content)
    metrics: dict[str, MetricValue] = {
        "warning_count": count_messages(messages, "warning"),
        "error_count": count_messages(messages, "error"),
        "fatal_count": count_messages(messages, "fatal"),
    }
    for metric_name, pattern in _AREA_PATTERNS.items():
        match = pattern.search(content)
        if match is not None:
            metrics[metric_name] = float(match.group(1))

    worst_slack = worst_slack_from_text(content)
    if worst_slack is not None:
        metrics["worst_slack"] = worst_slack
        metrics["timing_met"] = bool_metric(worst_slack >= 0.0)

    if metrics["error_count"] or metrics["fatal_count"]:
        verdict: EdaReportVerdict = "fail"
        failure_hint = failure_hint_from_messages(messages)
    elif metrics.get("timing_met") == "false":
        verdict = "fail"
        failure_hint = f"Design Compiler report shows negative worst slack: {worst_slack}."
    elif _SUCCESS_RE.search(content) or any(name in metrics for name in _AREA_PATTERNS):
        verdict = "pass"
        failure_hint = None
    else:
        verdict = "unknown"
        failure_hint = None

    return build_report(
        tool_family="design_compiler",
        report_kind=report_kind,
        source_label=source_label,
        source_path=source_path,
        content=content,
        metrics=metrics,
        messages=messages,
        verdict=verdict,
        failure_hint=failure_hint,
    )
