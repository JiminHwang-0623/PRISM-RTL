from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from prism_rtl.agents.microarchitecture_planner import DeterministicMicroarchitecturePlanner
from prism_rtl.agents.program_analyzer import DeterministicProgramAnalyzer
from prism_rtl.agents.rtl_generator import DeterministicRTLGenerator
from prism_rtl.agents.verification_planner import DeterministicVerificationPlanner
from prism_rtl.config import RunConfig
from prism_rtl.eda.tool_runner import (
    CommercialToolAdapter,
    DetectOnlyToolAdapter,
    FakeToolAdapter,
    OpenSourceToolAdapter,
    adapter_for,
    commercial_tool_specs,
    open_tool_specs,
    tool_config_hash,
)
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.artifacts import RTLArtifactIR
from prism_rtl.ir.verification import VerificationPlanIR


def test_fake_tool_flow_records_fake_only_pass_evidence(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")
    workspace = RunWorkspace.create(tmp_path, "run")
    analysis = DeterministicProgramAnalyzer().analyze(task)
    plan = DeterministicMicroarchitecturePlanner().plan(task, analysis)[0]
    rtl = DeterministicRTLGenerator().generate(task, plan, workspace)
    verification = DeterministicVerificationPlanner().plan(task, plan, rtl, workspace)

    evidence = FakeToolAdapter().run(
        run_id="run",
        candidate_id=plan.candidate_id,
        rtl=rtl,
        verification=verification,
        config=RunConfig(dry_run=True),
    )

    assert evidence
    assert {item.status for item in evidence} == {"fake-only"}
    assert all(item.verdict == "pass" for item in evidence)
    assert {item.contract_hash for item in evidence} == {verification.contract_hash}
    assert {item.tool_config_hash for item in evidence} != {""}
    assert all(item.environment_fingerprint["tool_flow"] == "fake" for item in evidence)
    assert all(item.environment_fingerprint["python_version"] for item in evidence)


def test_detect_only_tool_flow_records_skipped_missing_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prism_rtl.eda.tool_runner.shutil.which", lambda tool: None)
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = DetectOnlyToolAdapter("commercial", commercial_tool_specs()).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="commercial", allow_skip_missing_tools=True),
    )

    assert {item.tool_name for item in evidence} == {"vcs", "dc_shell", "fm_shell", "pt_shell"}
    assert {item.verdict for item in evidence} == {"skip"}
    assert {item.status for item in evidence} == {"skipped"}
    assert {item.metrics["available"] for item in evidence} == {"false"}
    assert {item.contract_hash for item in evidence} == {verification.contract_hash}
    assert {item.tool_config_hash for item in evidence} != {""}
    assert all(item.environment_fingerprint["tool_available"] == "false" for item in evidence)
    assert all(item.failure_summary and "not found" in item.failure_summary for item in evidence)


def test_detect_only_tool_flow_strict_missing_tools_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prism_rtl.eda.tool_runner.shutil.which", lambda tool: None)
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = DetectOnlyToolAdapter("commercial", commercial_tool_specs()).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="commercial", allow_skip_missing_tools=False),
    )

    assert {item.verdict for item in evidence} == {"fail"}
    assert {item.status for item in evidence} == {"current"}
    assert {item.return_code for item in evidence} == {127}


def test_detect_only_tool_flow_detected_tools_remain_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prism_rtl.eda.tool_runner.shutil.which", lambda tool: f"/eda/{tool}")
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = DetectOnlyToolAdapter("commercial", commercial_tool_specs()).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="commercial"),
    )

    assert {item.verdict for item in evidence} == {"skip"}
    assert {item.status for item in evidence} == {"skipped"}
    assert {item.metrics["available"] for item in evidence} == {"true"}
    assert all(
        item.failure_summary and "does not execute" in item.failure_summary for item in evidence
    )


def test_adapter_for_commercial_uses_executing_commercial_adapter() -> None:
    adapter = adapter_for(RunConfig(tool_flow="commercial"))

    assert isinstance(adapter, CommercialToolAdapter)


def test_tool_config_hash_tracks_synthesis_inputs_without_raw_paths() -> None:
    baseline = tool_config_hash(
        RunConfig(tool_flow="commercial", synthesis_target_library="/pdk/slow.db")
    )
    changed = tool_config_hash(
        RunConfig(tool_flow="commercial", synthesis_target_library="/pdk/fast.db")
    )

    assert baseline != changed
    assert "/pdk/slow.db" not in baseline
    assert "/pdk/fast.db" not in changed


def test_commercial_tool_flow_executes_vcs_compile_and_sim_then_detects_later_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: f"/synopsys/bin/{tool}",
    )
    calls: list[list[str]] = []

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        check: bool,
        timeout: int,
    ) -> subprocess.CompletedProcess[str]:
        _ = (cwd, capture_output, text, check, timeout)
        calls.append(command)
        if command[0] == "vcs":
            Path(command[command.index("-o") + 1]).write_text("compiled", encoding="utf-8")
        else:
            assert Path(command[0]).exists()
        return subprocess.CompletedProcess(command, 0, "ok", "")

    monkeypatch.setattr("prism_rtl.eda.tool_runner.subprocess.run", fake_run)
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = CommercialToolAdapter(commercial_tool_specs()).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="commercial"),
    )

    by_tool = {item.tool_name: item for item in evidence}
    assert by_tool["vcs"].gate_level == "compile"
    assert by_tool["vcs"].verdict == "pass"
    assert by_tool["vcs"].status == "current"
    assert by_tool["vcs-simv"].gate_level == "sim_gold"
    assert by_tool["vcs-simv"].verdict == "pass"
    assert by_tool["vcs-simv"].status == "current"
    assert by_tool["dc_shell"].verdict == "skip"
    assert by_tool["fm_shell"].verdict == "skip"
    assert by_tool["pt_shell"].verdict == "skip"
    assert by_tool["dc_shell"].metrics["available"] == "true"
    assert by_tool["dc_shell"].metrics["requires_target_library"] == "true"
    assert str(by_tool["dc_shell"].metrics["script_path"]).endswith("-dc-synth.tcl")
    assert any(path.endswith("-dc-synth.tcl") for path in by_tool["dc_shell"].input_artifact_hashes)
    assert str(by_tool["fm_shell"].metrics["script_path"]).endswith("-fm-equivalence.tcl")
    assert by_tool["fm_shell"].metrics["missing_synth_netlist"] == "true"
    assert any(
        path.endswith("-fm-equivalence.tcl") for path in by_tool["fm_shell"].input_artifact_hashes
    )
    assert str(by_tool["pt_shell"].metrics["script_path"]).endswith("-pt-timing.tcl")
    assert by_tool["pt_shell"].metrics["missing_synth_netlist"] == "true"
    assert any(
        path.endswith("-pt-timing.tcl") for path in by_tool["pt_shell"].input_artifact_hashes
    )
    assert "-o" in by_tool["vcs"].command
    assert by_tool["vcs"].output_artifact_hashes
    assert any(path.endswith("-vcs-sim.out") for path in by_tool["vcs"].output_artifact_hashes)
    assert by_tool["vcs-simv"].output_artifact_hashes
    assert by_tool["vcs"].contract_hash == verification.contract_hash
    assert by_tool["vcs-simv"].contract_hash == verification.contract_hash
    assert by_tool["vcs"].tool_config_hash == by_tool["vcs-simv"].tool_config_hash
    assert by_tool["vcs"].environment_fingerprint["tool_name"] == "vcs"
    assert by_tool["vcs"].environment_fingerprint["tool_available"] == "true"
    assert by_tool["vcs"].environment_fingerprint["tool_path_sha256"]
    assert "tool_path" not in by_tool["vcs"].environment_fingerprint
    assert len(calls) == 2


def test_commercial_tool_flow_skips_vcs_sim_when_compile_output_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: "/synopsys/bin/vcs" if tool == "vcs" else None,
    )
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, "ok", ""),
    )
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = CommercialToolAdapter(
        [spec for spec in commercial_tool_specs() if spec.tool_name == "vcs"]
    ).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="commercial", allow_skip_missing_tools=True),
    )

    by_tool = {item.tool_name: item for item in evidence}
    assert by_tool["vcs"].verdict == "pass"
    assert by_tool["vcs-simv"].gate_level == "sim_gold"
    assert by_tool["vcs-simv"].verdict == "skip"
    assert by_tool["vcs-simv"].status == "skipped"
    assert by_tool["vcs-simv"].failure_summary
    assert "compile output" in by_tool["vcs-simv"].failure_summary


def test_commercial_tool_flow_executes_dc_shell_when_target_library_is_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: "/synopsys/bin/dc_shell" if tool == "dc_shell" else None,
    )
    calls: list[list[str]] = []

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        check: bool,
        timeout: int,
    ) -> subprocess.CompletedProcess[str]:
        _ = (cwd, capture_output, text, check, timeout)
        calls.append(command)
        script = Path(command[command.index("-f") + 1])
        content = script.read_text(encoding="utf-8")
        assert "set target_library" in content
        assert "/pdk/slow.db" in content
        netlist_line = next(
            line for line in content.splitlines() if "write -format verilog" in line
        )
        netlist_path = netlist_line.split()[-1].strip("{}")
        Path(netlist_path).write_text("module synthesized; endmodule\n", encoding="utf-8")
        area_line = next(line for line in content.splitlines() if "report_area" in line)
        timing_line = next(line for line in content.splitlines() if "report_timing" in line)
        area_report_path = area_line.split()[-1].strip("{}")
        timing_report_path = timing_line.split()[-1].strip("{}")
        Path(area_report_path).write_text("Total cell area: 123.45\n", encoding="utf-8")
        Path(timing_report_path).write_text("slack (MET) 0.37\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "ok", "")

    monkeypatch.setattr("prism_rtl.eda.tool_runner.subprocess.run", fake_run)
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = CommercialToolAdapter(
        [spec for spec in commercial_tool_specs() if spec.tool_name == "dc_shell"]
    ).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(
            tool_flow="commercial",
            synthesis_target_library="/pdk/slow.db",
        ),
    )

    assert evidence[0].tool_name == "dc_shell"
    assert evidence[0].gate_level == "synth"
    assert evidence[0].verdict == "pass"
    assert evidence[0].status == "paper-claimable"
    assert any(path.endswith("-dc-synth.tcl") for path in evidence[0].input_artifact_hashes)
    assert any(path.endswith("-synth.v") for path in evidence[0].output_artifact_hashes)
    assert any(path.endswith("-dc-area.rpt") for path in evidence[0].output_artifact_hashes)
    assert any(path.endswith("-dc-timing.rpt") for path in evidence[0].output_artifact_hashes)
    assert str(evidence[0].metrics["synth_netlist_path"]).endswith("-synth.v")
    assert str(evidence[0].metrics["area_report_path"]).endswith("-dc-area.rpt")
    assert str(evidence[0].metrics["timing_report_path"]).endswith("-dc-timing.rpt")
    assert evidence[0].metrics["total_cell_area"] == 123.45
    assert evidence[0].metrics["worst_slack"] == 0.37
    assert evidence[0].metrics["timing_met"] == "true"
    assert calls == [evidence[0].command]


def test_commercial_tool_flow_executes_fm_and_pt_after_dc_synthesis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    available_tools = {"dc_shell", "fm_shell", "pt_shell"}
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: f"/synopsys/bin/{tool}" if tool in available_tools else None,
    )
    calls: list[list[str]] = []

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        check: bool,
        timeout: int,
    ) -> subprocess.CompletedProcess[str]:
        _ = (cwd, capture_output, text, check, timeout)
        calls.append(command)
        script = Path(command[command.index("-f") + 1])
        content = script.read_text(encoding="utf-8")
        if command[0] == "dc_shell":
            netlist_line = next(
                line for line in content.splitlines() if "write -format verilog" in line
            )
            netlist_path = netlist_line.split()[-1].strip("{}")
            Path(netlist_path).write_text("module synthesized; endmodule\n", encoding="utf-8")
            area_line = next(line for line in content.splitlines() if "report_area" in line)
            timing_line = next(line for line in content.splitlines() if "report_timing" in line)
            area_report_path = area_line.split()[-1].strip("{}")
            timing_report_path = timing_line.split()[-1].strip("{}")
            Path(area_report_path).write_text("Total cell area: 64.0\n", encoding="utf-8")
            Path(timing_report_path).write_text("slack (MET) 0.55\n", encoding="utf-8")
        elif command[0] == "fm_shell":
            assert "set reference_files" in content
            assert "set implementation_file" in content
            report_line = next(
                line for line in content.splitlines() if "report_verification" in line
            )
            report_path = report_line.split()[-1].strip("{}")
            Path(report_path).write_text("Verification SUCCEEDED\n", encoding="utf-8")
        elif command[0] == "pt_shell":
            assert "read_verilog" in content
            assert "set target_library" in content
            report_line = next(line for line in content.splitlines() if "report_timing" in line)
            report_path = report_line.split()[-1].strip("{}")
            Path(report_path).write_text(
                "data arrival time 1.0\nslack (MET) 0.12\n",
                encoding="utf-8",
            )
        return subprocess.CompletedProcess(command, 0, "ok", "")

    monkeypatch.setattr("prism_rtl.eda.tool_runner.subprocess.run", fake_run)
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = CommercialToolAdapter(
        [
            spec
            for spec in commercial_tool_specs()
            if spec.tool_name in {"dc_shell", "fm_shell", "pt_shell"}
        ]
    ).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(
            tool_flow="commercial",
            synthesis_target_library="/pdk/slow.db",
            synthesis_clock_period_ns=2.5,
        ),
    )

    by_tool = {item.tool_name: item for item in evidence}
    assert by_tool["dc_shell"].verdict == "pass"
    assert by_tool["dc_shell"].status == "paper-claimable"
    assert by_tool["fm_shell"].gate_level == "equiv"
    assert by_tool["fm_shell"].verdict == "pass"
    assert by_tool["fm_shell"].status == "paper-claimable"
    assert by_tool["pt_shell"].gate_level == "timing"
    assert by_tool["pt_shell"].verdict == "pass"
    assert by_tool["pt_shell"].status == "paper-claimable"
    assert str(by_tool["dc_shell"].metrics["synth_netlist_path"]).endswith("-synth.v")
    assert str(by_tool["dc_shell"].metrics["area_report_path"]).endswith("-dc-area.rpt")
    assert str(by_tool["dc_shell"].metrics["timing_report_path"]).endswith("-dc-timing.rpt")
    assert by_tool["dc_shell"].metrics["total_cell_area"] == 64.0
    assert by_tool["dc_shell"].metrics["worst_slack"] == 0.55
    assert by_tool["dc_shell"].metrics["timing_met"] == "true"
    assert by_tool["fm_shell"].metrics["equivalence_passed"] == "true"
    assert str(by_tool["pt_shell"].metrics["timing_report_path"]).endswith("-pt-timing.rpt")
    assert by_tool["pt_shell"].metrics["worst_slack"] == 0.12
    assert by_tool["pt_shell"].metrics["timing_met"] == "true"
    assert any(
        path.endswith("-fm-equivalence.tcl") for path in by_tool["fm_shell"].input_artifact_hashes
    )
    assert any(
        path.endswith("-fm-equivalence.rpt") for path in by_tool["fm_shell"].output_artifact_hashes
    )
    assert any(
        path.endswith("-pt-timing.tcl") for path in by_tool["pt_shell"].input_artifact_hashes
    )
    assert any(
        path.endswith("-pt-timing.rpt") for path in by_tool["pt_shell"].output_artifact_hashes
    )
    assert [call[0] for call in calls] == ["dc_shell", "fm_shell", "pt_shell"]


def test_commercial_tool_flow_fails_pt_when_report_has_negative_slack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: f"/synopsys/bin/{tool}" if tool == "pt_shell" else None,
    )

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        check: bool,
        timeout: int,
    ) -> subprocess.CompletedProcess[str]:
        _ = (cwd, capture_output, text, check, timeout)
        script = Path(command[command.index("-f") + 1])
        content = script.read_text(encoding="utf-8")
        report_line = next(line for line in content.splitlines() if "report_timing" in line)
        report_path = report_line.split()[-1].strip("{}")
        Path(report_path).write_text("slack (VIOLATED) -0.12\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "ok", "")

    monkeypatch.setattr("prism_rtl.eda.tool_runner.subprocess.run", fake_run)
    rtl, verification = _sample_rtl_and_verification(tmp_path)
    netlist_path = (
        Path(rtl.files[0].path).parent.parent / "tool_logs" / f"{rtl.candidate_id}-synth.v"
    )
    netlist_path.parent.mkdir(parents=True, exist_ok=True)
    netlist_path.write_text("module synthesized; endmodule\n", encoding="utf-8")

    evidence = CommercialToolAdapter(
        [spec for spec in commercial_tool_specs() if spec.tool_name == "pt_shell"]
    ).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(
            tool_flow="commercial",
            synthesis_target_library="/pdk/slow.db",
            synthesis_clock_period_ns=2.5,
        ),
    )

    assert evidence[0].tool_name == "pt_shell"
    assert evidence[0].return_code == 0
    assert evidence[0].verdict == "fail"
    assert evidence[0].status == "current"
    assert evidence[0].metrics["worst_slack"] == -0.12
    assert evidence[0].metrics["timing_met"] == "false"
    assert evidence[0].failure_summary
    assert "negative worst slack" in evidence[0].failure_summary


def test_commercial_tool_flow_fails_fm_when_report_says_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: f"/synopsys/bin/{tool}" if tool == "fm_shell" else None,
    )

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        check: bool,
        timeout: int,
    ) -> subprocess.CompletedProcess[str]:
        _ = (cwd, capture_output, text, check, timeout)
        script = Path(command[command.index("-f") + 1])
        content = script.read_text(encoding="utf-8")
        report_line = next(line for line in content.splitlines() if "report_verification" in line)
        report_path = report_line.split()[-1].strip("{}")
        Path(report_path).write_text("Verification FAILED\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "ok", "")

    monkeypatch.setattr("prism_rtl.eda.tool_runner.subprocess.run", fake_run)
    rtl, verification = _sample_rtl_and_verification(tmp_path)
    netlist_path = (
        Path(rtl.files[0].path).parent.parent / "tool_logs" / f"{rtl.candidate_id}-synth.v"
    )
    netlist_path.parent.mkdir(parents=True, exist_ok=True)
    netlist_path.write_text("module synthesized; endmodule\n", encoding="utf-8")

    evidence = CommercialToolAdapter(
        [spec for spec in commercial_tool_specs() if spec.tool_name == "fm_shell"]
    ).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="commercial"),
    )

    assert evidence[0].tool_name == "fm_shell"
    assert evidence[0].return_code == 0
    assert evidence[0].verdict == "fail"
    assert evidence[0].status == "current"
    assert evidence[0].metrics["equivalence_passed"] == "false"
    assert evidence[0].failure_summary
    assert "equivalence failed" in evidence[0].failure_summary


def test_open_tool_flow_executes_available_lint_compile_and_sim_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: f"/usr/bin/{tool}" if tool in {"verilator", "iverilog", "vvp"} else None,
    )
    calls: list[list[str]] = []

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        check: bool,
        timeout: int,
    ) -> subprocess.CompletedProcess[str]:
        _ = (cwd, capture_output, text, check, timeout)
        calls.append(command)
        if command[0] == "iverilog":
            Path(command[command.index("-o") + 1]).write_text("compiled", encoding="utf-8")
        if command[0] == "vvp":
            assert Path(command[1]).exists()
        return subprocess.CompletedProcess(command, 0, "ok", "")

    monkeypatch.setattr("prism_rtl.eda.tool_runner.subprocess.run", fake_run)
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = OpenSourceToolAdapter(
        [
            spec
            for spec in open_tool_specs()
            if spec.tool_name in {"verilator", "iverilog", "vvp", "yosys"}
        ]
    ).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="open"),
    )

    by_tool = {item.tool_name: item for item in evidence}
    assert by_tool["verilator"].verdict == "pass"
    assert by_tool["verilator"].status == "current"
    assert by_tool["iverilog"].verdict == "pass"
    assert by_tool["iverilog"].status == "current"
    assert any(
        path.endswith("-icarus-sim.out") for path in by_tool["iverilog"].output_artifact_hashes
    )
    assert by_tool["vvp"].gate_level == "sim_gold"
    assert by_tool["vvp"].verdict == "pass"
    assert by_tool["vvp"].status == "current"
    assert by_tool["yosys"].verdict == "skip"
    assert by_tool["yosys"].status == "skipped"
    assert by_tool["verilator"].output_artifact_hashes
    assert by_tool["iverilog"].output_artifact_hashes
    assert by_tool["vvp"].output_artifact_hashes
    assert "--lint-only" in by_tool["verilator"].command
    assert "-g2012" in by_tool["iverilog"].command
    assert len(calls) == 3


def test_open_tool_flow_skips_vvp_when_icarus_compile_output_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: "/usr/bin/vvp" if tool == "vvp" else None,
    )
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = OpenSourceToolAdapter(
        [spec for spec in open_tool_specs() if spec.tool_name == "vvp"]
    ).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="open", allow_skip_missing_tools=True),
    )

    assert evidence[0].tool_name == "vvp"
    assert evidence[0].gate_level == "sim_gold"
    assert evidence[0].verdict == "skip"
    assert evidence[0].status == "skipped"
    assert evidence[0].failure_summary
    assert "compile output" in evidence[0].failure_summary


def test_open_tool_flow_records_failed_external_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: "/usr/bin/verilator" if tool == "verilator" else None,
    )
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 1, "", "syntax error"),
    )
    rtl, verification = _sample_rtl_and_verification(tmp_path)
    Path(rtl.files[0].path).write_text("module broken(", encoding="utf-8")

    evidence = OpenSourceToolAdapter(
        [spec for spec in open_tool_specs() if spec.tool_name == "verilator"]
    ).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="open"),
    )

    assert evidence[0].tool_name == "verilator"
    assert evidence[0].verdict == "fail"
    assert evidence[0].status == "current"
    assert evidence[0].return_code != 0
    assert evidence[0].failure_summary


def test_open_tool_flow_skips_broken_tool_runtime_when_skips_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.shutil.which",
        lambda tool: "/usr/bin/verilator" if tool == "verilator" else None,
    )
    monkeypatch.setattr(
        "prism_rtl.eda.tool_runner.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 2, "", "Can't locate FindBin.pm in @INC"
        ),
    )
    rtl, verification = _sample_rtl_and_verification(tmp_path)

    evidence = OpenSourceToolAdapter(
        [spec for spec in open_tool_specs() if spec.tool_name == "verilator"]
    ).run(
        run_id="run",
        candidate_id="cand",
        rtl=rtl,
        verification=verification,
        config=RunConfig(tool_flow="open", allow_skip_missing_tools=True),
    )

    assert evidence[0].tool_name == "verilator"
    assert evidence[0].verdict == "skip"
    assert evidence[0].status == "skipped"
    assert evidence[0].return_code == 2
    assert evidence[0].failure_summary


def _sample_rtl_and_verification(tmp_path: Path) -> tuple[RTLArtifactIR, VerificationPlanIR]:
    task = load_task("examples/gcd/task.yaml")
    workspace = RunWorkspace.create(tmp_path, "run")
    analysis = DeterministicProgramAnalyzer().analyze(task)
    plan = DeterministicMicroarchitecturePlanner().plan(task, analysis)[0]
    rtl = DeterministicRTLGenerator().generate(task, plan, workspace)
    verification = DeterministicVerificationPlanner().plan(task, plan, rtl, workspace)
    return rtl, verification
