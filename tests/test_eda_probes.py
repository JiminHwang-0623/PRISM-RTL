from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from prism_rtl.eda.probes import VCS_PROBE_TESTBENCH, VCS_PROBE_TOP, run_vcs_minimal_probe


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
