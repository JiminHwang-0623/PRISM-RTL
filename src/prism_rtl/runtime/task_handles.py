from __future__ import annotations

import os
import signal
import subprocess
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel, sha256_text, utc_now

TaskStatus = Literal["running", "completed", "failed", "cancelled"]


class TaskHandleIR(PrismBaseModel):
    task_id: str
    run_id: str
    command: list[str] = Field(min_length=1)
    cwd: str
    pid: int
    status: TaskStatus
    stdout_path: str
    stderr_path: str
    return_code: int | None = None
    started_at: str
    completed_at: str | None = None


@dataclass
class _TaskProcess:
    handle: TaskHandleIR
    process: subprocess.Popen[str]


class TaskHandleRegistry:
    def __init__(self) -> None:
        self._tasks: dict[str, _TaskProcess] = {}

    def start(
        self,
        *,
        run_id: str,
        command: list[str],
        cwd: Path,
        artifact_dir: Path,
        env: dict[str, str] | None = None,
    ) -> TaskHandleIR:
        task_id = _task_id(run_id, command, cwd, len(self._tasks) + 1)
        task_dir = artifact_dir / "tasks" / task_id
        task_dir.mkdir(parents=True, exist_ok=True)
        stdout_path = task_dir / "stdout.log"
        stderr_path = task_dir / "stderr.log"
        with (
            stdout_path.open("w", encoding="utf-8") as stdout_file,
            stderr_path.open("w", encoding="utf-8") as stderr_file,
        ):
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env={**os.environ, **(env or {})},
                stdout=stdout_file,
                stderr=stderr_file,
                text=True,
                start_new_session=True,
            )
        handle = TaskHandleIR(
            task_id=task_id,
            run_id=run_id,
            command=command,
            cwd=cwd.as_posix(),
            pid=process.pid,
            status="running",
            stdout_path=stdout_path.as_posix(),
            stderr_path=stderr_path.as_posix(),
            started_at=utc_now().isoformat(),
        )
        self._tasks[task_id] = _TaskProcess(handle=handle, process=process)
        return handle

    def poll(self, task_id: str) -> TaskHandleIR:
        task = self._require_task(task_id)
        if task.handle.status in {"cancelled", "completed", "failed"}:
            return task.handle
        return_code = task.process.poll()
        if return_code is None:
            return task.handle
        status: TaskStatus = "completed" if return_code == 0 else "failed"
        task.handle = task.handle.model_copy(
            update={
                "status": status,
                "return_code": return_code,
                "completed_at": task.handle.completed_at or utc_now().isoformat(),
            }
        )
        self._tasks[task_id] = task
        return task.handle

    def cancel(self, task_id: str) -> TaskHandleIR:
        task = self._require_task(task_id)
        if task.process.poll() is None:
            with suppress(ProcessLookupError):
                os.killpg(task.process.pid, signal.SIGTERM)
            try:
                task.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(task.process.pid, signal.SIGKILL)
                task.process.wait(timeout=2)
        task.handle = task.handle.model_copy(
            update={
                "status": "cancelled",
                "return_code": task.process.returncode,
                "completed_at": utc_now().isoformat(),
            }
        )
        self._tasks[task_id] = task
        return task.handle

    def output(self, task_id: str, *, max_chars: int = 20_000) -> tuple[TaskHandleIR, str]:
        handle = self.poll(task_id)
        stdout = Path(handle.stdout_path).read_text(encoding="utf-8", errors="replace")
        stderr = Path(handle.stderr_path).read_text(encoding="utf-8", errors="replace")
        content = stdout if not stderr else f"{stdout}\n[stderr]\n{stderr}"
        return handle, content[:max_chars]

    def _require_task(self, task_id: str) -> _TaskProcess:
        try:
            return self._tasks[task_id]
        except KeyError as exc:
            raise KeyError(f"unknown task_id: {task_id}") from exc


def _task_id(run_id: str, command: list[str], cwd: Path, index: int) -> str:
    digest = sha256_text(f"{run_id}:{cwd.as_posix()}:{index}:{command}")
    return f"task-{digest[:12]}"
