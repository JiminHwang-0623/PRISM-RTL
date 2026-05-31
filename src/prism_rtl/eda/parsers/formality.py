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

_PASS_RE = re.compile(
    r"\b(?:Verification\s+SUCCEEDED|compare\s+points\s+matched|equivalent)\b",
    re.IGNORECASE,
)
_FAIL_RE = re.compile(
    r"\b(?:Verification\s+FAILED|not\s+equivalent|failing\s+points?|unmatched\s+points?)\b",
    re.IGNORECASE,
)
_FAILING_POINTS_RE = re.compile(r"(\d+)\s+(?:failing|unmatched)\s+points?", re.IGNORECASE)


def parse_formality_report(
    content: str,
    *,
    source_label: str,
    report_kind: EdaReportKind = "equivalence_report",
    source_path: str | None = None,
) -> EdaParsedReportIR:
    messages = extract_standard_messages(content)
    failing_points = _failing_points(content)
    passed = bool(_PASS_RE.search(content)) and not _FAIL_RE.search(content)
    failed = bool(_FAIL_RE.search(content)) or (failing_points is not None and failing_points > 0)
    metrics: dict[str, MetricValue] = {
        "warning_count": count_messages(messages, "warning"),
        "error_count": count_messages(messages, "error"),
        "fatal_count": count_messages(messages, "fatal"),
    }
    if failing_points is not None:
        metrics["failing_points"] = failing_points
    if passed or failed:
        metrics["equivalence_passed"] = bool_metric(passed and not failed)

    if metrics["error_count"] or metrics["fatal_count"]:
        verdict: EdaReportVerdict = "fail"
        failure_hint = failure_hint_from_messages(messages)
    elif failed:
        verdict = "fail"
        failure_hint = "Formality report indicates equivalence failed."
    elif passed:
        verdict = "pass"
        failure_hint = None
    else:
        verdict = "unknown"
        failure_hint = None

    return build_report(
        tool_family="formality",
        report_kind=report_kind,
        source_label=source_label,
        source_path=source_path,
        content=content,
        metrics=metrics,
        messages=messages,
        verdict=verdict,
        failure_hint=failure_hint,
    )


def _failing_points(content: str) -> int | None:
    match = _FAILING_POINTS_RE.search(content)
    return int(match.group(1)) if match is not None else None
