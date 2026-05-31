from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from prism_rtl.eda.evidence_bridge import (
    evidence_bundle_from_probe_result,
    evidence_bundle_from_trajectory,
    evidence_from_trajectory,
)
from prism_rtl.eda.parsers import parse_reports_for_trajectory, parse_vcs_report
from prism_rtl.eda.probes import (
    load_probe_result,
    run_primetime_minimal_probe,
)
from prism_rtl.ir.eda import EdaTrajectoryIR, ShellCommandIR
from prism_rtl.ir.runboard import RunBoardIR


def test_failing_parsed_report_becomes_runboard_evidence_and_failure() -> None:
    trajectory = EdaTrajectoryIR(
        trajectory_id="eda-pt",
        run_id="run-pt",
        tool_family="primetime",
        shell_command=ShellCommandIR(
            command_id="tool-pt",
            command=["pt_shell", "-f", "timing.tcl"],
            cwd="/tmp/prism-rtl",
            timeout_seconds=120,
            return_code=0,
        ),
        input_artifacts=["rtl/top.sv"],
        output_artifacts=["reports/pt.rpt"],
        verdict="pass",
    )
    trajectory, reports = parse_reports_for_trajectory(
        trajectory,
        {"reports/pt.rpt": "Startpoint: a\nEndpoint: b\nslack (VIOLATED) -0.08\n"},
    )
    runboard = RunBoardIR(run_id="run-pt")

    bundle = evidence_bundle_from_trajectory(
        trajectory,
        candidate_id="cand-pt",
        tool_flow="commercial",
        parsed_reports=reports,
        artifact_hashes={
            "rtl/top.sv": "hash-rtl",
            "reports/pt.rpt": "hash-pt-report",
        },
        contract_hash="contract",
        tool_config_hash="tool-config",
        environment_fingerprint={"tool_flow": "commercial", "tool_name": "pt_shell"},
        runboard=runboard,
    )

    evidence = bundle.evidence
    assert evidence.tool_name == "pt_shell"
    assert evidence.gate_level == "timing"
    assert evidence.verdict == "fail"
    assert evidence.status == "current"
    assert evidence.input_artifact_hashes == {"rtl/top.sv": "hash-rtl"}
    assert evidence.output_artifact_hashes == {"reports/pt.rpt": "hash-pt-report"}
    assert evidence.metrics["worst_slack"] == -0.08
    assert evidence.metrics["parsed_report_count"] == 1
    assert evidence.failure_summary == "PrimeTime timing report shows negative worst slack: -0.08."

    assert len(bundle.failures) == 1
    assert bundle.failures[0].blamed_stage == "microarchitecture_plan"
    assert runboard.evidence == [evidence]
    assert runboard.evidence_ids == [evidence.log_digest]
    assert runboard.failure_ids == [bundle.failures[0].failure_id]
    assert [event.event_type for event in runboard.events] == [
        "evidence_registered",
        "failure_registered",
    ]


def test_passing_fake_vcs_report_creates_fake_only_sim_evidence() -> None:
    trajectory = EdaTrajectoryIR(
        trajectory_id="eda-vcs",
        run_id="run-vcs",
        tool_family="vcs",
        shell_command=ShellCommandIR(
            command_id="tool-vcs",
            command=["vcs", "-full64", "top_tb.sv"],
            cwd="/tmp/prism-rtl",
            timeout_seconds=60,
            return_code=0,
        ),
        verdict="pass",
    )
    report = parse_vcs_report("TEST PASSED\n", source_label="sim.log")

    evidence = evidence_from_trajectory(
        trajectory,
        candidate_id="cand-vcs",
        tool_flow="fake",
        parsed_reports=[report],
    )

    assert evidence.tool_name == "vcs"
    assert evidence.gate_level == "sim_gold"
    assert evidence.verdict == "pass"
    assert evidence.status == "fake-only"
    assert evidence.failure_summary is None
    assert evidence.log_digest


def test_memory_compiler_report_creates_synthesis_level_evidence() -> None:
    trajectory = EdaTrajectoryIR(
        trajectory_id="eda-memory",
        run_id="run-memory",
        tool_family="memory_compiler",
        shell_command=ShellCommandIR(
            command_id="tool-memory",
            command=["memory_compiler", "-macro", "SRAM_1024x32"],
            cwd="/tmp/prism-rtl",
            timeout_seconds=60,
            return_code=0,
        ),
        output_artifacts=["macros/SRAM_1024x32.lib", "reports/sram.rpt"],
        verdict="unknown",
    )
    trajectory, reports = parse_reports_for_trajectory(
        trajectory,
        {
            "reports/sram.rpt": (
                "Macro name: SRAM_1024x32\nDepth: 1024\nWidth: 32\n"
                "Generation completed successfully\n"
            )
        },
    )

    evidence = evidence_from_trajectory(
        trajectory,
        candidate_id="cand-memory",
        tool_flow="commercial",
        parsed_reports=reports,
        artifact_hashes={
            "macros/SRAM_1024x32.lib": "hash-lib",
            "reports/sram.rpt": "hash-report",
        },
    )

    assert evidence.tool_name == "memory_compiler"
    assert evidence.gate_level == "synth"
    assert evidence.verdict == "pass"
    assert evidence.metrics["capacity_bits"] == 32768
    assert evidence.output_artifact_hashes == {
        "macros/SRAM_1024x32.lib": "hash-lib",
        "reports/sram.rpt": "hash-report",
    }


def test_unknown_trajectory_verdict_is_preserved_for_agent_triage() -> None:
    trajectory = EdaTrajectoryIR(
        trajectory_id="eda-unknown",
        run_id="run-unknown",
        tool_family="unknown",
        shell_command=ShellCommandIR(
            command_id="tool-custom",
            command=["custom-eda"],
            cwd="/tmp/prism-rtl",
            timeout_seconds=30,
        ),
        verdict="unknown",
    )

    evidence = evidence_from_trajectory(
        trajectory,
        candidate_id="cand-unknown",
        tool_flow="commercial",
    )

    assert evidence.verdict == "unknown"
    assert evidence.status == "current"
    assert evidence.gate_level == "parse"


def test_probe_manifest_can_be_promoted_to_runboard_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: f"/eda/{tool}")
    dc_dir = tmp_path / "dc_minimal"
    dc_dir.mkdir()
    (dc_dir / "dc_probe_synth.v").write_text(
        "module prism_dc_probe_top; endmodule\n",
        encoding="utf-8",
    )

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        cwd_value = kwargs["cwd"]
        assert isinstance(cwd_value, Path)
        (cwd_value / "pt_timing.rpt").write_text("slack (VIOLATED) -0.11\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "timing checked\n", "")

    monkeypatch.setattr("prism_rtl.eda.probes.subprocess.run", fake_run)
    probe = run_primetime_minimal_probe(
        work_root=tmp_path,
        execute=True,
        target_library="/pdk/slow.db",
    )
    assert probe.manifest_path is not None
    loaded_probe = load_probe_result(probe.manifest_path)
    runboard = RunBoardIR(run_id="run-probe")

    bundle = evidence_bundle_from_probe_result(
        loaded_probe,
        run_id="run-probe",
        candidate_id="cand-probe",
        tool_flow="commercial",
        runboard=runboard,
    )

    assert bundle.evidence.tool_name == "pt_shell"
    assert bundle.evidence.gate_level == "timing"
    assert bundle.evidence.verdict == "fail"
    assert bundle.evidence.metrics["probe_status"] == "fail"
    assert bundle.evidence.metrics["worst_slack"] == -0.11
    assert len(bundle.failures) == 1
    assert bundle.failures[0].blamed_stage == "microarchitecture_plan"
    assert runboard.evidence_ids == [bundle.evidence.log_digest]
    assert runboard.failure_ids == [bundle.failures[0].failure_id]
