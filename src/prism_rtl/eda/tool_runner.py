from __future__ import annotations

import os
import shutil
from collections.abc import Sequence
from pathlib import Path

from pydantic import Field

from prism_rtl.config import RunConfig, ToolFlowName
from prism_rtl.harness.telemetry import redact_env
from prism_rtl.ir.artifacts import RTLArtifactIR
from prism_rtl.ir.base import PrismBaseModel, sha256_text, stable_json_hash, utc_now
from prism_rtl.ir.evidence import (
    EvidenceStatus,
    EvidenceVerdict,
    GateLevel,
    ToolRunEvidenceIR,
)
from prism_rtl.ir.verification import VerificationPlanIR


class EDAToolSpecIR(PrismBaseModel):
    tool_flow: ToolFlowName
    tool_name: str
    gate_level: GateLevel
    command: list[str] = Field(min_length=1)
    claim_scope: str = "availability"


class ToolAdapter:
    name: str = "base"
    tool_flow: ToolFlowName = "fake"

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
    def __init__(self, tool_flow: ToolFlowName, tools: Sequence[str | EDAToolSpecIR]) -> None:
        self.tool_flow = tool_flow
        self.name = f"{tool_flow}-detect"
        self.specs = [_coerce_spec(tool_flow, tool) for tool in tools]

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
        for spec in self.specs:
            found = shutil.which(spec.tool_name)
            verdict, status, return_code, summary = _detection_outcome(
                spec, found, config.allow_skip_missing_tools
            )
            now = utc_now()
            evidence.append(
                ToolRunEvidenceIR(
                    run_id=run_id,
                    candidate_id=candidate_id,
                    tool_flow=self.tool_flow,
                    tool_name=spec.tool_name,
                    gate_level=spec.gate_level,
                    command=spec.command,
                    cwd=str(Path.cwd()),
                    redacted_env={},
                    timeout_seconds=config.timeout_seconds,
                    return_code=return_code,
                    verdict=verdict,
                    status=status,
                    started_at=now,
                    completed_at=now,
                    tool_version=None,
                    input_artifact_hashes=input_hashes,
                    metrics={
                        "available": "true" if found else "false",
                        "detected_path": found or "",
                        "claim_scope": spec.claim_scope,
                    },
                    log_digest=sha256_text(
                        stable_json_hash(spec.model_dump(mode="json"))
                        + f":{found or 'missing'}:{verdict}:{status}"
                    ),
                    failure_summary=summary,
                )
            )
        return evidence


def commercial_tool_specs() -> list[EDAToolSpecIR]:
    return [
        EDAToolSpecIR(
            tool_flow="commercial",
            tool_name="vcs",
            gate_level="compile",
            command=["vcs", "-full64", "-sverilog", "<rtl>", "<testbench>"],
            claim_scope="compile-plan",
        ),
        EDAToolSpecIR(
            tool_flow="commercial",
            tool_name="dc_shell",
            gate_level="synth",
            command=["dc_shell", "-f", "<synthesis-script>"],
            claim_scope="synthesis-plan",
        ),
        EDAToolSpecIR(
            tool_flow="commercial",
            tool_name="fm_shell",
            gate_level="equiv",
            command=["fm_shell", "-f", "<equivalence-script>"],
            claim_scope="equivalence-plan",
        ),
        EDAToolSpecIR(
            tool_flow="commercial",
            tool_name="pt_shell",
            gate_level="timing",
            command=["pt_shell", "-f", "<timing-script>"],
            claim_scope="timing-plan",
        ),
    ]


def open_tool_specs() -> list[EDAToolSpecIR]:
    return [
        EDAToolSpecIR(
            tool_flow="open",
            tool_name="verilator",
            gate_level="compile",
            command=["verilator", "--lint-only", "<rtl>"],
            claim_scope="lint-plan",
        ),
        EDAToolSpecIR(
            tool_flow="open",
            tool_name="iverilog",
            gate_level="compile",
            command=["iverilog", "-g2012", "-o", "<sim>", "<rtl>", "<testbench>"],
            claim_scope="simulation-compile-plan",
        ),
        EDAToolSpecIR(
            tool_flow="open",
            tool_name="yosys",
            gate_level="synth",
            command=["yosys", "-p", "read_verilog <rtl>; synth"],
            claim_scope="synthesis-plan",
        ),
    ]


def tool_specs_for_flow(tool_flow: ToolFlowName) -> list[EDAToolSpecIR]:
    if tool_flow == "commercial":
        return commercial_tool_specs()
    if tool_flow == "open":
        return open_tool_specs()
    return [
        EDAToolSpecIR(
            tool_flow="fake",
            tool_name="prism-fake-tool",
            gate_level="parse",
            command=["prism-fake-tool", "<gate>", "<candidate>"],
            claim_scope="harness-smoke",
        )
    ]


def adapter_for(config: RunConfig) -> ToolAdapter:
    if config.tool_flow == "commercial":
        return DetectOnlyToolAdapter("commercial", commercial_tool_specs())
    if config.tool_flow == "open":
        return DetectOnlyToolAdapter("open", open_tool_specs())
    return FakeToolAdapter()


def _coerce_spec(tool_flow: ToolFlowName, tool: str | EDAToolSpecIR) -> EDAToolSpecIR:
    if isinstance(tool, EDAToolSpecIR):
        return tool
    return EDAToolSpecIR(
        tool_flow=tool_flow,
        tool_name=tool,
        gate_level="parse",
        command=[tool, "--version"],
    )


def _detection_outcome(
    spec: EDAToolSpecIR, found: str | None, allow_skip_missing_tools: bool
) -> tuple[EvidenceVerdict, EvidenceStatus, int | None, str]:
    if found is None and not allow_skip_missing_tools:
        return (
            "fail",
            "current",
            127,
            f"{spec.tool_name} was not found and missing-tool skips are disabled.",
        )
    if found is None:
        return (
            "skip",
            "skipped",
            None,
            f"{spec.tool_name} was not found; tool execution was skipped.",
        )
    return (
        "skip",
        "skipped",
        None,
        (
            f"{spec.tool_name} was detected at {found}; this adapter records readiness "
            "but does not execute the external tool yet."
        ),
    )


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
