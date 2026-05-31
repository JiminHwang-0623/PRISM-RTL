from __future__ import annotations

import json
import sys
from pathlib import Path

from prism_rtl.config import RunConfig
from prism_rtl.experiments.generic_agents import run_generic_agent_baseline
from prism_rtl.harness.task_loader import load_task


def test_generic_agent_baseline_records_not_attempted_artifact_when_command_missing(
    tmp_path: Path,
) -> None:
    task = load_task("examples/gcd/task.yaml")

    result = run_generic_agent_baseline(
        "codex",
        task,
        RunConfig(run_root=str(tmp_path), generic_agent_baselines=["codex"]),
        task_path="examples/gcd/task.yaml",
    )

    assert result.status == "not_attempted"
    assert result.command_configured is False
    assert result.run_id is not None
    assert result.report_path is not None
    run_dir = Path(result.report_path).parent
    payload = json.loads((run_dir / "generic_agent_baseline_result.json").read_text())
    telemetry = [
        json.loads(line) for line in (run_dir / "telemetry.jsonl").read_text().splitlines()
    ]

    assert payload["baseline"] == "codex"
    assert payload["status"] == "not_attempted"
    assert (run_dir / "prompt.md").exists()
    assert (run_dir / "outputs").is_dir()
    assert "PRISM-RTL Generic Agent Baseline Report" in Path(result.report_path).read_text()
    assert telemetry[0]["event"] == "generic_agent_baseline"
    assert telemetry[0]["payload"]["command_configured"] is False


def test_generic_agent_baseline_executes_configured_command_and_hashes_transcript(
    tmp_path: Path,
) -> None:
    task = load_task("examples/gcd/task.yaml")
    command = (
        f"{sys.executable} -c "
        '"from pathlib import Path; '
        "Path('{output_dir}/baseline_notes.md').write_text('done', encoding='utf-8'); "
        "print('generic baseline complete')\""
    )

    result = run_generic_agent_baseline(
        "claude-code",
        task,
        RunConfig(
            run_root=str(tmp_path),
            claude_code_baseline_command=command,
            generic_agent_baselines=["claude-code"],
        ),
        task_path="examples/gcd/task.yaml",
    )

    assert result.status == "weak_success"
    assert result.command_configured is True
    assert result.exit_code == 0
    assert result.command_hash is not None
    assert result.runtime_seconds >= 0
    assert result.stdout_path is not None
    run_dir = Path(result.report_path or "")
    run_dir = run_dir.parent
    command_payload = json.loads((run_dir / "command.json").read_text())

    assert command_payload["command_hash"] == result.command_hash
    assert "generic baseline complete" in Path(result.stdout_path).read_text()
    assert (Path(result.output_dir or "") / "baseline_notes.md").read_text() == "done"
    assert "Command hash" in (run_dir / "report.md").read_text()


def test_generic_agent_baseline_dry_run_does_not_execute_configured_command(
    tmp_path: Path,
) -> None:
    task = load_task("examples/gcd/task.yaml")
    marker = tmp_path / "should-not-exist.txt"
    command = (
        f"{sys.executable} -c "
        f"\"from pathlib import Path; Path('{marker.as_posix()}').write_text('bad')\""
    )

    result = run_generic_agent_baseline(
        "codex",
        task,
        RunConfig(
            run_root=str(tmp_path),
            dry_run=True,
            codex_baseline_command=command,
            generic_agent_baselines=["codex"],
        ),
        task_path="examples/gcd/task.yaml",
    )

    assert result.status == "not_attempted"
    assert result.command_configured is True
    assert not marker.exists()
    assert "Dry-run mode" in result.notes
