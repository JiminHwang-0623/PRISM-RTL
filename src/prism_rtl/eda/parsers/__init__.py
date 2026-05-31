from __future__ import annotations

from collections.abc import Callable, Mapping

from prism_rtl.eda.parsers.base import build_report, extract_standard_messages
from prism_rtl.eda.parsers.dc import parse_dc_report
from prism_rtl.eda.parsers.formality import parse_formality_report
from prism_rtl.eda.parsers.memory_compiler import parse_memory_compiler_report
from prism_rtl.eda.parsers.primetime import parse_primetime_report
from prism_rtl.eda.parsers.vcs import parse_vcs_report
from prism_rtl.ir.eda import (
    EdaParsedReportIR,
    EdaReportKind,
    EdaReportVerdict,
    EdaToolFamily,
    EdaTrajectoryIR,
)

ReportParser = Callable[..., EdaParsedReportIR]

_PARSERS: dict[EdaToolFamily, ReportParser] = {
    "vcs": parse_vcs_report,
    "design_compiler": parse_dc_report,
    "formality": parse_formality_report,
    "memory_compiler": parse_memory_compiler_report,
    "primetime": parse_primetime_report,
}


def parse_eda_report(
    *,
    tool_family: EdaToolFamily,
    source_label: str,
    content: str,
    report_kind: EdaReportKind | None = None,
    source_path: str | None = None,
) -> EdaParsedReportIR:
    parser = _PARSERS.get(tool_family)
    if parser is None:
        messages = extract_standard_messages(content)
        return build_report(
            tool_family=tool_family,
            source_label=source_label,
            report_kind=report_kind or "unknown",
            source_path=source_path,
            content=content,
            metrics={"parsed_as": "unknown"},
            messages=messages,
            verdict="unknown",
        )
    return parser(
        content,
        source_label=source_label,
        report_kind=report_kind or _default_report_kind(tool_family),
        source_path=source_path,
    )


def parse_reports_for_trajectory(
    trajectory: EdaTrajectoryIR,
    reports: Mapping[str, str],
) -> tuple[EdaTrajectoryIR, list[EdaParsedReportIR]]:
    parsed = [
        parse_eda_report(
            tool_family=trajectory.tool_family,
            source_label=source_label,
            source_path=source_label,
            content=content,
        )
        for source_label, content in sorted(reports.items())
    ]
    metrics: dict[str, int | float | str] = dict(trajectory.metrics)
    for report in parsed:
        metrics.update(report.metrics)
    metrics["parsed_report_count"] = len(parsed)
    return (
        trajectory.model_copy(
            update={
                "parsed_report_ids": [report.report_id for report in parsed],
                "metrics": metrics,
                "verdict": _merge_verdict(
                    trajectory.verdict, [report.verdict for report in parsed]
                ),
                "failure_hint": _failure_hint(trajectory.failure_hint, parsed),
            }
        ),
        parsed,
    )


def _default_report_kind(tool_family: EdaToolFamily) -> EdaReportKind:
    if tool_family == "vcs":
        return "simulation_log"
    if tool_family == "design_compiler":
        return "synthesis_report"
    if tool_family == "formality":
        return "equivalence_report"
    if tool_family == "primetime":
        return "timing_report"
    if tool_family == "memory_compiler":
        return "area_report"
    return "unknown"


def _merge_verdict(current: EdaReportVerdict, parsed: list[EdaReportVerdict]) -> EdaReportVerdict:
    if current == "fail" or "fail" in parsed:
        return "fail"
    if current == "skip":
        return "skip"
    if current == "pass":
        return "pass"
    if "pass" in parsed:
        return "pass"
    return "unknown"


def _failure_hint(
    current: str | None,
    parsed: list[EdaParsedReportIR],
) -> str | None:
    if current:
        return current
    for report in parsed:
        if report.failure_hint:
            return report.failure_hint
    return None


__all__ = [
    "parse_dc_report",
    "parse_eda_report",
    "parse_formality_report",
    "parse_memory_compiler_report",
    "parse_primetime_report",
    "parse_reports_for_trajectory",
    "parse_vcs_report",
]
