from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from prism_rtl.harness.task_loader import load_task
from prism_rtl.ir.task import ProgramTaskIR


@pytest.mark.parametrize(
    "task_path",
    [
        "examples/gcd/task.yaml",
        "examples/fir_16tap/task.yaml",
    ],
)
def test_example_test_vectors_match_reference_runner(task_path: str) -> None:
    task = load_task(task_path)

    for vector in task.hardware_contract.test_vectors:
        completed = subprocess.run(
            _reference_command(task, vector),
            cwd=Path(task.root),
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )

        assert completed.returncode == 0, completed.stderr
        assert int(completed.stdout.strip()) == int(vector["result"])


def _reference_command(task: ProgramTaskIR, vector: dict[str, object]) -> list[str]:
    payload = dict(vector)
    samples = payload.get("samples")
    if isinstance(samples, list):
        payload["samples"] = " ".join(str(sample) for sample in samples)
    command = shlex.split(task.reference.runner.format(**payload))
    if command and command[0] == "python":
        command[0] = sys.executable
    return command
