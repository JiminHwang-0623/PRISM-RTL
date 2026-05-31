from __future__ import annotations

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class RunPackageManifestIR(PrismBaseModel):
    run_id: str
    runboard_hash: str
    root: str
    rtl_files: list[str] = Field(default_factory=list)
    testbench_files: list[str] = Field(default_factory=list)
    script_files: list[str] = Field(default_factory=list)
    report_files: list[str] = Field(default_factory=list)
    ir_snapshot_files: list[str] = Field(default_factory=list)
    telemetry_files: list[str] = Field(default_factory=list)
    summary_files: list[str] = Field(default_factory=list)
    artifact_hashes: dict[str, str] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)
    failure_ids: list[str] = Field(default_factory=list)
    repair_ids: list[str] = Field(default_factory=list)
