from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel, utc_now

EdaToolFamily = Literal[
    "vcs",
    "design_compiler",
    "formality",
    "primetime",
    "memory_compiler",
    "open_source",
    "unknown",
]
EdaReportKind = Literal[
    "compile_log",
    "simulation_log",
    "synthesis_report",
    "area_report",
    "timing_report",
    "equivalence_report",
    "unknown",
]
EdaReportSeverity = Literal["info", "warning", "error", "fatal"]
EdaReportVerdict = Literal["pass", "fail", "skip", "unknown"]


class ShellCommandIR(PrismBaseModel):
    command_id: str
    command: list[str] = Field(min_length=1)
    cwd: str
    reason: str = ""
    timeout_seconds: int = Field(ge=1)
    return_code: int | None = None
    stdout_bytes: int = Field(default=0, ge=0)
    stderr_bytes: int = Field(default=0, ge=0)
    output_artifacts: list[str] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime = Field(default_factory=utc_now)


class EdaReportMessageIR(PrismBaseModel):
    severity: EdaReportSeverity
    text: str
    code: str | None = None
    line: int | None = Field(default=None, ge=1)


class EdaParsedReportIR(PrismBaseModel):
    report_id: str
    tool_family: EdaToolFamily
    report_kind: EdaReportKind
    source_label: str
    source_path: str | None = None
    content_hash: str
    metrics: dict[str, int | float | str] = Field(default_factory=dict)
    messages: list[EdaReportMessageIR] = Field(default_factory=list)
    verdict: EdaReportVerdict
    failure_hint: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class EdaTrajectoryIR(PrismBaseModel):
    trajectory_id: str
    run_id: str
    tool_family: EdaToolFamily
    shell_command: ShellCommandIR
    input_artifacts: list[str] = Field(default_factory=list)
    output_artifacts: list[str] = Field(default_factory=list)
    parsed_report_ids: list[str] = Field(default_factory=list)
    metrics: dict[str, int | float | str] = Field(default_factory=dict)
    verdict: Literal["pass", "fail", "skip", "unknown"]
    failure_hint: str | None = None
    replayable: bool = True
