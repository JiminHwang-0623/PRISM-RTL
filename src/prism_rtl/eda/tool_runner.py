from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import cast

from prism_rtl.config import RunConfig, ToolFlowName
from prism_rtl.harness.telemetry import redact_env
from prism_rtl.ir.artifacts import RTLArtifactIR
from prism_rtl.ir.base import sha256_text, utc_now
from prism_rtl.ir.evidence import EvidenceStatus, EvidenceVerdict, ToolRunEvidenceIR
from prism_rtl.ir.verification import VerificationPlanIR


class ToolAdapter:
    name = "base"
    tool_flow = "fake"

    def run(
        self,
        *,
        run_id: str,
        candidate_id: str,
        rtl: RTLArtifactIR,
        verification: VerificationPlanIR,
        config: RunConfig,
    ) -> list[ToolRunEvidenceIR]:
        raise NotImplementedError


class FakeToolAdapter(ToolAdapter):
    name = "prism-fake-tool"
    tool_flow = "fake"

    def run(
        self,
        *,
        run_id: str,
        candidate_id: str,
        rtl: RTLArtifactIR,
        verification: VerificationPlanIR,
        config: RunConfig,
    ) -> list[ToolRunEvidenceIR]:
        evidence: list[ToolRunEvidenceIR] = []
        input_hashes = {
            artifact.path: artifact.sha256 for artifact in rtl.files + verification.testbenches
        }
        for gate_level in verification.gate_order:
            verdict: EvidenceVerdict = "pass" if _gate_passes(gate_level, rtl) else "fail"
            log = (
                f"{self.name}:{candidate_id}:{gate_level}:{verdict}:{sorted(input_hashes.items())}"
            )
            now = utc_now()
            evidence.append(
                ToolRunEvidenceIR(
                    run_id=run_id,
                    candidate_id=candidate_id,
                    tool_flow="fake",
                    tool_name=self.name,
                    gate_level=gate_level,
                    command=["prism-fake-tool", gate_level, candidate_id],
                    cwd=str(Path.cwd()),
                    redacted_env=redact_env(
                        {
                            key: value
                            for key, value in os.environ.items()
                            if key.startswith("PRISM_")
                        }
                    ),
                    timeout_seconds=config.timeout_seconds,
                    return_code=0 if verdict == "pass" else 1,
                    verdict=verdict,
                    status="fake-only",
                    started_at=now,
                    completed_at=now,
                    tool_version="0.1",
                    input_artifact_hashes=input_hashes,
                    output_artifact_hashes={},
                    metrics={"checked_files": len(input_hashes)},
                    log_digest=sha256_text(log),
                    failure_summary=None
                    if verdict == "pass"
                    else "Generated RTL failed fake static sanity.",
                )
            )
        return evidence


class DetectOnlyToolAdapter(ToolAdapter):
    def __init__(self, tool_flow: str, tools: list[str]) -> None:
        self.tool_flow = tool_flow
        self.name = f"{tool_flow}-detect"
        self.tools = tools

    def run(
        self,
        *,
        run_id: str,
        candidate_id: str,
        rtl: RTLArtifactIR,
        verification: VerificationPlanIR,
        config: RunConfig,
    ) -> list[ToolRunEvidenceIR]:
        evidence: list[ToolRunEvidenceIR] = []
        input_hashes = {
            artifact.path: artifact.sha256 for artifact in rtl.files + verification.testbenches
        }
        for tool in self.tools:
            found = shutil.which(tool)
            verdict = "skip" if found is None else "pass"
            status = "skipped" if found is None else "current"
            now = utc_now()
            evidence.append(
                ToolRunEvidenceIR(
                    run_id=run_id,
                    candidate_id=candidate_id,
                    tool_flow=cast("ToolFlowName", self.tool_flow),
                    tool_name=tool,
                    gate_level="parse",
                    command=[tool, "--version"],
                    cwd=str(Path.cwd()),
                    redacted_env={},
                    timeout_seconds=config.timeout_seconds,
                    return_code=None,
                    verdict=cast("EvidenceVerdict", verdict),
                    status=cast("EvidenceStatus", status),
                    started_at=now,
                    completed_at=now,
                    tool_version=found,
                    input_artifact_hashes=input_hashes,
                    log_digest=sha256_text(f"{tool}:{found or 'missing'}"),
                    failure_summary=f"{tool} not found" if found is None else None,
                )
            )
        return evidence


def adapter_for(config: RunConfig) -> ToolAdapter:
    if config.tool_flow == "commercial":
        return DetectOnlyToolAdapter("commercial", ["vcs", "dc_shell", "fm_shell", "pt_shell"])
    if config.tool_flow == "open":
        return DetectOnlyToolAdapter("open", ["verilator", "iverilog", "yosys"])
    return FakeToolAdapter()


def _gate_passes(gate: str, rtl: RTLArtifactIR) -> bool:
    if gate not in {"parse", "compile", "elaborate", "sim_gold"}:
        return True
    for artifact in rtl.files:
        path = Path(artifact.path)
        if not path.exists() or path.stat().st_size == 0:
            return False
        if "module " not in path.read_text(encoding="utf-8"):
            return False
    return True
