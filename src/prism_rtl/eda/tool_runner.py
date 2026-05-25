from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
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
            if found is None:
                evidence.append(
                    _missing_tool_evidence(
                        spec=spec,
                        run_id=run_id,
                        candidate_id=candidate_id,
                        input_hashes=input_hashes,
                        config=config,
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


def _detected_tool_evidence(
    *,
    spec: EDAToolSpecIR,
    found: str,
    run_id: str,
    candidate_id: str,
    input_hashes: dict[str, str],
    config: RunConfig,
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
        command=spec.command,
        cwd=str(Path.cwd()),
        redacted_env={},
        timeout_seconds=config.timeout_seconds,
        return_code=return_code,
        verdict=verdict,
        status=status,
        started_at=now,
        completed_at=now,
        input_artifact_hashes=input_hashes,
        metrics={
            "available": "false",
            "detected_path": "",
            "claim_scope": spec.claim_scope,
        },
        log_digest=sha256_text(
            stable_json_hash(spec.model_dump(mode="json")) + f":missing:{verdict}:{status}"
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
        input_artifact_hashes=input_hashes,
        metrics={
            "available": "true",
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
    verdict: EvidenceVerdict = "pass" if return_code == 0 else "fail"
    status: EvidenceStatus = "current"
    summary = None
    if timed_out:
        summary = f"{spec.tool_name} timed out after {config.timeout_seconds} seconds."
    elif return_code != 0:
        summary = _failure_summary(spec.tool_name, stderr or stdout, return_code)
        if config.allow_skip_missing_tools and _looks_like_tool_runtime_unavailable(
            stderr or stdout
        ):
            verdict = "skip"
            status = "skipped"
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
        input_artifact_hashes=input_hashes,
        output_artifact_hashes=output_hashes,
        metrics={
            "available": "true",
            "claim_scope": spec.claim_scope,
            "stdout_bytes": str(len(stdout.encode("utf-8"))),
            "stderr_bytes": str(len(stderr.encode("utf-8"))),
        },
        log_digest=sha256_file(log_path),
        failure_summary=summary,
    )


def _render_command(
    spec: EDAToolSpecIR,
    rtl: RTLArtifactIR,
    verification: VerificationPlanIR,
    log_dir: Path,
) -> list[str]:
    rtl_paths = _rtl_paths(rtl)
    testbench_paths = _testbench_paths(verification)
    first_rtl = rtl_paths[0].as_posix() if rtl_paths else "<rtl>"
    first_testbench = testbench_paths[0].as_posix() if testbench_paths else "<testbench>"
    sim_output = _sim_output_path(rtl, log_dir, tool_flow=spec.tool_flow).as_posix()
    rendered: list[str] = []
    for token in spec.command:
        if token == "<rtl>":
            rendered.extend(path.as_posix() for path in rtl_paths)
        elif token == "<testbench>":
            rendered.extend(path.as_posix() for path in testbench_paths)
        elif token == "<sim-output>":
            rendered.append(sim_output)
        else:
            rendered.append(
                token.replace("<rtl>", first_rtl)
                .replace("<testbench>", first_testbench)
                .replace("<sim-output>", sim_output)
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
