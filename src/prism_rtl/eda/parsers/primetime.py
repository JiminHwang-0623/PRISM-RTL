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

_VIOLATED_RE = re.compile(r"\bVIOLATED\b|slack\s*\(VIOLATED\)", re.IGNORECASE)
_UNCONSTRAINED_RE = re.compile(r"\bunconstrained\b", re.IGNORECASE)


def parse_primetime_report(
    content: str,
    *,
    source_label: str,
    report_kind: EdaReportKind = "timing_report",
    source_path: str | None = None,
) -> EdaParsedReportIR:
    messages = extract_standard_messages(content)
    metrics: dict[str, MetricValue] = {
        "warning_count": count_messages(messages, "warning"),
        "error_count": count_messages(messages, "error"),
        "fatal_count": count_messages(messages, "fatal"),
        "violated_path_count": len(_VIOLATED_RE.findall(content)),
        "unconstrained_path_count": len(_UNCONSTRAINED_RE.findall(content)),
    }
    worst_slack = worst_slack_from_text(content)
    if worst_slack is not None:
        metrics["worst_slack"] = worst_slack
        metrics["timing_met"] = bool_metric(
            worst_slack >= 0.0 and metrics["violated_path_count"] == 0
        )

    if metrics["error_count"] or metrics["fatal_count"]:
        verdict: EdaReportVerdict = "fail"
        failure_hint = failure_hint_from_messages(messages)
    elif metrics.get("timing_met") == "false":
        verdict = "fail"
        failure_hint = f"PrimeTime timing report shows negative worst slack: {worst_slack}."
    elif metrics.get("timing_met") == "true":
        verdict = "pass"
        failure_hint = None
    else:
        verdict = "unknown"
        failure_hint = None

    return build_report(
        tool_family="primetime",
        report_kind=report_kind,
        source_label=source_label,
        source_path=source_path,
        content=content,
        metrics=metrics,
        messages=messages,
        verdict=verdict,
        failure_hint=failure_hint,
    )
