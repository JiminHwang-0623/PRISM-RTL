from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import Field

from prism_rtl.config import RunConfig, ToolFlowName
from prism_rtl.harness.telemetry import redact_env
from prism_rtl.ir.artifacts import RTLArtifactIR
from prism_rtl.ir.base import PrismBaseModel, sha256_file, sha256_text, stable_json_hash, utc_now
from prism_rtl.ir.evidence import (
    EvidenceStatus,
    EvidenceVerdict,
    GateLevel,
    ToolRunEvidenceIR,
)
from prism_rtl.ir.verification import VerificationPlanIR

MetricValue = int | float | str
_NUMBER_RE = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_AREA_REPORT_PATTERNS = {
    "total_cell_area": re.compile(rf"\bTotal\s+cell\s+area:\s*({_NUMBER_RE})\b", re.I),
    "combinational_area": re.compile(rf"\bCombinational\s+area:\s*({_NUMBER_RE})\b", re.I),
    "noncombinational_area": re.compile(rf"\bNoncombinational\s+area:\s*({_NUMBER_RE})\b", re.I),
}
_TIMING_SLACK_RE = re.compile(rf"\bslack\s*(?:\([^)]+\))?\s+({_NUMBER_RE})\b", re.I)
_FORMALITY_PASS_RE = re.compile(r"\bverification\s+succeeded\b", re.I)
_FORMALITY_FAIL_RE = re.compile(
    r"\bverification\s+failed\b|\bnon[-\s]?equivalent\b|\bfailing\s+compare\b",
    re.I,
)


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
                    contract_hash=verification.contract_hash,
                    tool_config_hash=tool_config_hash(config),
                    environment_fingerprint=_environment_fingerprint(
                        tool_flow="fake",
                        tool_name=self.name,
                        found="built-in",
                        tool_path_kind="built-in",
                    ),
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
                    contract_hash=verification.contract_hash,
                    tool_config_hash=tool_config_hash(config),
                    environment_fingerprint=_environment_fingerprint(
                        tool_flow=self.tool_flow,
                        tool_name=spec.tool_name,
                        found=found,
                    ),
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


class CommercialToolAdapter(ToolAdapter):
    name = "commercial-exec"
    tool_flow: ToolFlowName = "commercial"

    def __init__(self, specs: Sequence[EDAToolSpecIR] | None = None) -> None:
        self.specs = list(specs or commercial_tool_specs())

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
        input_hashes = _input_hashes(rtl, verification)
        log_dir = _candidate_tool_log_dir(rtl, verification)
        log_dir.mkdir(parents=True, exist_ok=True)
        for spec in self.specs:
            found = shutil.which(spec.tool_name)
            if spec.tool_name == "dc_shell":
                script_path = _write_synthesis_script(rtl, log_dir, config)
                dc_input_hashes = {
                    **input_hashes,
                    script_path.as_posix(): sha256_file(script_path),
                }
                command = _render_command(
                    spec,
                    rtl,
                    verification,
                    log_dir,
                    synthesis_script=script_path,
                )
                if found is None:
                    evidence.append(
                        _missing_tool_evidence(
                            spec=spec,
                            run_id=run_id,
                            candidate_id=candidate_id,
                            input_hashes=dc_input_hashes,
                            config=config,
                            contract_hash=verification.contract_hash,
                            command=command,
                            extra_metrics={
                                "script_path": script_path.as_posix(),
                                "target_library_configured": _bool_metric(
                                    bool(config.synthesis_target_library)
                                ),
                            },
                        )
                    )
                    continue
                if not config.synthesis_target_library:
                    evidence.append(
                        _missing_synthesis_config_evidence(
                            spec=spec,
                            found=found,
                            command=command,
                            run_id=run_id,
                            candidate_id=candidate_id,
                            input_hashes=dc_input_hashes,
                            config=config,
                            contract_hash=verification.contract_hash,
                            script_path=script_path,
                        )
                    )
                    continue
                netlist_path = _synthesis_netlist_path(rtl, log_dir)
                area_report_path = _synthesis_area_report_path(rtl, log_dir)
                timing_report_path = _synthesis_timing_report_path(rtl, log_dir)
                evidence.append(
                    _run_tool_command(
                        spec=spec,
                        command=command,
                        run_id=run_id,
                        candidate_id=candidate_id,
                        input_hashes=dc_input_hashes,
                        log_dir=log_dir,
                        config=config,
                        contract_hash=verification.contract_hash,
                        found=found,
                        extra_output_paths=[
                            netlist_path,
                            area_report_path,
                            timing_report_path,
                        ],
                        extra_metrics={
                            "script_path": script_path.as_posix(),
                            "synth_netlist_path": netlist_path.as_posix(),
                            "area_report_path": area_report_path.as_posix(),
                            "timing_report_path": timing_report_path.as_posix(),
                            "target_library_configured": "true",
                        },
                        metric_report_paths=[area_report_path, timing_report_path],
                    )
                )
                continue
            if spec.tool_name == "fm_shell":
                script_path = _write_equivalence_script(rtl, log_dir)
                netlist_path = _synthesis_netlist_path(rtl, log_dir)
                fm_input_hashes = _scripted_backend_input_hashes(
                    input_hashes, script_path, netlist_path
                )
                command = _render_command(
                    spec,
                    rtl,
                    verification,
                    log_dir,
                    equivalence_script=script_path,
                )
                if found is None:
                    evidence.append(
                        _missing_tool_evidence(
                            spec=spec,
                            run_id=run_id,
                            candidate_id=candidate_id,
                            input_hashes=fm_input_hashes,
                            config=config,
                            contract_hash=verification.contract_hash,
                            command=command,
                            extra_metrics=_scripted_backend_metrics(
                                script_path=script_path,
                                netlist_path=netlist_path,
                            ),
                        )
                    )
                    continue
                if not netlist_path.exists():
                    evidence.append(
                        _missing_backend_prerequisite_evidence(
                            spec=spec,
                            found=found,
                            command=command,
                            run_id=run_id,
                            candidate_id=candidate_id,
                            input_hashes=fm_input_hashes,
                            config=config,
                            contract_hash=verification.contract_hash,
                            script_path=script_path,
                            netlist_path=netlist_path,
                            missing_metric="missing_synth_netlist",
                            summary=(
                                "fm_shell was detected and an equivalence script was generated, "
                                "but the synthesized netlist was missing. Run dc_shell synthesis "
                                "with a configured target library before equivalence."
                            ),
                        )
                    )
                    continue
                equivalence_report_path = _equivalence_report_path(rtl, log_dir)
                evidence.append(
                    _run_tool_command(
                        spec=spec,
                        command=command,
                        run_id=run_id,
                        candidate_id=candidate_id,
                        input_hashes=fm_input_hashes,
                        log_dir=log_dir,
                        config=config,
                        contract_hash=verification.contract_hash,
                        found=found,
                        extra_output_paths=[equivalence_report_path],
                        extra_metrics={
                            **_scripted_backend_metrics(
                                script_path=script_path,
                                netlist_path=netlist_path,
                            ),
                            "equivalence_report_path": equivalence_report_path.as_posix(),
                        },
                        metric_report_paths=[equivalence_report_path],
                    )
                )
                continue
            if spec.tool_name == "pt_shell":
                script_path = _write_timing_script(rtl, log_dir, config)
                netlist_path = _synthesis_netlist_path(rtl, log_dir)
                pt_input_hashes = _scripted_backend_input_hashes(
                    input_hashes, script_path, netlist_path
                )
                command = _render_command(
                    spec,
                    rtl,
                    verification,
                    log_dir,
                    timing_script=script_path,
                )
                if found is None:
                    evidence.append(
                        _missing_tool_evidence(
                            spec=spec,
                            run_id=run_id,
                            candidate_id=candidate_id,
                            input_hashes=pt_input_hashes,
                            config=config,
                            contract_hash=verification.contract_hash,
                            command=command,
                            extra_metrics={
                                **_scripted_backend_metrics(
                                    script_path=script_path,
                                    netlist_path=netlist_path,
                                ),
                                "target_library_configured": _bool_metric(
                                    bool(config.synthesis_target_library)
                                ),
                            },
                        )
                    )
                    continue
                if not netlist_path.exists():
                    evidence.append(
                        _missing_backend_prerequisite_evidence(
                            spec=spec,
                            found=found,
                            command=command,
                            run_id=run_id,
                            candidate_id=candidate_id,
                            input_hashes=pt_input_hashes,
                            config=config,
                            contract_hash=verification.contract_hash,
                            script_path=script_path,
                            netlist_path=netlist_path,
                            missing_metric="missing_synth_netlist",
                            extra_metrics={
                                "target_library_configured": _bool_metric(
                                    bool(config.synthesis_target_library)
                                ),
                            },
                            summary=(
                                "pt_shell was detected and a timing script was generated, but "
                                "the synthesized netlist was missing. Run dc_shell synthesis with "
                                "a configured target library before timing analysis."
                            ),
                        )
                    )
                    continue
                if not config.synthesis_target_library:
                    evidence.append(
                        _missing_backend_prerequisite_evidence(
                            spec=spec,
                            found=found,
                            command=command,
                            run_id=run_id,
                            candidate_id=candidate_id,
                            input_hashes=pt_input_hashes,
                            config=config,
                            contract_hash=verification.contract_hash,
                            script_path=script_path,
                            netlist_path=netlist_path,
                            missing_metric="requires_target_library",
                            extra_metrics={"target_library_configured": "false"},
                            summary=(
                                "pt_shell was detected and a timing script was generated, but no "
                                "target library was configured. Set PRISM_SYNTH_TARGET_LIBRARY or "
                                "pass --synthesis-target-library to execute timing analysis."
                            ),
                        )
                    )
                    continue
                timing_report_path = _primetime_timing_report_path(rtl, log_dir)
                evidence.append(
                    _run_tool_command(
                        spec=spec,
                        command=command,
                        run_id=run_id,
                        candidate_id=candidate_id,
                        input_hashes=pt_input_hashes,
                        log_dir=log_dir,
                        config=config,
                        contract_hash=verification.contract_hash,
                        found=found,
                        extra_output_paths=[timing_report_path],
                        extra_metrics={
                            **_scripted_backend_metrics(
                                script_path=script_path,
                                netlist_path=netlist_path,
                            ),
                            "target_library_configured": "true",
                            "timing_report_path": timing_report_path.as_posix(),
                        },
                        metric_report_paths=[timing_report_path],
                    )
                )
                continue
            if found is None:
                evidence.append(
                    _missing_tool_evidence(
                        spec=spec,
                        run_id=run_id,
                        candidate_id=candidate_id,
                        input_hashes=input_hashes,
                        config=config,
                        contract_hash=verification.contract_hash,
                    )
                )
                continue
            if spec.tool_name != "vcs":
                evidence.append(
                    _detected_tool_evidence(
                        spec=spec,
                        found=found,
                        run_id=run_id,
                        candidate_id=candidate_id,
                        input_hashes=input_hashes,
                        config=config,
                        contract_hash=verification.contract_hash,
                    )
                )
                continue
            command = _render_command(spec, rtl, verification, log_dir)
            compile_evidence = _run_tool_command(
                spec=spec,
                command=command,
                run_id=run_id,
                candidate_id=candidate_id,
                input_hashes=input_hashes,
                log_dir=log_dir,
                config=config,
                contract_hash=verification.contract_hash,
                found=found,
            )
            evidence.append(compile_evidence)
            if compile_evidence.verdict != "pass":
                continue
            sim_spec = _commercial_vcs_sim_spec()
            sim_command = _render_command(sim_spec, rtl, verification, log_dir)
            if not _sim_output_path(rtl, log_dir, tool_flow="commercial").exists():
                evidence.append(
                    _missing_sim_output_evidence(
                        spec=sim_spec,
                        command=sim_command,
                        run_id=run_id,
                        candidate_id=candidate_id,
                        input_hashes=input_hashes,
                        config=config,
                        contract_hash=verification.contract_hash,
                    )
                )
                continue
            evidence.append(
                _run_tool_command(
                    spec=sim_spec,
                    command=sim_command,
                    run_id=run_id,
                    candidate_id=candidate_id,
                    input_hashes=input_hashes,
                    log_dir=log_dir,
                    config=config,
                    contract_hash=verification.contract_hash,
                    found=sim_command[0],
                )
            )
        return evidence


class OpenSourceToolAdapter(ToolAdapter):
    name = "open-exec"
    tool_flow: ToolFlowName = "open"

    def __init__(self, specs: Sequence[EDAToolSpecIR] | None = None) -> None:
        self.specs = list(specs or open_tool_specs())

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
        input_hashes = _input_hashes(rtl, verification)
        log_dir = _candidate_tool_log_dir(rtl, verification)
        log_dir.mkdir(parents=True, exist_ok=True)
        for spec in self.specs:
            found = shutil.which(spec.tool_name)
            if found is None:
                evidence.append(
                    _missing_tool_evidence(
                        spec=spec,
                        run_id=run_id,
                        candidate_id=candidate_id,
                        input_hashes=input_hashes,
                        config=config,
                        contract_hash=verification.contract_hash,
                    )
                )
                continue
            command = _render_command(spec, rtl, verification, log_dir)
            if (
                spec.tool_name == "vvp"
                and not _sim_output_path(rtl, log_dir, tool_flow="open").exists()
            ):
                evidence.append(
                    _missing_sim_output_evidence(
                        spec=spec,
                        command=command,
                        run_id=run_id,
                        candidate_id=candidate_id,
                        input_hashes=input_hashes,
                        config=config,
                        contract_hash=verification.contract_hash,
                        found=found,
                    )
                )
                continue
            evidence.append(
                _run_tool_command(
                    spec=spec,
                    command=command,
                    run_id=run_id,
                    candidate_id=candidate_id,
                    input_hashes=input_hashes,
                    log_dir=log_dir,
                    config=config,
                    contract_hash=verification.contract_hash,
                    found=found,
                )
            )
        return evidence


def commercial_tool_specs() -> list[EDAToolSpecIR]:
    return [
        EDAToolSpecIR(
            tool_flow="commercial",
            tool_name="vcs",
            gate_level="compile",
            command=[
                "vcs",
                "-full64",
                "-sverilog",
                "-o",
                "<sim-output>",
                "<rtl>",
                "<testbench>",
            ],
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
            command=["iverilog", "-g2012", "-o", "<sim-output>", "<rtl>", "<testbench>"],
            claim_scope="simulation-compile-plan",
        ),
        EDAToolSpecIR(
            tool_flow="open",
            tool_name="vvp",
            gate_level="sim_gold",
            command=["vvp", "<sim-output>"],
            claim_scope="golden-simulation",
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
        return CommercialToolAdapter()
    if config.tool_flow == "open":
        return OpenSourceToolAdapter()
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


def tool_config_hash(config: RunConfig) -> str:
    return stable_json_hash(
        {
            "tool_flow": config.tool_flow,
            "timeout_seconds": config.timeout_seconds,
            "allow_skip_missing_tools": config.allow_skip_missing_tools,
            "dry_run": config.dry_run,
            "synthesis": {
                "target_library_configured": bool(config.synthesis_target_library),
                "target_library_sha256": _optional_sha256(config.synthesis_target_library),
                "link_library_configured": bool(config.synthesis_link_library),
                "link_library_sha256": _optional_sha256(config.synthesis_link_library),
                "clock_period_ns": config.synthesis_clock_period_ns,
            },
        }
    )


def _optional_sha256(value: str | None) -> str:
    return sha256_text(value) if value else ""


def _environment_fingerprint(
    *,
    tool_flow: ToolFlowName,
    tool_name: str,
    found: str | None,
    tool_path_kind: str = "path",
) -> dict[str, str]:
    tool_available = found is not None
    path_value = _canonical_tool_path(found) if found is not None else ""
    return {
        "tool_flow": tool_flow,
        "tool_name": tool_name,
        "tool_available": _bool_metric(tool_available),
        "tool_path_kind": tool_path_kind,
        "tool_path_sha256": sha256_text(path_value) if path_value else "",
        "python_implementation": platform.python_implementation(),
        "python_version": ".".join(str(part) for part in sys.version_info[:3]),
        "platform_system": platform.system(),
        "platform_machine": platform.machine(),
        "platform_tag": platform.platform(),
    }


def _canonical_tool_path(found: str) -> str:
    if found == "built-in":
        return found
    return Path(found).expanduser().resolve(strict=False).as_posix()


def _command_found(command: Sequence[str]) -> str | None:
    if not command:
        return None
    return shutil.which(command[0]) or command[0]


def _detected_tool_evidence(
    *,
    spec: EDAToolSpecIR,
    found: str,
    run_id: str,
    candidate_id: str,
    input_hashes: dict[str, str],
    config: RunConfig,
    contract_hash: str,
) -> ToolRunEvidenceIR:
    verdict, status, return_code, summary = _detection_outcome(
        spec, found, config.allow_skip_missing_tools
    )
    now = utc_now()
    return ToolRunEvidenceIR(
        run_id=run_id,
        candidate_id=candidate_id,
        tool_flow=spec.tool_flow,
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
        contract_hash=contract_hash,
        tool_config_hash=tool_config_hash(config),
        environment_fingerprint=_environment_fingerprint(
            tool_flow=spec.tool_flow,
            tool_name=spec.tool_name,
            found=found,
        ),
        input_artifact_hashes=input_hashes,
        metrics={
            "available": "true",
            "detected_path": found,
            "claim_scope": spec.claim_scope,
        },
        log_digest=sha256_text(
            stable_json_hash(spec.model_dump(mode="json")) + f":{found}:{verdict}:{status}"
        ),
        failure_summary=summary,
    )


def _missing_tool_evidence(
    *,
    spec: EDAToolSpecIR,
    run_id: str,
    candidate_id: str,
    input_hashes: dict[str, str],
    config: RunConfig,
    contract_hash: str,
    command: list[str] | None = None,
    extra_metrics: Mapping[str, MetricValue] | None = None,
) -> ToolRunEvidenceIR:
    found = None
    verdict, status, return_code, summary = _detection_outcome(
        spec, found, config.allow_skip_missing_tools
    )
    now = utc_now()
    return ToolRunEvidenceIR(
        run_id=run_id,
        candidate_id=candidate_id,
        tool_flow=spec.tool_flow,
        tool_name=spec.tool_name,
        gate_level=spec.gate_level,
        command=command or spec.command,
        cwd=str(Path.cwd()),
        redacted_env={},
        timeout_seconds=config.timeout_seconds,
        return_code=return_code,
        verdict=verdict,
        status=status,
        started_at=now,
        completed_at=now,
        contract_hash=contract_hash,
        tool_config_hash=tool_config_hash(config),
        environment_fingerprint=_environment_fingerprint(
            tool_flow=spec.tool_flow,
            tool_name=spec.tool_name,
            found=found,
        ),
        input_artifact_hashes=input_hashes,
        metrics={
            "available": "false",
            "detected_path": "",
            "claim_scope": spec.claim_scope,
            **(extra_metrics or {}),
        },
        log_digest=sha256_text(
            stable_json_hash(spec.model_dump(mode="json")) + f":missing:{verdict}:{status}"
        ),
        failure_summary=summary,
    )


def _missing_synthesis_config_evidence(
    *,
    spec: EDAToolSpecIR,
    found: str,
    command: list[str],
    run_id: str,
    candidate_id: str,
    input_hashes: dict[str, str],
    config: RunConfig,
    contract_hash: str,
    script_path: Path,
) -> ToolRunEvidenceIR:
    verdict: EvidenceVerdict = "skip" if config.allow_skip_missing_tools else "fail"
    status: EvidenceStatus = "skipped" if config.allow_skip_missing_tools else "current"
    return_code = None if config.allow_skip_missing_tools else 2
    now = utc_now()
    summary = (
        "dc_shell was detected and a synthesis script was generated, but no target "
        "library was configured. Set PRISM_SYNTH_TARGET_LIBRARY or pass "
        "--synthesis-target-library to execute synthesis."
    )
    return ToolRunEvidenceIR(
        run_id=run_id,
        candidate_id=candidate_id,
        tool_flow=spec.tool_flow,
        tool_name=spec.tool_name,
        gate_level=spec.gate_level,
        command=command,
        cwd=str(Path.cwd()),
        redacted_env={},
        timeout_seconds=config.timeout_seconds,
        return_code=return_code,
        verdict=verdict,
        status=status,
        started_at=now,
        completed_at=now,
        contract_hash=contract_hash,
        tool_config_hash=tool_config_hash(config),
        environment_fingerprint=_environment_fingerprint(
            tool_flow=spec.tool_flow,
            tool_name=spec.tool_name,
            found=found,
        ),
        input_artifact_hashes=input_hashes,
        metrics={
            "available": "true",
            "detected_path": found,
            "claim_scope": spec.claim_scope,
            "requires_target_library": "true",
            "target_library_configured": "false",
            "script_path": script_path.as_posix(),
        },
        log_digest=sha256_text(
            stable_json_hash(
                {
                    "spec": spec.model_dump(mode="json"),
                    "command": command,
                    "candidate_id": candidate_id,
                    "script_hash": input_hashes[script_path.as_posix()],
                    "verdict": verdict,
                    "status": status,
                }
            )
        ),
        failure_summary=summary,
    )


def _missing_backend_prerequisite_evidence(
    *,
    spec: EDAToolSpecIR,
    found: str,
    command: list[str],
    run_id: str,
    candidate_id: str,
    input_hashes: dict[str, str],
    config: RunConfig,
    contract_hash: str,
    script_path: Path,
    netlist_path: Path,
    missing_metric: str,
    summary: str,
    extra_metrics: Mapping[str, MetricValue] | None = None,
) -> ToolRunEvidenceIR:
    verdict: EvidenceVerdict = "skip" if config.allow_skip_missing_tools else "fail"
    status: EvidenceStatus = "skipped" if config.allow_skip_missing_tools else "current"
    return_code = None if config.allow_skip_missing_tools else 2
    now = utc_now()
    return ToolRunEvidenceIR(
        run_id=run_id,
        candidate_id=candidate_id,
        tool_flow=spec.tool_flow,
        tool_name=spec.tool_name,
        gate_level=spec.gate_level,
        command=command,
        cwd=str(Path.cwd()),
        redacted_env={},
        timeout_seconds=config.timeout_seconds,
        return_code=return_code,
        verdict=verdict,
        status=status,
        started_at=now,
        completed_at=now,
        contract_hash=contract_hash,
        tool_config_hash=tool_config_hash(config),
        environment_fingerprint=_environment_fingerprint(
            tool_flow=spec.tool_flow,
            tool_name=spec.tool_name,
            found=found,
        ),
        input_artifact_hashes=input_hashes,
        metrics={
            "available": "true",
            "detected_path": found,
            "claim_scope": spec.claim_scope,
            "script_path": script_path.as_posix(),
            "synth_netlist_path": netlist_path.as_posix(),
            missing_metric: "true",
            **(extra_metrics or {}),
        },
        log_digest=sha256_text(
            stable_json_hash(
                {
                    "spec": spec.model_dump(mode="json"),
                    "command": command,
                    "candidate_id": candidate_id,
                    "script_hash": input_hashes[script_path.as_posix()],
                    "verdict": verdict,
                    "status": status,
                    "missing_metric": missing_metric,
                }
            )
        ),
        failure_summary=summary,
    )


def _missing_sim_output_evidence(
    *,
    spec: EDAToolSpecIR,
    command: list[str],
    run_id: str,
    candidate_id: str,
    input_hashes: dict[str, str],
    config: RunConfig,
    contract_hash: str,
    found: str | None = None,
) -> ToolRunEvidenceIR:
    verdict: EvidenceVerdict = "skip" if config.allow_skip_missing_tools else "fail"
    status: EvidenceStatus = "skipped" if config.allow_skip_missing_tools else "current"
    return_code = None if config.allow_skip_missing_tools else 1
    summary = (
        "Simulation compile output was missing; "
        f"{spec.tool_name} {spec.gate_level} execution was skipped."
    )
    now = utc_now()
    return ToolRunEvidenceIR(
        run_id=run_id,
        candidate_id=candidate_id,
        tool_flow=spec.tool_flow,
        tool_name=spec.tool_name,
        gate_level=spec.gate_level,
        command=command,
        cwd=str(Path.cwd()),
        redacted_env={},
        timeout_seconds=config.timeout_seconds,
        return_code=return_code,
        verdict=verdict,
        status=status,
        started_at=now,
        completed_at=now,
        contract_hash=contract_hash,
        tool_config_hash=tool_config_hash(config),
        environment_fingerprint=_environment_fingerprint(
            tool_flow=spec.tool_flow,
            tool_name=spec.tool_name,
            found=found,
        ),
        input_artifact_hashes=input_hashes,
        metrics={
            "available": _bool_metric(found is not None),
            "detected_path": found or "",
            "claim_scope": spec.claim_scope,
            "missing_compile_output": "true",
        },
        log_digest=sha256_text(
            stable_json_hash(
                {
                    "spec": spec.model_dump(mode="json"),
                    "command": command,
                    "candidate_id": candidate_id,
                    "verdict": verdict,
                    "status": status,
                }
            )
        ),
        failure_summary=summary,
    )


def _run_tool_command(
    *,
    spec: EDAToolSpecIR,
    command: list[str],
    run_id: str,
    candidate_id: str,
    input_hashes: dict[str, str],
    log_dir: Path,
    config: RunConfig,
    contract_hash: str,
    found: str | None = None,
    extra_output_paths: Sequence[Path] | None = None,
    extra_metrics: Mapping[str, MetricValue] | None = None,
    metric_report_paths: Sequence[Path] | None = None,
) -> ToolRunEvidenceIR:
    started_at = utc_now()
    stdout = ""
    stderr = ""
    return_code = 0
    timed_out = False
    try:
        completed = subprocess.run(
            command,
            cwd=Path.cwd(),
            capture_output=True,
            text=True,
            check=False,
            timeout=config.timeout_seconds,
        )
        stdout = completed.stdout
        stderr = completed.stderr
        return_code = completed.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        return_code = 124
        stdout = _decode_output(exc.stdout)
        stderr = _decode_output(exc.stderr)

    completed_at = utc_now()
    log_path = log_dir / f"{candidate_id}-{spec.tool_name}-{spec.gate_level}.log"
    log_path.write_text(
        "\n".join(
            [
                "$ " + " ".join(command),
                "",
                "[stdout]",
                stdout,
                "",
                "[stderr]",
                stderr,
            ]
        ),
        encoding="utf-8",
    )
    output_hashes = {log_path.as_posix(): sha256_file(log_path)}
    sim_output = _command_output_after_flag(command, "-o")
    if sim_output is not None and sim_output.exists():
        output_hashes[sim_output.as_posix()] = sha256_file(sim_output)
    for output_path in extra_output_paths or []:
        if output_path.exists():
            output_hashes[output_path.as_posix()] = sha256_file(output_path)
    metrics: dict[str, MetricValue] = {
        "available": "true",
        "claim_scope": spec.claim_scope,
        "stdout_bytes": str(len(stdout.encode("utf-8"))),
        "stderr_bytes": str(len(stderr.encode("utf-8"))),
    }
    metrics.update(extra_metrics or {})
    for report_path in metric_report_paths or []:
        if report_path.exists():
            metrics.update(_report_metrics(report_path))
    report_failure_summary = (
        _report_failure_summary(spec, metrics) if return_code == 0 and not timed_out else None
    )
    verdict: EvidenceVerdict = (
        "pass" if return_code == 0 and report_failure_summary is None else "fail"
    )
    status: EvidenceStatus = "current"
    summary = report_failure_summary
    if timed_out:
        summary = f"{spec.tool_name} timed out after {config.timeout_seconds} seconds."
    elif return_code != 0:
        summary = _failure_summary(spec.tool_name, stderr or stdout, return_code)
        if config.allow_skip_missing_tools and _looks_like_tool_runtime_unavailable(
            stderr or stdout
        ):
            verdict = "skip"
            status = "skipped"
    if verdict == "pass":
        status = _successful_evidence_status(spec, output_hashes, metrics)
    return ToolRunEvidenceIR(
        run_id=run_id,
        candidate_id=candidate_id,
        tool_flow=spec.tool_flow,
        tool_name=spec.tool_name,
        gate_level=spec.gate_level,
        command=command,
        cwd=str(Path.cwd()),
        redacted_env=redact_env(
            {key: value for key, value in os.environ.items() if key.startswith("PRISM_")}
        ),
        timeout_seconds=config.timeout_seconds,
        return_code=return_code,
        verdict=verdict,
        status=status,
        started_at=started_at,
        completed_at=completed_at,
        contract_hash=contract_hash,
        tool_config_hash=tool_config_hash(config),
        environment_fingerprint=_environment_fingerprint(
            tool_flow=spec.tool_flow,
            tool_name=spec.tool_name,
            found=found if found is not None else _command_found(command),
        ),
        input_artifact_hashes=input_hashes,
        output_artifact_hashes=output_hashes,
        metrics=metrics,
        log_digest=sha256_file(log_path),
        failure_summary=summary,
    )


def _render_command(
    spec: EDAToolSpecIR,
    rtl: RTLArtifactIR,
    verification: VerificationPlanIR,
    log_dir: Path,
    *,
    synthesis_script: Path | None = None,
    equivalence_script: Path | None = None,
    timing_script: Path | None = None,
) -> list[str]:
    rtl_paths = _rtl_paths(rtl)
    testbench_paths = _testbench_paths(verification)
    first_rtl = rtl_paths[0].as_posix() if rtl_paths else "<rtl>"
    first_testbench = testbench_paths[0].as_posix() if testbench_paths else "<testbench>"
    sim_output = _sim_output_path(rtl, log_dir, tool_flow=spec.tool_flow).as_posix()
    synthesis_script_text = (
        synthesis_script if synthesis_script is not None else _synthesis_script_path(rtl, log_dir)
    ).as_posix()
    equivalence_script_text = (
        equivalence_script
        if equivalence_script is not None
        else _equivalence_script_path(rtl, log_dir)
    ).as_posix()
    timing_script_text = (
        timing_script if timing_script is not None else _timing_script_path(rtl, log_dir)
    ).as_posix()
    rendered: list[str] = []
    for token in spec.command:
        if token == "<rtl>":
            rendered.extend(path.as_posix() for path in rtl_paths)
        elif token == "<testbench>":
            rendered.extend(path.as_posix() for path in testbench_paths)
        elif token == "<sim-output>":
            rendered.append(sim_output)
        elif token == "<synthesis-script>":
            rendered.append(synthesis_script_text)
        elif token == "<equivalence-script>":
            rendered.append(equivalence_script_text)
        elif token == "<timing-script>":
            rendered.append(timing_script_text)
        else:
            rendered.append(
                token.replace("<rtl>", first_rtl)
                .replace("<testbench>", first_testbench)
                .replace("<sim-output>", sim_output)
                .replace("<synthesis-script>", synthesis_script_text)
                .replace("<equivalence-script>", equivalence_script_text)
                .replace("<timing-script>", timing_script_text)
            )
    return rendered


def _command_output_after_flag(command: list[str], flag: str) -> Path | None:
    try:
        flag_index = command.index(flag)
    except ValueError:
        return None
    output_index = flag_index + 1
    if output_index >= len(command):
        return None
    return Path(command[output_index])


def _report_metrics(report_path: Path) -> dict[str, MetricValue]:
    try:
        content = report_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}

    metrics: dict[str, MetricValue] = {}
    for metric_name, pattern in _AREA_REPORT_PATTERNS.items():
        match = pattern.search(content)
        if match is not None:
            metrics[metric_name] = float(match.group(1))

    slack_values = [float(match.group(1)) for match in _TIMING_SLACK_RE.finditer(content)]
    if slack_values:
        worst_slack = min(slack_values)
        metrics["worst_slack"] = worst_slack
        metrics["timing_met"] = _bool_metric(worst_slack >= 0.0)
    if _FORMALITY_PASS_RE.search(content):
        metrics["equivalence_passed"] = "true"
    elif _FORMALITY_FAIL_RE.search(content):
        metrics["equivalence_passed"] = "false"
    return metrics


def _report_failure_summary(spec: EDAToolSpecIR, metrics: Mapping[str, MetricValue]) -> str | None:
    if spec.tool_name == "pt_shell" and metrics.get("timing_met") == "false":
        return f"PrimeTime timing report shows negative worst slack: {metrics['worst_slack']}."
    if spec.tool_name == "fm_shell" and metrics.get("equivalence_passed") == "false":
        return "Formality report indicates equivalence failed."
    return None


def _successful_evidence_status(
    spec: EDAToolSpecIR,
    output_hashes: Mapping[str, str],
    metrics: Mapping[str, MetricValue],
) -> EvidenceStatus:
    if spec.tool_flow != "commercial":
        return "current"
    if spec.tool_name == "dc_shell" and all(
        _metric_path_hashed(metrics, output_hashes, key)
        for key in ("synth_netlist_path", "area_report_path", "timing_report_path")
    ):
        return "paper-claimable"
    if (
        spec.tool_name == "fm_shell"
        and metrics.get("equivalence_passed") == "true"
        and _metric_path_hashed(metrics, output_hashes, "equivalence_report_path")
    ):
        return "paper-claimable"
    if (
        spec.tool_name == "pt_shell"
        and metrics.get("timing_met") == "true"
        and _metric_path_hashed(metrics, output_hashes, "timing_report_path")
    ):
        return "paper-claimable"
    return "current"


def _metric_path_hashed(
    metrics: Mapping[str, MetricValue], output_hashes: Mapping[str, str], key: str
) -> bool:
    value = metrics.get(key)
    return isinstance(value, str) and value in output_hashes


def _commercial_vcs_sim_spec() -> EDAToolSpecIR:
    return EDAToolSpecIR(
        tool_flow="commercial",
        tool_name="vcs-simv",
        gate_level="sim_gold",
        command=["<sim-output>"],
        claim_scope="golden-simulation",
    )


def _sim_output_path(rtl: RTLArtifactIR, log_dir: Path, *, tool_flow: ToolFlowName) -> Path:
    prefix = "vcs" if tool_flow == "commercial" else "icarus"
    return log_dir / f"{rtl.candidate_id}-{prefix}-sim.out"


def _write_synthesis_script(rtl: RTLArtifactIR, log_dir: Path, config: RunConfig) -> Path:
    script_path = _synthesis_script_path(rtl, log_dir)
    rtl_paths = _rtl_paths(rtl)
    target_library = _tcl_list(config.synthesis_target_library)
    link_library = _tcl_list(config.synthesis_link_library)
    target_block = (
        f"set target_library {target_library}\n"
        if config.synthesis_target_library
        else "# Configure PRISM_SYNTH_TARGET_LIBRARY to enable dc_shell synthesis.\n"
    )
    if config.synthesis_link_library:
        link_block = f'set link_library [concat "*" {link_library} $target_library]\n'
    elif config.synthesis_target_library:
        link_block = 'set link_library [concat "*" $target_library]\n'
    else:
        link_block = ""
    clock_block = ""
    if config.synthesis_clock_period_ns is not None:
        clock_block = (
            f"if {{[sizeof_collection [get_ports clk -quiet]] > 0}} {{\n"
            f"    create_clock -name prism_clk -period {config.synthesis_clock_period_ns:g} "
            "[get_ports clk]\n"
            "}\n"
        )
    netlist_path = _tcl_braced(_synthesis_netlist_path(rtl, log_dir).as_posix())
    area_report_path = _tcl_braced(_synthesis_area_report_path(rtl, log_dir).as_posix())
    timing_report_path = _tcl_braced(_synthesis_timing_report_path(rtl, log_dir).as_posix())
    content = "\n".join(
        [
            "# PRISM-RTL generated Design Compiler synthesis script.",
            f"set top_module {_tcl_braced(rtl.top_module)}",
            f"set rtl_files [list {' '.join(_tcl_braced(path.as_posix()) for path in rtl_paths)}]",
            target_block.rstrip(),
            link_block.rstrip(),
            f"set netlist_path {netlist_path}",
            f"set area_report_path {area_report_path}",
            f"set timing_report_path {timing_report_path}",
            clock_block.rstrip(),
            "foreach rtl_file $rtl_files {",
            "    read_file -format sverilog $rtl_file",
            "}",
            "current_design $top_module",
            "link",
            "uniquify",
            "check_design",
            "compile",
            f"report_area > {area_report_path}",
            f"report_timing -max_paths 10 > {timing_report_path}",
            f"write -format verilog -hierarchy -output {netlist_path}",
            "quit",
            "",
        ]
    )
    script_path.write_text(content, encoding="utf-8")
    return script_path


def _synthesis_script_path(rtl: RTLArtifactIR, log_dir: Path) -> Path:
    return log_dir / f"{rtl.candidate_id}-dc-synth.tcl"


def _synthesis_netlist_path(rtl: RTLArtifactIR, log_dir: Path) -> Path:
    return log_dir / f"{rtl.candidate_id}-synth.v"


def _synthesis_area_report_path(rtl: RTLArtifactIR, log_dir: Path) -> Path:
    return log_dir / f"{rtl.candidate_id}-dc-area.rpt"


def _synthesis_timing_report_path(rtl: RTLArtifactIR, log_dir: Path) -> Path:
    return log_dir / f"{rtl.candidate_id}-dc-timing.rpt"


def _write_equivalence_script(rtl: RTLArtifactIR, log_dir: Path) -> Path:
    script_path = _equivalence_script_path(rtl, log_dir)
    reference_files = " ".join(_tcl_braced(path.as_posix()) for path in _rtl_paths(rtl))
    implementation_file = _tcl_braced(_synthesis_netlist_path(rtl, log_dir).as_posix())
    report_path = _tcl_braced(_equivalence_report_path(rtl, log_dir).as_posix())
    content = "\n".join(
        [
            "# PRISM-RTL generated Formality equivalence script.",
            f"set top_module {_tcl_braced(rtl.top_module)}",
            f"set reference_files [list {reference_files}]",
            f"set implementation_file {implementation_file}",
            f"set report_path {report_path}",
            "foreach rtl_file $reference_files {",
            "    read_verilog -r $rtl_file",
            "}",
            "read_verilog -i $implementation_file",
            "set_top r:/WORK/$top_module",
            "set_top i:/WORK/$top_module",
            "match",
            "verify",
            f"report_verification > {report_path}",
            "quit",
            "",
        ]
    )
    script_path.write_text(content, encoding="utf-8")
    return script_path


def _write_timing_script(rtl: RTLArtifactIR, log_dir: Path, config: RunConfig) -> Path:
    script_path = _timing_script_path(rtl, log_dir)
    netlist_path = _tcl_braced(_synthesis_netlist_path(rtl, log_dir).as_posix())
    report_path = _tcl_braced(_primetime_timing_report_path(rtl, log_dir).as_posix())
    target_block = (
        f"set target_library {_tcl_list(config.synthesis_target_library)}"
        if config.synthesis_target_library
        else "# Configure PRISM_SYNTH_TARGET_LIBRARY to enable pt_shell timing."
    )
    if config.synthesis_link_library:
        link_block = (
            f'set link_library [concat "*" {_tcl_list(config.synthesis_link_library)} '
            "$target_library]"
        )
    elif config.synthesis_target_library:
        link_block = 'set link_library [concat "*" $target_library]'
    else:
        link_block = ""
    clock_block = ""
    if config.synthesis_clock_period_ns is not None:
        clock_block = (
            f"if {{[sizeof_collection [get_ports clk -quiet]] > 0}} {{\n"
            f"    create_clock -name prism_clk -period {config.synthesis_clock_period_ns:g} "
            "[get_ports clk]\n"
            "}"
        )
    content = "\n".join(
        [
            "# PRISM-RTL generated PrimeTime timing script.",
            f"set top_module {_tcl_braced(rtl.top_module)}",
            f"set netlist_file {netlist_path}",
            f"set report_path {report_path}",
            target_block,
            link_block,
            "read_verilog $netlist_file",
            "current_design $top_module",
            "link_design $top_module",
            clock_block,
            f"report_timing -max_paths 10 > {report_path}",
            "quit",
            "",
        ]
    )
    script_path.write_text(content, encoding="utf-8")
    return script_path


def _equivalence_script_path(rtl: RTLArtifactIR, log_dir: Path) -> Path:
    return log_dir / f"{rtl.candidate_id}-fm-equivalence.tcl"


def _timing_script_path(rtl: RTLArtifactIR, log_dir: Path) -> Path:
    return log_dir / f"{rtl.candidate_id}-pt-timing.tcl"


def _equivalence_report_path(rtl: RTLArtifactIR, log_dir: Path) -> Path:
    return log_dir / f"{rtl.candidate_id}-fm-equivalence.rpt"


def _primetime_timing_report_path(rtl: RTLArtifactIR, log_dir: Path) -> Path:
    return log_dir / f"{rtl.candidate_id}-pt-timing.rpt"


def _scripted_backend_input_hashes(
    input_hashes: dict[str, str], script_path: Path, netlist_path: Path
) -> dict[str, str]:
    hashes = {**input_hashes, script_path.as_posix(): sha256_file(script_path)}
    if netlist_path.exists():
        hashes[netlist_path.as_posix()] = sha256_file(netlist_path)
    return hashes


def _scripted_backend_metrics(*, script_path: Path, netlist_path: Path) -> dict[str, str]:
    return {
        "script_path": script_path.as_posix(),
        "synth_netlist_path": netlist_path.as_posix(),
        "synth_netlist_available": _bool_metric(netlist_path.exists()),
    }


def _tcl_list(raw: str | None) -> str:
    if raw is None:
        return "[list]"
    return "[list " + " ".join(_tcl_braced(part) for part in raw.split()) + "]"


def _tcl_braced(value: str) -> str:
    return "{" + value.replace("}", "\\}") + "}"


def _bool_metric(value: bool) -> str:
    return "true" if value else "false"


def _input_hashes(rtl: RTLArtifactIR, verification: VerificationPlanIR) -> dict[str, str]:
    return {artifact.path: artifact.sha256 for artifact in rtl.files + verification.testbenches}


def _rtl_paths(rtl: RTLArtifactIR) -> list[Path]:
    return [Path(artifact.path) for artifact in rtl.files]


def _testbench_paths(verification: VerificationPlanIR) -> list[Path]:
    return [
        Path(artifact.path) for artifact in verification.testbenches if artifact.kind == "testbench"
    ]


def _candidate_tool_log_dir(rtl: RTLArtifactIR, verification: VerificationPlanIR) -> Path:
    for artifact in [*rtl.files, *verification.testbenches]:
        path = Path(artifact.path)
        if path.parent.name in {"rtl", "verify"}:
            return path.parent.parent / "tool_logs"
    return Path.cwd() / "tool_logs" / rtl.candidate_id


def _decode_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _failure_summary(tool_name: str, output: str, return_code: int) -> str:
    first_line = next((line.strip() for line in output.splitlines() if line.strip()), "")
    suffix = f": {first_line}" if first_line else "."
    return f"{tool_name} exited with return code {return_code}{suffix}"


def _looks_like_tool_runtime_unavailable(output: str) -> bool:
    lowered = output.lower()
    unavailable_markers = [
        "can't locate findbin.pm",
        "error while loading shared libraries",
        "cannot execute",
        "command not found",
        "no such file or directory",
        "permission denied",
        "license checkout",
        "cannot obtain license",
        "failed to check out a license",
        "license server",
        "licensing error",
    ]
    return any(marker in lowered for marker in unavailable_markers)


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
