from __future__ import annotations

import re
from collections.abc import Iterable

from prism_rtl.ir.base import sha256_text
from prism_rtl.ir.eda import (
    EdaParsedReportIR,
    EdaReportKind,
    EdaReportMessageIR,
    EdaReportSeverity,
    EdaReportVerdict,
    EdaToolFamily,
)

MetricValue = int | float | str

_WARNING_RE = re.compile(r"\b(?:Warning|WARN)(?:-\[([^\]]+)\])?[:\s]*(.*)", re.IGNORECASE)
_ERROR_RE = re.compile(r"\b(?:Error|ERROR)(?:-\[([^\]]+)\])?[:\s]*(.*)", re.IGNORECASE)
_FATAL_RE = re.compile(r"\b(?:Fatal|FATAL)(?:-\[([^\]]+)\])?[:\s]*(.*)", re.IGNORECASE)


def build_report(
    *,
    tool_family: EdaToolFamily,
    report_kind: EdaReportKind,
    source_label: str,
    content: str,
    metrics: dict[str, MetricValue] | None = None,
    messages: list[EdaReportMessageIR] | None = None,
    verdict: EdaReportVerdict,
    failure_hint: str | None = None,
    source_path: str | None = None,
) -> EdaParsedReportIR:
    content_hash = sha256_text(content)
    return EdaParsedReportIR(
        report_id=f"eda-report-{sha256_text(f'{tool_family}:{source_label}:{content_hash}')[:12]}",
        tool_family=tool_family,
        report_kind=report_kind,
        source_label=source_label,
        source_path=source_path,
        content_hash=content_hash,
        metrics=metrics or {},
        messages=messages or [],
        verdict=verdict,
        failure_hint=failure_hint,
    )


def extract_standard_messages(content: str) -> list[EdaReportMessageIR]:
    messages: list[EdaReportMessageIR] = []
    message_patterns: tuple[tuple[EdaReportSeverity, re.Pattern[str]], ...] = (
        ("fatal", _FATAL_RE),
        ("error", _ERROR_RE),
        ("warning", _WARNING_RE),
    )
    for line_number, line in enumerate(content.splitlines(), start=1):
        for severity, pattern in message_patterns:
            match = pattern.search(line)
            if match is None:
                continue
            code = match.group(1)
            text = match.group(2).strip() or line.strip()
            messages.append(
                EdaReportMessageIR(
                    severity=severity,
                    code=code,
                    text=text,
                    line=line_number,
                )
            )
            break
    return messages


def count_messages(messages: Iterable[EdaReportMessageIR], severity: str) -> int:
    return sum(1 for message in messages if message.severity == severity)


def failure_hint_from_messages(messages: list[EdaReportMessageIR]) -> str | None:
    for severity in ("fatal", "error"):
        for message in messages:
            if message.severity == severity:
                return f"{severity}: {message.text}"
    return None


def bool_metric(value: bool) -> str:
    return "true" if value else "false"


def worst_slack_from_text(content: str) -> float | None:
    values = [
        float(match.group(1))
        for match in re.finditer(
            r"\bslack\b(?:\s*\([^)]+\))?\s*(?:[:=])?\s*(-?\d+(?:\.\d+)?)",
            content,
            flags=re.IGNORECASE,
        )
    ]
    return min(values) if values else None
