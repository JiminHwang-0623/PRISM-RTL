from __future__ import annotations

from pathlib import Path

from prism_rtl.eda.fake_backend import FakeEdaBackend


def test_fake_eda_backend_generates_license_free_trajectories(tmp_path: Path) -> None:
    trajectories = FakeEdaBackend(tmp_path).run(
        run_id="run-fake-eda",
        input_artifacts=["rtl/top.sv", "tb/top_tb.sv"],
    )

    assert [trajectory.tool_family for trajectory in trajectories] == [
        "vcs",
        "design_compiler",
        "formality",
        "primetime",
    ]
    assert {trajectory.verdict for trajectory in trajectories} == {"pass"}
    assert {tuple(trajectory.input_artifacts) for trajectory in trajectories} == {
        ("rtl/top.sv", "tb/top_tb.sv")
    }
    assert all(trajectory.replayable for trajectory in trajectories)


def test_fake_eda_backend_can_emit_failure_trajectory(tmp_path: Path) -> None:
    trajectories = FakeEdaBackend(tmp_path).run(
        run_id="run-fake-eda",
        input_artifacts=["rtl/top.sv"],
        fail_at="pt_shell",
    )

    by_family = {trajectory.tool_family: trajectory for trajectory in trajectories}

    assert by_family["primetime"].verdict == "fail"
    assert by_family["primetime"].failure_hint == "Command exited 1: pt_shell"
    assert by_family["primetime"].shell_command.return_code == 1
    assert by_family["vcs"].verdict == "pass"
