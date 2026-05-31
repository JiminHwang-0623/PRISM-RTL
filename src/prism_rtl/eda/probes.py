from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.eda.parsers import (
    parse_dc_report,
    parse_formality_report,
    parse_primetime_report,
    parse_vcs_report,
)
from prism_rtl.ir.base import PrismBaseModel, sha256_file, sha256_text
from prism_rtl.ir.eda import EdaParsedReportIR
from prism_rtl.package.manifest import build_probe_run_package_manifest

ProbeStatus = Literal["planned", "skipped", "pass", "fail"]
VCS_PROBE_TOP = "prism_vcs_probe_top.sv"
VCS_PROBE_TESTBENCH = "prism_vcs_probe_tb.sv"
DC_PROBE_RTL = "prism_dc_probe_top.v"
DC_PROBE_SCRIPT = "prism_dc_probe.tcl"
FM_PROBE_SCRIPT = "prism_fm_probe.tcl"
PT_PROBE_SCRIPT = "prism_pt_probe.tcl"


class EdaProbeCommandIR(PrismBaseModel):
    command: list[str]
    return_code: int | None = None
    ok: bool | None = None
    stdout_excerpt: str = ""
    stderr_excerpt: str = ""


class EdaProbeResultIR(PrismBaseModel):
    probe_id: str
    phase: Literal["vcs_minimal", "dc_minimal", "formality_minimal", "primetime_minimal"]
    tool_name: str
    work_dir: str
    manifest_path: str | None = None
    run_package_manifest_path: str | None = None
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
        return _finalize_probe_result(
            EdaProbeResultIR(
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
        )
    if tool_path is None:
        return _finalize_probe_result(
            EdaProbeResultIR(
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
        )

    commands: list[EdaProbeCommandIR] = []
    output_hashes: dict[str, str] = {}
    parsed_reports: list[EdaParsedReportIR] = []
    compile_result = _run_command(
        [tool_path, *compile_command[1:]],
        redacted_command=compile_command,
        cwd=work_dir,
        timeout_seconds=timeout_seconds,
        redact_values=[tool_path],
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
        return _finalize_probe_result(
            EdaProbeResultIR(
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
        )

    simv_path = work_dir / "simv"
    if not simv_path.exists():
        return _finalize_probe_result(
            EdaProbeResultIR(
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
        )

    output_hashes[simv_path.as_posix()] = sha256_file(simv_path)
    sim_result = _run_command(
        [simv_path.as_posix()],
        redacted_command=["./simv"],
        cwd=work_dir,
        timeout_seconds=timeout_seconds,
        redact_values=[simv_path.as_posix()],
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
    return _finalize_probe_result(
        EdaProbeResultIR(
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
    )


def run_dc_minimal_probe(
    *,
    work_root: str | Path = "/tmp/prism-rtl-probes",
    execute: bool = False,
    timeout_seconds: int = 60,
    target_library: str | None = None,
    link_library: str | None = None,
    clock_period_ns: float | None = None,
) -> EdaProbeResultIR:
    work_dir = Path(work_root) / "dc_minimal"
    work_dir.mkdir(parents=True, exist_ok=True)
    rtl_path = work_dir / DC_PROBE_RTL
    script_path = work_dir / DC_PROBE_SCRIPT
    area_report = work_dir / "dc_area.rpt"
    timing_report = work_dir / "dc_timing.rpt"
    netlist_path = work_dir / "dc_probe_synth.v"
    rtl_path.write_text(_dc_probe_rtl(), encoding="utf-8")
    script_path.write_text(
        _dc_probe_script(
            target_library=target_library,
            link_library=link_library,
            clock_period_ns=clock_period_ns,
            rtl_path=rtl_path,
            area_report=area_report,
            timing_report=timing_report,
            netlist_path=netlist_path,
        ),
        encoding="utf-8",
    )

    tool_path = shutil.which("dc_shell")
    command = ["dc_shell", "-f", DC_PROBE_SCRIPT]
    input_hashes = {
        rtl_path.as_posix(): sha256_file(rtl_path),
        script_path.as_posix(): sha256_file(script_path),
    }
    if not execute:
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="dc_minimal",
                tool_name="dc_shell",
                work_dir=work_dir.as_posix(),
                execute=False,
                available=tool_path is not None,
                status="planned",
                commands=[EdaProbeCommandIR(command=command)],
                input_artifact_hashes=input_hashes,
                notes=["Probe files were prepared; pass --execute to invoke Design Compiler."],
            )
        )
    if tool_path is None:
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="dc_minimal",
                tool_name="dc_shell",
                work_dir=work_dir.as_posix(),
                execute=True,
                available=False,
                status="skipped",
                commands=[EdaProbeCommandIR(command=command, ok=False)],
                input_artifact_hashes=input_hashes,
                notes=["dc_shell executable was not found on PATH."],
            )
        )
    if not target_library:
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="dc_minimal",
                tool_name="dc_shell",
                work_dir=work_dir.as_posix(),
                execute=True,
                available=True,
                status="skipped",
                commands=[EdaProbeCommandIR(command=command, ok=False)],
                input_artifact_hashes=input_hashes,
                notes=[
                    "Design Compiler probe requires PRISM_SYNTH_TARGET_LIBRARY or "
                    "--synthesis-target-library."
                ],
            )
        )

    output_hashes: dict[str, str] = {}
    result = _run_command(
        [tool_path, "-f", DC_PROBE_SCRIPT],
        redacted_command=command,
        cwd=work_dir,
        timeout_seconds=timeout_seconds,
        redact_values=_redact_values(tool_path, target_library, link_library),
    )
    _write_probe_log(work_dir / "dc_shell.stdout.log", result.stdout_excerpt, output_hashes)
    _write_probe_log(work_dir / "dc_shell.stderr.log", result.stderr_excerpt, output_hashes)
    parsed_reports: list[EdaParsedReportIR] = [
        parse_dc_report(
            f"{result.stdout_excerpt}\n{result.stderr_excerpt}",
            source_label="dc_shell.log",
        )
    ]
    for report_path in (area_report, timing_report):
        if report_path.exists():
            output_hashes[report_path.as_posix()] = sha256_file(report_path)
            parsed_reports.append(
                parse_dc_report(
                    report_path.read_text(encoding="utf-8", errors="replace"),
                    source_label=report_path.name,
                    source_path=report_path.as_posix(),
                )
            )
    if netlist_path.exists():
        output_hashes[netlist_path.as_posix()] = sha256_file(netlist_path)
    status: ProbeStatus = (
        "pass"
        if result.ok and all(report.verdict != "fail" for report in parsed_reports)
        else "fail"
    )
    return _finalize_probe_result(
        EdaProbeResultIR(
            probe_id=_probe_id(work_dir),
            phase="dc_minimal",
            tool_name="dc_shell",
            work_dir=work_dir.as_posix(),
            execute=True,
            available=True,
            status=status,
            commands=[result],
            input_artifact_hashes=input_hashes,
            output_artifact_hashes=output_hashes,
            parsed_reports=parsed_reports,
        )
    )


def run_formality_minimal_probe(
    *,
    work_root: str | Path = "/tmp/prism-rtl-probes",
    execute: bool = False,
    timeout_seconds: int = 60,
) -> EdaProbeResultIR:
    work_dir = Path(work_root) / "formality_minimal"
    work_dir.mkdir(parents=True, exist_ok=True)
    dc_work_dir = Path(work_root) / "dc_minimal"
    reference_rtl = dc_work_dir / DC_PROBE_RTL
    synth_netlist = dc_work_dir / "dc_probe_synth.v"
    report_path = work_dir / "fm_equivalence.rpt"
    script_path = work_dir / FM_PROBE_SCRIPT
    script_path.write_text(
        _formality_probe_script(
            reference_rtl=reference_rtl,
            synth_netlist=synth_netlist,
            report_path=report_path,
        ),
        encoding="utf-8",
    )

    tool_path = shutil.which("fm_shell")
    command = ["fm_shell", "-f", FM_PROBE_SCRIPT]
    input_hashes = {script_path.as_posix(): sha256_file(script_path)}
    if reference_rtl.exists():
        input_hashes[reference_rtl.as_posix()] = sha256_file(reference_rtl)
    if synth_netlist.exists():
        input_hashes[synth_netlist.as_posix()] = sha256_file(synth_netlist)
    if not execute:
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="formality_minimal",
                tool_name="fm_shell",
                work_dir=work_dir.as_posix(),
                execute=False,
                available=tool_path is not None,
                status="planned",
                commands=[EdaProbeCommandIR(command=command)],
                input_artifact_hashes=input_hashes,
                notes=["Probe files were prepared; pass --execute to invoke Formality."],
            )
        )
    if tool_path is None:
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="formality_minimal",
                tool_name="fm_shell",
                work_dir=work_dir.as_posix(),
                execute=True,
                available=False,
                status="skipped",
                commands=[EdaProbeCommandIR(command=command, ok=False)],
                input_artifact_hashes=input_hashes,
                notes=["fm_shell executable was not found on PATH."],
            )
        )
    if not reference_rtl.exists() or not synth_netlist.exists():
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="formality_minimal",
                tool_name="fm_shell",
                work_dir=work_dir.as_posix(),
                execute=True,
                available=True,
                status="skipped",
                commands=[EdaProbeCommandIR(command=command, ok=False)],
                input_artifact_hashes=input_hashes,
                notes=[
                    "Formality probe requires dc_minimal reference RTL and synthesized netlist."
                ],
            )
        )

    output_hashes: dict[str, str] = {}
    result = _run_command(
        [tool_path, "-f", FM_PROBE_SCRIPT],
        redacted_command=command,
        cwd=work_dir,
        timeout_seconds=timeout_seconds,
        redact_values=[tool_path, reference_rtl.as_posix(), synth_netlist.as_posix()],
    )
    _write_probe_log(work_dir / "fm_shell.stdout.log", result.stdout_excerpt, output_hashes)
    _write_probe_log(work_dir / "fm_shell.stderr.log", result.stderr_excerpt, output_hashes)
    parsed_reports: list[EdaParsedReportIR] = [
        parse_formality_report(
            f"{result.stdout_excerpt}\n{result.stderr_excerpt}",
            source_label="fm_shell.log",
        )
    ]
    if report_path.exists():
        output_hashes[report_path.as_posix()] = sha256_file(report_path)
        parsed_reports.append(
            parse_formality_report(
                report_path.read_text(encoding="utf-8", errors="replace"),
                source_label=report_path.name,
                source_path=report_path.as_posix(),
            )
        )
    status: ProbeStatus = (
        "pass"
        if result.ok and all(report.verdict != "fail" for report in parsed_reports)
        else "fail"
    )
    return _finalize_probe_result(
        EdaProbeResultIR(
            probe_id=_probe_id(work_dir),
            phase="formality_minimal",
            tool_name="fm_shell",
            work_dir=work_dir.as_posix(),
            execute=True,
            available=True,
            status=status,
            commands=[result],
            input_artifact_hashes=input_hashes,
            output_artifact_hashes=output_hashes,
            parsed_reports=parsed_reports,
        )
    )


def run_primetime_minimal_probe(
    *,
    work_root: str | Path = "/tmp/prism-rtl-probes",
    execute: bool = False,
    timeout_seconds: int = 60,
    target_library: str | None = None,
    link_library: str | None = None,
    clock_period_ns: float | None = None,
) -> EdaProbeResultIR:
    work_dir = Path(work_root) / "primetime_minimal"
    work_dir.mkdir(parents=True, exist_ok=True)
    dc_work_dir = Path(work_root) / "dc_minimal"
    synth_netlist = dc_work_dir / "dc_probe_synth.v"
    report_path = work_dir / "pt_timing.rpt"
    script_path = work_dir / PT_PROBE_SCRIPT
    script_path.write_text(
        _primetime_probe_script(
            synth_netlist=synth_netlist,
            report_path=report_path,
            target_library=target_library,
            link_library=link_library,
            clock_period_ns=clock_period_ns,
        ),
        encoding="utf-8",
    )

    tool_path = shutil.which("pt_shell")
    command = ["pt_shell", "-f", PT_PROBE_SCRIPT]
    input_hashes = {script_path.as_posix(): sha256_file(script_path)}
    if synth_netlist.exists():
        input_hashes[synth_netlist.as_posix()] = sha256_file(synth_netlist)
    if not execute:
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="primetime_minimal",
                tool_name="pt_shell",
                work_dir=work_dir.as_posix(),
                execute=False,
                available=tool_path is not None,
                status="planned",
                commands=[EdaProbeCommandIR(command=command)],
                input_artifact_hashes=input_hashes,
                notes=["Probe files were prepared; pass --execute to invoke PrimeTime."],
            )
        )
    if tool_path is None:
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="primetime_minimal",
                tool_name="pt_shell",
                work_dir=work_dir.as_posix(),
                execute=True,
                available=False,
                status="skipped",
                commands=[EdaProbeCommandIR(command=command, ok=False)],
                input_artifact_hashes=input_hashes,
                notes=["pt_shell executable was not found on PATH."],
            )
        )
    if not synth_netlist.exists():
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="primetime_minimal",
                tool_name="pt_shell",
                work_dir=work_dir.as_posix(),
                execute=True,
                available=True,
                status="skipped",
                commands=[EdaProbeCommandIR(command=command, ok=False)],
                input_artifact_hashes=input_hashes,
                notes=["PrimeTime probe requires dc_minimal synthesized netlist."],
            )
        )
    if not target_library:
        return _finalize_probe_result(
            EdaProbeResultIR(
                probe_id=_probe_id(work_dir),
                phase="primetime_minimal",
                tool_name="pt_shell",
                work_dir=work_dir.as_posix(),
                execute=True,
                available=True,
                status="skipped",
                commands=[EdaProbeCommandIR(command=command, ok=False)],
                input_artifact_hashes=input_hashes,
                notes=[
                    "PrimeTime probe requires PRISM_SYNTH_TARGET_LIBRARY or "
                    "--synthesis-target-library."
                ],
            )
        )

    output_hashes: dict[str, str] = {}
    result = _run_command(
        [tool_path, "-f", PT_PROBE_SCRIPT],
        redacted_command=command,
        cwd=work_dir,
        timeout_seconds=timeout_seconds,
        redact_values=_redact_values(
            tool_path, target_library, link_library, synth_netlist.as_posix()
        ),
    )
    _write_probe_log(work_dir / "pt_shell.stdout.log", result.stdout_excerpt, output_hashes)
    _write_probe_log(work_dir / "pt_shell.stderr.log", result.stderr_excerpt, output_hashes)
    parsed_reports: list[EdaParsedReportIR] = [
        parse_primetime_report(
            f"{result.stdout_excerpt}\n{result.stderr_excerpt}",
            source_label="pt_shell.log",
        )
    ]
    if report_path.exists():
        output_hashes[report_path.as_posix()] = sha256_file(report_path)
        parsed_reports.append(
            parse_primetime_report(
                report_path.read_text(encoding="utf-8", errors="replace"),
                source_label=report_path.name,
                source_path=report_path.as_posix(),
            )
        )
    status: ProbeStatus = (
        "pass"
        if result.ok and all(report.verdict != "fail" for report in parsed_reports)
        else "fail"
    )
    return _finalize_probe_result(
        EdaProbeResultIR(
            probe_id=_probe_id(work_dir),
            phase="primetime_minimal",
            tool_name="pt_shell",
            work_dir=work_dir.as_posix(),
            execute=True,
            available=True,
            status=status,
            commands=[result],
            input_artifact_hashes=input_hashes,
            output_artifact_hashes=output_hashes,
            parsed_reports=parsed_reports,
        )
    )


def load_probe_result(path: str | Path) -> EdaProbeResultIR:
    return EdaProbeResultIR.model_validate_json(Path(path).read_text(encoding="utf-8"))


def _run_command(
    command: list[str],
    *,
    redacted_command: list[str],
    cwd: Path,
    timeout_seconds: int,
    redact_values: list[str] | None = None,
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
            stdout_excerpt=_excerpt(exc.stdout, redact_values=redact_values),
            stderr_excerpt=_excerpt(exc.stderr, redact_values=redact_values),
        )
    except OSError as exc:
        return EdaProbeCommandIR(
            command=redacted_command,
            return_code=None,
            ok=False,
            stderr_excerpt=_excerpt(f"{type(exc).__name__}: {exc}", redact_values=redact_values),
        )
    return EdaProbeCommandIR(
        command=redacted_command,
        return_code=completed.returncode,
        ok=completed.returncode == 0,
        stdout_excerpt=_excerpt(completed.stdout, redact_values=redact_values),
        stderr_excerpt=_excerpt(completed.stderr, redact_values=redact_values),
    )


def _write_probe_log(path: Path, content: str, output_hashes: dict[str, str]) -> None:
    path.write_text(content, encoding="utf-8")
    output_hashes[path.as_posix()] = sha256_file(path)


def _finalize_probe_result(result: EdaProbeResultIR) -> EdaProbeResultIR:
    manifest_path = Path(result.work_dir) / "probe_result.json"
    package_manifest_path = Path(result.work_dir) / "run_package_manifest.json"
    finalized = result.model_copy(
        update={
            "manifest_path": manifest_path.as_posix(),
            "run_package_manifest_path": package_manifest_path.as_posix(),
        }
    )
    manifest_path.write_text(finalized.model_dump_json(indent=2), encoding="utf-8")
    package_manifest = build_probe_run_package_manifest(finalized)
    package_manifest_path.write_text(
        package_manifest.model_dump_json(indent=2),
        encoding="utf-8",
    )
    return finalized


def _excerpt(
    value: str | bytes | None,
    *,
    limit: int = 1200,
    redact_values: list[str] | None = None,
) -> str:
    if value is None:
        return ""
    text = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value
    return _redact_text(text.strip(), redact_values=redact_values)[:limit]


def _redact_values(*values: str | None) -> list[str]:
    return [value for value in values if value]


def _redact_text(text: str, *, redact_values: list[str] | None = None) -> str:
    redacted = text
    for value in redact_values or []:
        redacted = redacted.replace(value, "<redacted>")
    return redacted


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


def _dc_probe_rtl() -> str:
    return "\n".join(
        [
            "module prism_dc_probe_top(input a, input b, output y);",
            "  assign y = a & b;",
            "endmodule",
            "",
        ]
    )


def _dc_probe_script(
    *,
    target_library: str | None,
    link_library: str | None,
    clock_period_ns: float | None,
    rtl_path: Path,
    area_report: Path,
    timing_report: Path,
    netlist_path: Path,
) -> str:
    clock_period = clock_period_ns if clock_period_ns is not None else 1.0
    link_library_value = link_library or "* $target_library"
    target_library_value = target_library or ""
    return "\n".join(
        [
            "# PRISM-RTL generated Design Compiler probe script.",
            f"set_app_var target_library {{{target_library_value}}}",
            f"set_app_var link_library {{{link_library_value}}}",
            f"read_verilog {{{rtl_path.as_posix()}}}",
            "current_design prism_dc_probe_top",
            "link",
            f"create_clock -period {clock_period} [get_ports a]",
            "compile_ultra",
            f"report_area > {{{area_report.as_posix()}}}",
            f"report_timing > {{{timing_report.as_posix()}}}",
            f"write -format verilog -hierarchy -output {{{netlist_path.as_posix()}}}",
            "exit",
            "",
        ]
    )


def _formality_probe_script(
    *,
    reference_rtl: Path,
    synth_netlist: Path,
    report_path: Path,
) -> str:
    return "\n".join(
        [
            "# PRISM-RTL generated Formality probe script.",
            "set_svf -off",
            f"read_verilog -container r -libname WORK {{{reference_rtl.as_posix()}}}",
            f"read_verilog -container i -libname WORK {{{synth_netlist.as_posix()}}}",
            "set_top r:/WORK/prism_dc_probe_top",
            "set_top i:/WORK/prism_dc_probe_top",
            "match",
            "verify",
            f"report_failing_points > {{{report_path.as_posix()}}}",
            "exit",
            "",
        ]
    )


def _primetime_probe_script(
    *,
    synth_netlist: Path,
    report_path: Path,
    target_library: str | None,
    link_library: str | None,
    clock_period_ns: float | None,
) -> str:
    clock_period = clock_period_ns if clock_period_ns is not None else 1.0
    link_library_value = link_library or target_library or ""
    return "\n".join(
        [
            "# PRISM-RTL generated PrimeTime probe script.",
            f"set target_library {{{target_library or ''}}}",
            f"set link_library {{{link_library_value}}}",
            f"read_verilog {{{synth_netlist.as_posix()}}}",
            "current_design prism_dc_probe_top",
            "link_design",
            f"create_clock -period {clock_period} [get_ports a]",
            "update_timing",
            f"report_timing > {{{report_path.as_posix()}}}",
            "exit",
            "",
        ]
    )
