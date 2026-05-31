from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import Field

from prism_rtl.benchmarks.input import PreparedProgramInputIR, prepare_program_input
from prism_rtl.datasets.manifest import BenchmarkSourcesIR
from prism_rtl.harness.task_loader import load_task
from prism_rtl.ir.base import PrismBaseModel, sha256_file, stable_json_hash
from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.stages import RunStage
from prism_rtl.ir.task import ProgramTaskIR

MACHSUITE_SOURCE = "machsuite"
MACHSUITE_AES_CASE = "machsuite/aes/aes"
MACHSUITE_AES_SELECTED_PATH = "aes/aes"
MACHSUITE_AES_REQUIRED_SOURCE_FILES = [
    "aes.c",
    "aes.h",
    "aes_test.c",
]
MACHSUITE_AES_DATA_FILES = [
    "input.data",
    "check.data",
]
MACHSUITE_AES_OPTIONAL_FILES = [
    "hls.tcl",
    "local_support.c",
    "generate.c",
    "Makefile",
]


class MachSuiteAesPreparationIR(PrismBaseModel):
    run_id: str
    case_id: str = MACHSUITE_AES_CASE
    ready: bool
    sources_path: str
    lock_path: str | None = None
    task_path: str
    checkout_path: str
    kernel_path: str
    locked_revision: str | None = None
    task_id: str | None = None
    task_hash: str | None = None
    reference_runner: str | None = None
    hardware_top_module: str | None = None
    program_input: PreparedProgramInputIR | None = None
    source_hashes: dict[str, str] = Field(default_factory=dict)
    data_hashes: dict[str, str] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)

    def runboard_input_hashes(self) -> dict[str, str]:
        result = {
            f"benchmark:{self.case_id}:source:{path}": digest
            for path, digest in self.source_hashes.items()
        }
        result.update(
            {
                f"benchmark:{self.case_id}:data:{path}": digest
                for path, digest in self.data_hashes.items()
            }
        )
        if self.task_hash is not None:
            result[f"benchmark:{self.case_id}:task"] = self.task_hash
        return result


def prepare_machsuite_aes(
    *,
    run_id: str,
    sources_path: str | Path = "benchmarks/sources.yaml",
    lock_path: str | Path = "benchmarks/lock.yaml",
    task_path: str | Path = "benchmarks/tasks/machsuite/aes/aes/task.yaml",
    runboard: RunBoardIR | None = None,
) -> MachSuiteAesPreparationIR:
    sources_path = Path(sources_path)
    task_path = Path(task_path)
    lock_path_obj = Path(lock_path)
    sources = _load_sources(sources_path)
    locked_revision = _locked_revision(_load_yaml(lock_path_obj), MACHSUITE_SOURCE)
    source = sources.sources[MACHSUITE_SOURCE]
    selected_path = _select_aes_path(source.selected)
    checkout_path = _resolve_clone_root(sources_path, sources.clone_root) / MACHSUITE_SOURCE
    kernel_path = checkout_path / selected_path
    notes: list[str] = []
    source_hashes: dict[str, str] = {}
    data_hashes: dict[str, str] = {}
    task: ProgramTaskIR | None = None
    task_hash: str | None = None
    program_input = prepare_program_input(
        run_id=run_id,
        case_id=MACHSUITE_AES_CASE,
        task_path=task_path,
        benchmark_suite=MACHSUITE_SOURCE,
        external_case=MACHSUITE_AES_CASE,
        data_root=kernel_path,
        data_files=MACHSUITE_AES_DATA_FILES,
    )

    if not checkout_path.exists():
        notes.append("MachSuite checkout is missing; run benchmark fetch first.")
    elif not kernel_path.exists():
        notes.append(f"MachSuite AES kernel path is missing: {selected_path}")
    else:
        source_hashes = _hash_files(
            kernel_path,
            [*MACHSUITE_AES_REQUIRED_SOURCE_FILES, *MACHSUITE_AES_OPTIONAL_FILES],
            key_prefix=MACHSUITE_AES_CASE,
        )
        data_hashes = _hash_files(
            kernel_path,
            MACHSUITE_AES_DATA_FILES,
            key_prefix=MACHSUITE_AES_CASE,
        )
        missing_required = [
            file_name
            for file_name in MACHSUITE_AES_REQUIRED_SOURCE_FILES
            if f"{MACHSUITE_AES_CASE}/{file_name}" not in source_hashes
        ]
        missing_data = [
            file_name
            for file_name in MACHSUITE_AES_DATA_FILES
            if f"{MACHSUITE_AES_CASE}/{file_name}" not in data_hashes
        ]
        if missing_required:
            notes.append(f"Missing required MachSuite AES source files: {missing_required}")
        if missing_data:
            notes.append(f"Missing MachSuite AES data files: {missing_data}")

    if not task_path.exists():
        notes.append("MachSuite AES PRISM task manifest is missing.")
    else:
        try:
            task = load_task(task_path)
            task_hash = stable_json_hash(task.model_dump(mode="json"))
        except Exception as exc:
            notes.append(f"MachSuite AES task manifest did not load: {type(exc).__name__}: {exc}")

    ready = bool(
        task is not None
        and program_input.ready
        and kernel_path.exists()
        and all(
            f"{MACHSUITE_AES_CASE}/{name}" in source_hashes
            for name in MACHSUITE_AES_REQUIRED_SOURCE_FILES
        )
        and all(f"{MACHSUITE_AES_CASE}/{name}" in data_hashes for name in MACHSUITE_AES_DATA_FILES)
    )
    if ready:
        notes.append("MachSuite AES benchmark input is ready for PRISM.")

    result = MachSuiteAesPreparationIR(
        run_id=run_id,
        ready=ready,
        sources_path=sources_path.as_posix(),
        lock_path=lock_path_obj.as_posix() if lock_path_obj.exists() else None,
        task_path=task_path.as_posix(),
        checkout_path=checkout_path.as_posix(),
        kernel_path=kernel_path.as_posix(),
        locked_revision=locked_revision,
        task_id=task.task_id if task is not None else None,
        task_hash=task_hash,
        reference_runner=task.reference.runner if task is not None else None,
        hardware_top_module=task.hardware_contract.top_module if task is not None else None,
        program_input=program_input,
        source_hashes=source_hashes,
        data_hashes=data_hashes,
        notes=notes,
    )
    if runboard is not None:
        _record_on_runboard(runboard, result)
    return result


def _record_on_runboard(runboard: RunBoardIR, result: MachSuiteAesPreparationIR) -> None:
    if result.program_input is not None:
        for key, value in result.program_input.runboard_input_hashes().items():
            runboard.record_input_hash(key, value)
    for key, value in result.runboard_input_hashes().items():
        runboard.record_input_hash(key, value)
    if result.ready:
        runboard.advance(
            RunStage.BENCHMARK_PREPARED,
            f"Prepared benchmark input {result.case_id}",
        )
    else:
        runboard.record_note(
            f"Benchmark input {result.case_id} is not ready",
            {"notes": result.notes},
        )


def _load_sources(path: Path) -> BenchmarkSourcesIR:
    return BenchmarkSourcesIR.model_validate(_load_yaml(path))


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or {}
    if not isinstance(payload, dict):
        raise ValueError(f"Expected YAML mapping: {path}")
    return payload


def _locked_revision(lock: dict[str, Any], source_name: str) -> str | None:
    sources = lock.get("sources", {})
    if not isinstance(sources, dict):
        return None
    entry = sources.get(source_name)
    if isinstance(entry, str):
        return entry
    if not isinstance(entry, dict):
        return None
    value = entry.get("commit") or entry.get("revision") or entry.get("tag")
    return value if isinstance(value, str) and value else None


def _resolve_clone_root(sources_path: Path, clone_root: str) -> Path:
    root = Path(clone_root)
    if root.is_absolute():
        return root
    sibling = (sources_path.parent / root).resolve()
    if sibling.exists():
        return sibling
    return root.resolve()


def _select_aes_path(selected: list[str]) -> str:
    if MACHSUITE_AES_SELECTED_PATH in selected:
        return MACHSUITE_AES_SELECTED_PATH
    return MACHSUITE_AES_SELECTED_PATH


def _hash_files(root: Path, files: list[str], *, key_prefix: str) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for file_name in files:
        path = root / file_name
        if path.exists() and path.is_file():
            hashes[f"{key_prefix}/{file_name}"] = sha256_file(path)
    return hashes
