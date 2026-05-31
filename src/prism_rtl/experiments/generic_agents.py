from __future__ import annotations

import shlex
import subprocess
import time
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.config import GenericAgentBaselineName, RunConfig
from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.base import PrismBaseModel, sha256_file, sha256_text
from prism_rtl.ir.task import ProgramTaskIR


class GenericAgentBaselineResultIR(PrismBaseModel):
    case_id: str
    baseline: GenericAgentBaselineName
    status: Literal["success", "failure", "weak_success", "not_attempted"]
    run_id: str | None = None
    report_path: str | None = None
    command_configured: bool = False
    command_executable: str | None = None
    command_hash: str | None = None
    prompt_path: str | None = None
    stdout_path: str | None = None
    stderr_path: str | None = None
    output_dir: str | None = None
    runtime_seconds: float = Field(default=0.0, ge=0)
    exit_code: int | None = None
    timed_out: bool = False
    notes: str = ""


def run_generic_agent_baselines(
    task: ProgramTaskIR,
    config: RunConfig,
    *,
    task_path: str | None = None,
) -> list[GenericAgentBaselineResultIR]:
    return [
        run_generic_agent_baseline(baseline, task, config, task_path=task_path)
        for baseline in config.generic_agent_baselines
    ]


def run_generic_agent_baseline(
    baseline: GenericAgentBaselineName,
    task: ProgramTaskIR,
    config: RunConfig,
    *,
    task_path: str | None = None,
) -> GenericAgentBaselineResultIR:
    workspace = RunWorkspace.create(config.run_root_path / "agent_baselines" / baseline)
    prompt_path = workspace.path / "prompt.md"
    output_dir = workspace.path / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    prompt_path.write_text(
        _render_generic_agent_prompt(task=task, baseline=baseline, output_dir=output_dir),
        encoding="utf-8",
    )

    command_template = config.command_for_generic_agent_baseline(baseline)
    if config.dry_run:
        result = GenericAgentBaselineResultIR(
            case_id=task.task_id,
            baseline=baseline,
            status="not_attempted",
            run_id=workspace.run_id,
            report_path=(workspace.path / "report.md").as_posix(),
            command_configured=command_template is not None,
            prompt_path=prompt_path.as_posix(),
            output_dir=output_dir.as_posix(),
            notes=(
                "Dry-run mode records the generic coding-agent baseline slot but "
                "does not invoke an external agent command."
            ),
        )
        _write_result_artifacts(workspace, result)
        return result
    if command_template is None:
        result = GenericAgentBaselineResultIR(
            case_id=task.task_id,
            baseline=baseline,
            status="not_attempted",
            run_id=workspace.run_id,
            report_path=(workspace.path / "report.md").as_posix(),
            prompt_path=prompt_path.as_posix(),
            output_dir=output_dir.as_posix(),
            notes=(
                f"{baseline} baseline command was not configured. Set "
                f"{_command_env_name(baseline)} or the matching CLI option before "
                "the real comparison run."
            ),
        )
        _write_result_artifacts(workspace, result)
        return result

    try:
        argv = _render_command_args(
            command_template,
            task=task,
            task_path=task_path,
            workspace=workspace,
            prompt_path=prompt_path,
            output_dir=output_dir,
        )
    except ValueError as exc:
        result = GenericAgentBaselineResultIR(
            case_id=task.task_id,
            baseline=baseline,
            status="failure",
            run_id=workspace.run_id,
            report_path=(workspace.path / "report.md").as_posix(),
            command_configured=True,
            prompt_path=prompt_path.as_posix(),
            output_dir=output_dir.as_posix(),
            notes=f"Failed to parse configured baseline command: {exc}",
        )
        _write_result_artifacts(workspace, result)
        return result

    stdout_path = workspace.path / "stdout.txt"
    stderr_path = workspace.path / "stderr.txt"
    command_hash = sha256_text("\0".join(argv))
    command_payload = {
        "baseline": baseline,
        "command_executable": argv[0] if argv else None,
        "argv": [_redact_arg(arg) for arg in argv],
        "command_hash": command_hash,
        "prompt_sha256": sha256_file(prompt_path),
        "timeout_seconds": config.timeout_seconds,
    }
    workspace.write_json("command.json", command_payload)

    started = time.perf_counter()
    exit_code: int | None = None
    timed_out = False
    notes: str
    try:
        completed = subprocess.run(
            argv,
            cwd=workspace.path,
            capture_output=True,
            text=True,
            timeout=config.timeout_seconds,
            check=False,
        )
        exit_code = completed.returncode
        stdout_path.write_text(completed.stdout, encoding="utf-8")
        stderr_path.write_text(completed.stderr, encoding="utf-8")
        notes = (
            "Generic coding-agent baseline command completed. PRISM captured the "
            "external harness transcript and output directory without applying "
            "stage-aware PRISM repair."
        )
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout_path.write_text(_decoded_timeout_output(exc.stdout), encoding="utf-8")
        stderr_path.write_text(_decoded_timeout_output(exc.stderr), encoding="utf-8")
        notes = f"Generic coding-agent baseline timed out after {config.timeout_seconds}s."
    except OSError as exc:
        stdout_path.write_text("", encoding="utf-8")
        stderr_path.write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
        notes = f"Generic coding-agent baseline command failed to start: {type(exc).__name__}."

    runtime_seconds = round(time.perf_counter() - started, 3)
    status: Literal["failure", "weak_success"]
    if timed_out:
        status = "failure"
    elif exit_code == 0:
        status = "weak_success"
    else:
        status = "failure"
    result = GenericAgentBaselineResultIR(
        case_id=task.task_id,
        baseline=baseline,
        status=status,
        run_id=workspace.run_id,
        report_path=(workspace.path / "report.md").as_posix(),
        command_configured=True,
        command_executable=argv[0] if argv else None,
        command_hash=command_hash,
        prompt_path=prompt_path.as_posix(),
        stdout_path=stdout_path.as_posix(),
        stderr_path=stderr_path.as_posix(),
        output_dir=output_dir.as_posix(),
        runtime_seconds=runtime_seconds,
        exit_code=exit_code,
        timed_out=timed_out,
        notes=notes,
    )
    _write_result_artifacts(workspace, result)
    return result


def _render_command_args(
    command_template: str,
    *,
    task: ProgramTaskIR,
    task_path: str | None,
    workspace: RunWorkspace,
    prompt_path: Path,
    output_dir: Path,
) -> list[str]:
    try:
        parts = shlex.split(command_template)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    if not parts:
        raise ValueError("command is empty")
    values = {
        "task_id": task.task_id,
        "task_path": task_path or "",
        "run_dir": workspace.path.as_posix(),
        "prompt_path": prompt_path.as_posix(),
        "output_dir": output_dir.as_posix(),
        "top_module": task.hardware_contract.top_module,
    }
    try:
        return [part.format(**values) for part in parts]
    except KeyError as exc:
        raise ValueError(f"unknown command placeholder {exc.args[0]!r}") from exc


def _render_generic_agent_prompt(
    *,
    task: ProgramTaskIR,
    baseline: GenericAgentBaselineName,
    output_dir: Path,
) -> str:
    sources = "\n".join(f"- {source}" for source in task.sources) or "- none"
    return "\n".join(
        [
            f"# PRISM-RTL Generic Agent Baseline: {baseline}",
            "",
            "You are running as a generic coding-agent baseline for PRISM-RTL evaluation.",
            "Do not use PRISM intermediate IR, RunBoard state, stage-aware planning output,",
            "or PRISM repair context. Use only the task manifest, source program, compact",
            "hardware contract, your own coding-agent tools, and any EDA tools available in",
            "your environment.",
            "",
            f"- Task ID: `{task.task_id}`",
            f"- Top module: `{task.hardware_contract.top_module}`",
            f"- Interface protocol: `{task.hardware_contract.interface_protocol}`",
            f"- Output directory: `{output_dir.as_posix()}`",
            "",
            "## Sources",
            "",
            sources,
            "",
            "## Required Output",
            "",
            "- Write generated RTL, testbench, scripts, and notes under the output directory.",
            "- Leave a concise `baseline_notes.md` in the output directory.",
            (
                "- If you run simulators or synthesis tools, keep logs and reports in "
                "the output directory."
            ),
            "- Do not modify PRISM source files or benchmark manifests.",
            "",
        ]
    )


def _write_result_artifacts(
    workspace: RunWorkspace,
    result: GenericAgentBaselineResultIR,
) -> None:
    workspace.write_json("generic_agent_baseline_result.json", result)
    workspace.append_jsonl(
        "telemetry.jsonl",
        {
            "event": "generic_agent_baseline",
            "payload": {
                "baseline": result.baseline,
                "status": result.status,
                "command_configured": result.command_configured,
                "command_executable": result.command_executable,
                "command_hash": result.command_hash,
                "runtime_seconds": result.runtime_seconds,
                "exit_code": result.exit_code,
                "timed_out": result.timed_out,
            },
        },
    )
    workspace.write_text("report.md", _render_report(result))


def _render_report(result: GenericAgentBaselineResultIR) -> str:
    return "\n".join(
        [
            f"# PRISM-RTL Generic Agent Baseline Report: {result.case_id}",
            "",
            f"- Baseline: `{result.baseline}`",
            f"- Run ID: `{result.run_id or 'n/a'}`",
            f"- Status: `{result.status}`",
            f"- Command configured: `{'yes' if result.command_configured else 'no'}`",
            f"- Command executable: `{result.command_executable or 'n/a'}`",
            f"- Command hash: `{result.command_hash or 'n/a'}`",
            f"- Runtime seconds: `{result.runtime_seconds}`",
            f"- Exit code: `{result.exit_code if result.exit_code is not None else 'n/a'}`",
            f"- Timed out: `{'yes' if result.timed_out else 'no'}`",
            f"- Output directory: `{result.output_dir or 'n/a'}`",
            f"- Notes: {result.notes}",
            "",
            "This report captures an external generic coding-agent baseline. It is a",
            "comparison artifact, not PRISM stage-aware evidence.",
            "",
        ]
    )


def _command_env_name(baseline: GenericAgentBaselineName) -> str:
    if baseline == "codex":
        return "PRISM_CODEX_BASELINE_COMMAND"
    return "PRISM_CLAUDE_CODE_BASELINE_COMMAND"


def _redact_arg(value: str) -> str:
    lowered = value.lower()
    if any(secret_word in lowered for secret_word in ("api_key", "apikey", "token", "secret")):
        return "<redacted>"
    return value


def _decoded_timeout_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value
