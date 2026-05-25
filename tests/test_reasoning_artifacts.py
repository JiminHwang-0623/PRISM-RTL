from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from prism_rtl.agents.microarchitecture_planner import DeterministicMicroarchitecturePlanner
from prism_rtl.agents.program_analyzer import DeterministicProgramAnalyzer
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.reasoning.templates import write_reasoning_artifacts


def test_reasoning_artifacts_execute_with_json_payloads(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")
    analysis = DeterministicProgramAnalyzer().analyze(task)
    plan = DeterministicMicroarchitecturePlanner().plan(task, analysis)[0]
    workspace = RunWorkspace.create(tmp_path, run_id="reasoning-test")

    artifacts = write_reasoning_artifacts(
        task=task,
        analysis=analysis,
        plan=plan,
        workspace=workspace,
    )

    executable_artifacts = [artifact for artifact in artifacts if artifact.executable_command]
    assert {Path(artifact.path).name for artifact in executable_artifacts} == {
        "banking_check.py",
        "dependence_check.py",
        "golden_vectors.py",
        "ppa_score.py",
        "schedule_sim.py",
    }

    for artifact in executable_artifacts:
        assert artifact.executable_command[0] == sys.executable
        completed = subprocess.run(
            artifact.executable_command,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert completed.returncode == 0, completed.stderr
        payload = json.loads(completed.stdout)
        assert payload["ok"] is True
