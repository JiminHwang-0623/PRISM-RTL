from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.eda.parsers import parse_vcs_report
from prism_rtl.ir.base import PrismBaseModel, sha256_file, sha256_text
from prism_rtl.ir.eda import EdaParsedReportIR

ProbeStatus = Literal["planned", "skipped", "pass", "fail"]
VCS_PROBE_TOP = "prism_vcs_probe_top.sv"
VCS_PROBE_TESTBENCH = "prism_vcs_probe_tb.sv"


class EdaProbeCommandIR(PrismBaseModel):
    command: list[str]
    return_code: int | None = None
    ok: bool | None = None
    stdout_excerpt: str = ""
    stderr_excerpt: str = ""


class EdaProbeResultIR(PrismBaseModel):
    probe_id: str
    phase: Literal["vcs_minimal"]
    tool_name: str
    work_dir: str
    execute: bool
    available: bool
    status: ProbeStatus
    commands: list[EdaProbeCommandIR] = Field(default_factory=list)
    input_artifact_hashes: dict[str, str] = Field(default_factory=dict)
    output_artifact_hashes: dict[str, str] = Field(default_factory=dict)
    parsed_reports: list[EdaParsedReportIR] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def run_vcs_minimal_probe(
    *,
    work_root: str | Path = "/tmp/prism-rtl-probes",
    execute: bool = False,
    timeout_seconds: int = 30,
) -> EdaProbeResultIR:
    work_dir = Path(work_root) / "vcs_minimal"
    work_dir.mkdir(parents=True, exist_ok=True)
    top_path = work_dir / VCS_PROBE_TOP
    tb_path = work_dir / VCS_PROBE_TESTBENCH
    top_path.write_text(_vcs_probe_top(), encoding="utf-8")
    tb_path.write_text(_vcs_probe_testbench(), encoding="utf-8")

    tool_path = shutil.which("vcs")
    compile_command = [
        "vcs",
        "-full64",
        "-sverilog",
        "-o",
        "simv",
        VCS_PROBE_TOP,
        VCS_PROBE_TESTBENCH,
    ]
    input_hashes = {
        top_path.as_posix(): sha256_file(top_path),
        tb_path.as_posix(): sha256_file(tb_path),
    }
    if not execute:
        return EdaProbeResultIR(
            probe_id=_probe_id(work_dir),
            phase="vcs_minimal",
            tool_name="vcs",
            work_dir=work_dir.as_posix(),
            execute=False,
            available=tool_path is not None,
            status="planned",
            commands=[EdaProbeCommandIR(command=compile_command)],
            input_artifact_hashes=input_hashes,
            notes=["Probe files were prepared; pass --execute to invoke VCS."],
        )
    if tool_path is None:
        return EdaProbeResultIR(
            probe_id=_probe_id(work_dir),
            phase="vcs_minimal",
            tool_name="vcs",
            work_dir=work_dir.as_posix(),
            execute=True,
            available=False,
            status="skipped",
            commands=[EdaProbeCommandIR(command=compile_command, ok=False)],
            input_artifact_hashes=input_hashes,
            notes=["vcs executable was not found on PATH."],
        )

    commands: list[EdaProbeCommandIR] = []
    output_hashes: dict[str, str] = {}
    parsed_reports: list[EdaParsedReportIR] = []
    compile_result = _run_command(
        [tool_path, *compile_command[1:]],
        redacted_command=compile_command,
        cwd=work_dir,
        timeout_seconds=timeout_seconds,
    )
    commands.append(compile_result)
    _write_probe_log(
        work_dir / "vcs_compile.stdout.log", compile_result.stdout_excerpt, output_hashes
    )
    _write_probe_log(
        work_dir / "vcs_compile.stderr.log", compile_result.stderr_excerpt, output_hashes
    )
    if compile_result.ok is not True:
        parsed_reports.append(
            parse_vcs_report(
                f"{compile_result.stdout_excerpt}\n{compile_result.stderr_excerpt}",
                source_label="vcs_compile.log",
                report_kind="compile_log",
            )
        )
        return EdaProbeResultIR(
            probe_id=_probe_id(work_dir),
            phase="vcs_minimal",
            tool_name="vcs",
            work_dir=work_dir.as_posix(),
            execute=True,
            available=True,
            status="fail",
            commands=commands,
            input_artifact_hashes=input_hashes,
            output_artifact_hashes=output_hashes,
            parsed_reports=parsed_reports,
            notes=["VCS compile failed."],
        )

    simv_path = work_dir / "simv"
    if not simv_path.exists():
        return EdaProbeResultIR(
            probe_id=_probe_id(work_dir),
            phase="vcs_minimal",
            tool_name="vcs",
            work_dir=work_dir.as_posix(),
            execute=True,
            available=True,
            status="fail",
            commands=commands,
            input_artifact_hashes=input_hashes,
            output_artifact_hashes=output_hashes,
            notes=["VCS compile returned success, but simv was not produced."],
        )

    output_hashes[simv_path.as_posix()] = sha256_file(simv_path)
    sim_result = _run_command(
        [simv_path.as_posix()],
        redacted_command=["./simv"],
        cwd=work_dir,
        timeout_seconds=timeout_seconds,
    )
    commands.append(sim_result)
    _write_probe_log(work_dir / "vcs_sim.stdout.log", sim_result.stdout_excerpt, output_hashes)
    _write_probe_log(work_dir / "vcs_sim.stderr.log", sim_result.stderr_excerpt, output_hashes)
    parsed_reports.append(
        parse_vcs_report(
            f"{sim_result.stdout_excerpt}\n{sim_result.stderr_excerpt}",
            source_label="vcs_sim.log",
            report_kind="simulation_log",
        )
    )
    status: ProbeStatus = (
        "pass" if sim_result.ok and parsed_reports[-1].verdict != "fail" else "fail"
    )
    return EdaProbeResultIR(
        probe_id=_probe_id(work_dir),
        phase="vcs_minimal",
        tool_name="vcs",
        work_dir=work_dir.as_posix(),
        execute=True,
        available=True,
        status=status,
        commands=commands,
        input_artifact_hashes=input_hashes,
        output_artifact_hashes=output_hashes,
        parsed_reports=parsed_reports,
    )


def _run_command(
    command: list[str],
    *,
    redacted_command: list[str],
    cwd: Path,
    timeout_seconds: int,
) -> EdaProbeCommandIR:
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        return EdaProbeCommandIR(
            command=redacted_command,
            return_code=None,
            ok=False,
            stdout_excerpt=_excerpt(exc.stdout),
            stderr_excerpt=_excerpt(exc.stderr),
        )
    except OSError as exc:
        return EdaProbeCommandIR(
            command=redacted_command,
            return_code=None,
            ok=False,
            stderr_excerpt=_excerpt(f"{type(exc).__name__}: {exc}"),
        )
    return EdaProbeCommandIR(
        command=redacted_command,
        return_code=completed.returncode,
        ok=completed.returncode == 0,
        stdout_excerpt=_excerpt(completed.stdout),
        stderr_excerpt=_excerpt(completed.stderr),
    )


def _write_probe_log(path: Path, content: str, output_hashes: dict[str, str]) -> None:
    path.write_text(content, encoding="utf-8")
    output_hashes[path.as_posix()] = sha256_file(path)


def _excerpt(value: str | bytes | None, *, limit: int = 1200) -> str:
    if value is None:
        return ""
    text = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value
    return text.strip()[:limit]


def _probe_id(work_dir: Path) -> str:
    return f"probe-{sha256_text(work_dir.resolve(strict=False).as_posix())[:12]}"


def _vcs_probe_top() -> str:
    return "\n".join(
        [
            "module prism_vcs_probe_top(input logic a, output logic y);",
            "  assign y = ~a;",
            "endmodule",
            "",
        ]
    )


def _vcs_probe_testbench() -> str:
    return "\n".join(
        [
            "module prism_vcs_probe_tb;",
            "  logic a;",
            "  logic y;",
            "  prism_vcs_probe_top dut(.a(a), .y(y));",
            "  initial begin",
            "    a = 1'b0;",
            "    #1;",
            "    if (y !== 1'b1) begin",
            '      $display("TEST FAILED");',
            "      $finish(1);",
            "    end",
            '    $display("TEST PASSED");',
            "    $finish;",
            "  end",
            "endmodule",
            "",
        ]
    )
