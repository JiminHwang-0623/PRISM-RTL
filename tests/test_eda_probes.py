from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from prism_rtl.eda.probes import (
    DC_PROBE_RTL,
    DC_PROBE_SCRIPT,
    FM_PROBE_SCRIPT,
    PT_PROBE_SCRIPT,
    VCS_PROBE_TESTBENCH,
    VCS_PROBE_TOP,
    EdaProbeResultIR,
    run_dc_minimal_probe,
    run_formality_minimal_probe,
    run_primetime_minimal_probe,
    run_vcs_minimal_probe,
)
from prism_rtl.ir.package import RunPackageManifestIR


def test_vcs_probe_dry_run_prepares_tmp_workspace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: None)

    result = run_vcs_minimal_probe(work_root=tmp_path, execute=False)

    work_dir = tmp_path / "vcs_minimal"
    assert result.status == "planned"
    assert result.execute is False
    assert result.available is False
    assert (work_dir / VCS_PROBE_TOP).exists()
    assert (work_dir / VCS_PROBE_TESTBENCH).exists()
    assert result.commands[0].command[0] == "vcs"
    assert len(result.input_artifact_hashes) == 2
    assert result.manifest_path == (work_dir / "probe_result.json").as_posix()
    assert (work_dir / "probe_result.json").exists()
    package = _load_probe_package(result)
    assert package.run_id == result.probe_id
    assert package.root == work_dir.as_posix()
    assert package.rtl_files == [VCS_PROBE_TESTBENCH, VCS_PROBE_TOP]
    assert package.script_files == []
    assert package.report_files == ["probe_result.json"]
    assert set(package.artifact_hashes) == {
        "probe_result.json",
        VCS_PROBE_TESTBENCH,
        VCS_PROBE_TOP,
    }


def test_vcs_probe_execute_captures_artifacts_without_exposing_tool_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: f"/eda/{tool}")

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        cwd_value = kwargs["cwd"]
        assert isinstance(cwd_value, Path)
        cwd = cwd_value
        if command[0] == "/eda/vcs":
            (cwd / "simv").write_text("fake executable\n", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "compile ok", "")
        return subprocess.CompletedProcess(command, 0, "TEST PASSED\n", "")

    monkeypatch.setattr("prism_rtl.eda.probes.subprocess.run", fake_run)

    result = run_vcs_minimal_probe(work_root=tmp_path, execute=True)

    assert result.status == "pass"
    assert result.available is True
    assert [command.command for command in result.commands] == [
        ["vcs", "-full64", "-sverilog", "-o", "simv", VCS_PROBE_TOP, VCS_PROBE_TESTBENCH],
        ["./simv"],
    ]
    assert result.parsed_reports[0].verdict == "pass"
    assert "TEST PASSED" in result.commands[1].stdout_excerpt
    assert "/eda/" not in result.model_dump_json()
    assert any(path.endswith("vcs_sim.stdout.log") for path in result.output_artifact_hashes)
    assert result.manifest_path is not None
    assert Path(result.manifest_path).exists()
    package = _load_probe_package(result)
    assert "vcs_sim.stdout.log" in package.report_files
    assert package.evidence_ids == [result.parsed_reports[0].report_id]


def test_vcs_probe_execute_skips_missing_tool(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: None)

    result = run_vcs_minimal_probe(work_root=tmp_path, execute=True)

    assert result.status == "skipped"
    assert result.available is False
    assert result.commands[0].ok is False
    assert result.notes == ["vcs executable was not found on PATH."]
    assert result.manifest_path is not None
    assert Path(result.manifest_path).exists()


def test_dc_probe_dry_run_prepares_script_without_executing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: None)

    result = run_dc_minimal_probe(work_root=tmp_path, execute=False)

    work_dir = tmp_path / "dc_minimal"
    assert result.status == "planned"
    assert result.execute is False
    assert result.available is False
    assert (work_dir / DC_PROBE_RTL).exists()
    assert (work_dir / DC_PROBE_SCRIPT).exists()
    assert result.commands[0].command == ["dc_shell", "-f", DC_PROBE_SCRIPT]
    assert len(result.input_artifact_hashes) == 2
    assert result.manifest_path == (work_dir / "probe_result.json").as_posix()
    assert (work_dir / "probe_result.json").exists()
    package = _load_probe_package(result)
    assert package.rtl_files == [DC_PROBE_RTL]
    assert package.script_files == [DC_PROBE_SCRIPT]
    assert package.report_files == ["probe_result.json"]


def test_dc_probe_execute_skips_when_synthesis_library_is_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: f"/eda/{tool}")

    result = run_dc_minimal_probe(work_root=tmp_path, execute=True)

    assert result.status == "skipped"
    assert result.available is True
    assert result.commands[0].ok is False
    assert "requires PRISM_SYNTH_TARGET_LIBRARY" in result.notes[0]
    assert "/eda/" not in result.model_dump_json()
    assert result.manifest_path is not None
    assert Path(result.manifest_path).exists()


def test_dc_probe_execute_captures_reports_without_exposing_tool_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: f"/eda/{tool}")

    def fake_run(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        cwd_value = kwargs["cwd"]
        assert isinstance(cwd_value, Path)
        (cwd_value / "dc_area.rpt").write_text("Total cell area: 12.5\n", encoding="utf-8")
        (cwd_value / "dc_timing.rpt").write_text("slack (MET) 0.20\n", encoding="utf-8")
        (cwd_value / "dc_probe_synth.v").write_text("module synth; endmodule\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "compile succeeded\n", "")

    monkeypatch.setattr("prism_rtl.eda.probes.subprocess.run", fake_run)

    result = run_dc_minimal_probe(
        work_root=tmp_path,
        execute=True,
        target_library="/pdk/slow.db",
        clock_period_ns=2.0,
    )

    assert result.status == "pass"
    assert result.available is True
    assert result.commands[0].command == ["dc_shell", "-f", DC_PROBE_SCRIPT]
    assert result.parsed_reports[0].verdict == "pass"
    assert any(report.metrics.get("total_cell_area") == 12.5 for report in result.parsed_reports)
    assert any(report.metrics.get("worst_slack") == 0.2 for report in result.parsed_reports)
    assert any(path.endswith("dc_probe_synth.v") for path in result.output_artifact_hashes)
    assert "/eda/" not in result.model_dump_json()
    assert "/pdk/slow.db" not in result.model_dump_json()
    assert result.manifest_path is not None
    assert Path(result.manifest_path).exists()
    package = _load_probe_package(result)
    assert "dc_area.rpt" in package.report_files
    assert "dc_timing.rpt" in package.report_files
    assert "dc_probe_synth.v" in package.rtl_files
    assert result.parsed_reports[0].report_id in package.evidence_ids


def test_formality_probe_dry_run_prepares_script(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: None)

    result = run_formality_minimal_probe(work_root=tmp_path, execute=False)

    work_dir = tmp_path / "formality_minimal"
    assert result.status == "planned"
    assert result.available is False
    assert (work_dir / FM_PROBE_SCRIPT).exists()
    assert result.commands[0].command == ["fm_shell", "-f", FM_PROBE_SCRIPT]
    assert result.manifest_path == (work_dir / "probe_result.json").as_posix()


def test_formality_probe_execute_skips_without_dc_netlist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: f"/eda/{tool}")

    result = run_formality_minimal_probe(work_root=tmp_path, execute=True)

    assert result.status == "skipped"
    assert result.available is True
    assert result.commands[0].ok is False
    assert "requires dc_minimal reference RTL" in result.notes[0]
    assert "/eda/" not in result.model_dump_json()


def test_formality_probe_execute_captures_equivalence_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: f"/eda/{tool}")
    dc_dir = tmp_path / "dc_minimal"
    dc_dir.mkdir()
    (dc_dir / DC_PROBE_RTL).write_text("module prism_dc_probe_top; endmodule\n", encoding="utf-8")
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
        (cwd_value / "fm_equivalence.rpt").write_text(
            "Verification SUCCEEDED\n",
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0, "Verification SUCCEEDED\n", "")

    monkeypatch.setattr("prism_rtl.eda.probes.subprocess.run", fake_run)

    result = run_formality_minimal_probe(work_root=tmp_path, execute=True)

    assert result.status == "pass"
    assert result.commands[0].command == ["fm_shell", "-f", FM_PROBE_SCRIPT]
    assert any(
        report.metrics.get("equivalence_passed") == "true" for report in result.parsed_reports
    )
    assert any(path.endswith("fm_equivalence.rpt") for path in result.output_artifact_hashes)
    assert "/eda/" not in result.model_dump_json()


def test_primetime_probe_dry_run_prepares_script(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: None)

    result = run_primetime_minimal_probe(work_root=tmp_path, execute=False)

    work_dir = tmp_path / "primetime_minimal"
    assert result.status == "planned"
    assert result.available is False
    assert (work_dir / PT_PROBE_SCRIPT).exists()
    assert result.commands[0].command == ["pt_shell", "-f", PT_PROBE_SCRIPT]
    assert result.manifest_path == (work_dir / "probe_result.json").as_posix()


def test_primetime_probe_execute_skips_without_target_library(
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

    result = run_primetime_minimal_probe(work_root=tmp_path, execute=True)

    assert result.status == "skipped"
    assert result.available is True
    assert "requires PRISM_SYNTH_TARGET_LIBRARY" in result.notes[0]
    assert "/eda/" not in result.model_dump_json()


def test_primetime_probe_execute_captures_timing_report_without_leaking_config(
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
        (cwd_value / "pt_timing.rpt").write_text("slack (MET) 0.15\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "timing ok for /pdk/slow.db\n", "")

    monkeypatch.setattr("prism_rtl.eda.probes.subprocess.run", fake_run)

    result = run_primetime_minimal_probe(
        work_root=tmp_path,
        execute=True,
        target_library="/pdk/slow.db",
        clock_period_ns=1.5,
    )

    assert result.status == "pass"
    assert result.commands[0].command == ["pt_shell", "-f", PT_PROBE_SCRIPT]
    assert any(report.metrics.get("worst_slack") == 0.15 for report in result.parsed_reports)
    assert any(path.endswith("pt_timing.rpt") for path in result.output_artifact_hashes)
    assert "/eda/" not in result.model_dump_json()
    assert "/pdk/slow.db" not in result.model_dump_json()
    package = _load_probe_package(result)
    assert package.script_files == [PT_PROBE_SCRIPT]
    assert "pt_timing.rpt" in package.report_files


def _load_probe_package(result: EdaProbeResultIR) -> RunPackageManifestIR:
    assert result.run_package_manifest_path is not None
    package_path = Path(result.run_package_manifest_path)
    assert package_path.exists()
    return RunPackageManifestIR.model_validate_json(package_path.read_text(encoding="utf-8"))
