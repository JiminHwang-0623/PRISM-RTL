from __future__ import annotations

from prism_rtl.eda.parsers import (
    parse_dc_report,
    parse_formality_report,
    parse_primetime_report,
    parse_reports_for_trajectory,
    parse_vcs_report,
)
from prism_rtl.ir.eda import EdaTrajectoryIR, ShellCommandIR


def test_vcs_parser_classifies_pass_and_counts_messages() -> None:
    report = parse_vcs_report(
        "\n".join(
            [
                "Warning-[TFIPC] port width mismatch",
                "Simulation complete",
                "TEST PASSED",
            ]
        ),
        source_label="sim.log",
    )

    assert report.tool_family == "vcs"
    assert report.report_kind == "simulation_log"
    assert report.verdict == "pass"
    assert report.metrics["warning_count"] == 1
    assert report.metrics["pass_marker_count"] == 1
    assert report.content_hash
    assert report.messages[0].code == "TFIPC"


def test_vcs_parser_routes_compile_errors_to_failure() -> None:
    report = parse_vcs_report(
        "Error-[SE] syntax error near always_ff\n",
        source_label="vcs.log",
        report_kind="compile_log",
    )

    assert report.verdict == "fail"
    assert report.metrics["error_count"] == 1
    assert report.failure_hint == "error: syntax error near always_ff"


def test_design_compiler_parser_extracts_area_and_timing() -> None:
    report = parse_dc_report(
        "\n".join(
            [
                "compile succeeded",
                "Total cell area: 64.00",
                "Combinational area: 44.50",
                "slack (MET) 0.55",
            ]
        ),
        source_label="dc.rpt",
    )

    assert report.verdict == "pass"
    assert report.metrics["total_cell_area"] == 64.0
    assert report.metrics["combinational_area"] == 44.5
    assert report.metrics["worst_slack"] == 0.55
    assert report.metrics["timing_met"] == "true"


def test_formality_parser_extracts_equivalence_failure() -> None:
    report = parse_formality_report(
        "Verification FAILED\n3 failing points\n",
        source_label="fm.rpt",
    )

    assert report.verdict == "fail"
    assert report.metrics["equivalence_passed"] == "false"
    assert report.metrics["failing_points"] == 3
    assert report.failure_hint == "Formality report indicates equivalence failed."


def test_primetime_parser_extracts_negative_slack_failure() -> None:
    report = parse_primetime_report(
        "Startpoint: a\nEndpoint: b\nslack (VIOLATED) -0.12\n",
        source_label="pt.rpt",
    )

    assert report.verdict == "fail"
    assert report.metrics["worst_slack"] == -0.12
    assert report.metrics["timing_met"] == "false"
    assert report.metrics["violated_path_count"] == 1
    assert report.failure_hint == "PrimeTime timing report shows negative worst slack: -0.12."


def test_parsed_reports_update_trajectory_without_storing_raw_text() -> None:
    trajectory = EdaTrajectoryIR(
        trajectory_id="eda-pt",
        run_id="run-pt",
        tool_family="primetime",
        shell_command=ShellCommandIR(
            command_id="tool-pt",
            command=["pt_shell", "-f", "timing.tcl"],
            cwd="/tmp/prism",
            timeout_seconds=60,
            return_code=0,
        ),
        verdict="pass",
    )

    updated, reports = parse_reports_for_trajectory(
        trajectory,
        {"reports/pt.rpt": "slack (VIOLATED) -0.03\n"},
    )

    assert updated.verdict == "fail"
    assert updated.failure_hint == "PrimeTime timing report shows negative worst slack: -0.03."
    assert updated.parsed_report_ids == [reports[0].report_id]
    assert updated.metrics["worst_slack"] == -0.03
    assert reports[0].content_hash
    assert "VIOLATED" not in reports[0].model_dump_json()
