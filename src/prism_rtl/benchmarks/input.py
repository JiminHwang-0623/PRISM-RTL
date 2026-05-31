from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.harness.task_loader import load_task
from prism_rtl.ir.base import PrismBaseModel, sha256_file, stable_json_hash
from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.stages import RunStage
from prism_rtl.ir.task import ProgramTaskIR

PreparedInputFileRole = Literal["task_manifest", "source", "reference", "data"]


class PreparedInputFileIR(PrismBaseModel):
    role: PreparedInputFileRole
    path: str
    sha256: str | None = None
    required: bool = True
    exists: bool = False


class PreparedProgramInputIR(PrismBaseModel):
    run_id: str
    case_id: str
    benchmark_suite: str | None = None
    external_case: str | None = None
    ready: bool
    task_path: str
    task_id: str | None = None
    language: str | None = None
    task_hash: str | None = None
    reference_runner: str | None = None
    hardware_top_module: str | None = None
    contract_hash: str | None = None
    artifact_path: str | None = None
    files: list[PreparedInputFileIR] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def source_hashes(self) -> dict[str, str]:
        return _hashes_for_role(self.files, "source")

    def data_hashes(self) -> dict[str, str]:
        return _hashes_for_role(self.files, "data")

    def runboard_input_hashes(self) -> dict[str, str]:
        hashes: dict[str, str] = {}
        if self.task_hash is not None:
            hashes[f"program_input:{self.case_id}:task"] = self.task_hash
        for file in self.files:
            if file.sha256 is None:
                continue
            hashes[f"program_input:{self.case_id}:{file.role}:{file.path}"] = file.sha256
        return hashes


def prepare_program_input(
    *,
    run_id: str,
    case_id: str,
    task_path: str | Path,
    benchmark_suite: str | None = None,
    external_case: str | None = None,
    data_root: str | Path | None = None,
    data_files: list[str] | None = None,
    required_source_files: list[str] | None = None,
    runboard: RunBoardIR | None = None,
) -> PreparedProgramInputIR:
    task_path_obj = Path(task_path)
    notes: list[str] = []
    files: list[PreparedInputFileIR] = []
    task: ProgramTaskIR | None = None
    task_hash: str | None = None
    contract_hash: str | None = None

    if not task_path_obj.exists():
        notes.append(f"PRISM task manifest is missing: {task_path_obj.as_posix()}")
        files.append(
            PreparedInputFileIR(
                role="task_manifest",
                path=task_path_obj.as_posix(),
                required=True,
                exists=False,
            )
        )
    else:
        files.append(_file_record("task_manifest", task_path_obj, task_path_obj.as_posix()))
        try:
            task = load_task(task_path_obj)
            task_hash = stable_json_hash(task.model_dump(mode="json"))
            contract_hash = stable_json_hash(task.hardware_contract.model_dump(mode="json"))
        except Exception as exc:
            notes.append(f"PRISM task manifest did not load: {type(exc).__name__}: {exc}")

    if task is not None:
        for source in task.sources:
            source_path = task.resolve(source)
            files.append(_file_record("source", source_path, source, required=True))
        reference_path = task.resolve(task.reference.path)
        files.append(
            _file_record(
                "reference",
                reference_path,
                task.reference.path,
                required=True,
            )
        )

    if data_files:
        root = Path(data_root) if data_root is not None else task_path_obj.parent
        for data_file in data_files:
            files.append(_file_record("data", root / data_file, data_file, required=True))

    required_source_set = set(required_source_files or [])
    missing_required = [
        file.path
        for file in files
        if file.required
        and not file.exists
        and (file.role != "source" or not required_source_set or file.path in required_source_set)
    ]
    if missing_required:
        notes.append(f"Missing required program input files: {missing_required}")

    ready = task is not None and not missing_required
    if ready:
        notes.append(f"Program input {case_id} is ready for PRISM.")

    result = PreparedProgramInputIR(
        run_id=run_id,
        case_id=case_id,
        benchmark_suite=benchmark_suite,
        external_case=external_case,
        ready=ready,
        task_path=task_path_obj.as_posix(),
        task_id=task.task_id if task is not None else None,
        language=task.language if task is not None else None,
        task_hash=task_hash,
        reference_runner=task.reference.runner if task is not None else None,
        hardware_top_module=task.hardware_contract.top_module if task is not None else None,
        contract_hash=contract_hash,
        files=files,
        notes=notes,
    )
    if runboard is not None:
        record_prepared_program_input(runboard, result)
    return result


def record_prepared_program_input(
    runboard: RunBoardIR,
    result: PreparedProgramInputIR,
) -> None:
    for key, value in result.runboard_input_hashes().items():
        runboard.record_input_hash(key, value)
    if result.ready:
        runboard.advance(
            RunStage.BENCHMARK_PREPARED,
            f"Prepared program input {result.case_id}",
        )
    else:
        runboard.record_note(
            f"Program input {result.case_id} is not ready",
            {"notes": result.notes},
        )


def _file_record(
    role: PreparedInputFileRole,
    path: Path,
    display_path: str,
    *,
    required: bool = True,
) -> PreparedInputFileIR:
    exists = path.exists() and path.is_file()
    return PreparedInputFileIR(
        role=role,
        path=display_path,
        sha256=sha256_file(path) if exists else None,
        required=required,
        exists=exists,
    )


def _hashes_for_role(
    files: list[PreparedInputFileIR],
    role: PreparedInputFileRole,
) -> dict[str, str]:
    return {file.path: file.sha256 for file in files if file.role == role and file.sha256}
