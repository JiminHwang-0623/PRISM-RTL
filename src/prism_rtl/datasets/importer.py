from __future__ import annotations

import subprocess
import uuid
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field

from prism_rtl.datasets.manifest import BenchmarkSourcesIR
from prism_rtl.experiments.reports import PriorClaimIR, PriorReproductionIR, SourceStatusIR
from prism_rtl.harness.task_loader import load_task
from prism_rtl.ir.base import PrismBaseModel, sha256_file
from prism_rtl.ir.task import HardwareContractIR, PortIR, ProgramTaskIR
from prism_rtl.reports.html import render_html

ImportCaseStatus = Literal[
    "ready",
    "pending_checkout",
    "pending_task_manifest",
    "missing_source_metadata",
    "invalid_task",
]

EXTERNAL_SOURCE_EXTENSIONS = {
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
    ".py",
    ".sv",
    ".svh",
    ".v",
    ".vh",
}
MAX_EXTERNAL_SOURCE_HASHES = 200


class PortSummaryIR(PrismBaseModel):
    name: str
    width: int
    direction: str
    signed: bool = False


class HardwareContractSummaryIR(PrismBaseModel):
    top_module: str | None = None
    interface_protocol: str | None = None
    input_ports: list[PortSummaryIR] = Field(default_factory=list)
    output_ports: list[PortSummaryIR] = Field(default_factory=list)
    latency_kind: str | None = None
    latency_cycles: int | None = None
    latency_max_cycles: int | None = None
    initiation_interval: int | None = None
    test_vector_count: int = Field(default=0, ge=0)


class LeakageMetadataIR(PrismBaseModel):
    risk: Literal["unknown", "public_benchmark", "holdout_candidate"] = "unknown"
    notes: list[str] = Field(default_factory=list)


class ImportedBenchmarkCaseIR(PrismBaseModel):
    case_id: str
    source_name: str
    status: ImportCaseStatus
    task_path: str | None = None
    external_case: str | None = None
    source_url: str | None = None
    license_note: str | None = None
    citation: str | None = None
    locked_revision: str | None = None
    checkout_path: str | None = None
    checkout_present: bool = False
    reference_program_path: str | None = None
    reference_program_sha256: str | None = None
    source_hashes: dict[str, str] = Field(default_factory=dict)
    input_generator: str | None = None
    golden_checker: str | None = None
    known_upstream_implementation: str | None = None
    hardware_contract: HardwareContractSummaryIR = Field(default_factory=HardwareContractSummaryIR)
    source_status: SourceStatusIR = Field(default_factory=SourceStatusIR)
    prior_claim: PriorClaimIR = Field(default_factory=PriorClaimIR)
    prior_reproduction: PriorReproductionIR = Field(default_factory=PriorReproductionIR)
    leakage: LeakageMetadataIR = Field(default_factory=LeakageMetadataIR)
    notes: list[str] = Field(default_factory=list)


class BenchmarkImportSummaryIR(PrismBaseModel):
    total_cases: int = Field(ge=0)
    local_cases: int = Field(ge=0)
    external_cases: int = Field(ge=0)
    ready_cases: int = Field(ge=0)
    pending_cases: int = Field(ge=0)
    invalid_cases: int = Field(ge=0)


class BenchmarkImportRunIR(PrismBaseModel):
    manifest_id: str
    import_id: str
    run_dir: str
    manifest_path: str
    source_manifest_path: str | None = None
    lock_path: str | None = None
    import_manifest_path: str
    report_path: str
    report_html_path: str
    summary: BenchmarkImportSummaryIR
    cases: list[ImportedBenchmarkCaseIR]


class BenchmarkCaseCollectionIR(PrismBaseModel):
    manifest_id: str
    manifest_path: str
    source_manifest_path: str | None = None
    lock_path: str | None = None
    cases: list[ImportedBenchmarkCaseIR]


def collect_benchmark_cases(
    manifest_path: str | Path,
    *,
    sources_path: str | Path = "benchmarks/sources.yaml",
    lock_path: str | Path = "benchmarks/lock.yaml",
) -> BenchmarkCaseCollectionIR:
    manifest = _load_yaml(manifest_path)
    manifest_id = str(manifest.get("manifest_id") or Path(manifest_path).stem)
    sources = _load_sources(sources_path)
    lock = _load_yaml(lock_path) if Path(lock_path).exists() else {}
    prior_rows = _prior_rows_by_case(manifest)
    external_task_paths = _external_task_paths(manifest)

    cases: list[ImportedBenchmarkCaseIR] = []
    for case_path in manifest.get("cases", []):
        cases.append(_import_local_case(str(case_path), prior_rows))
    for external_case in manifest.get("external_cases", []):
        external_case_id = str(external_case)
        cases.append(
            _import_external_case(
                external_case_id,
                sources,
                lock,
                prior_rows,
                task_path=external_task_paths.get(external_case_id),
            )
        )

    return BenchmarkCaseCollectionIR(
        manifest_id=manifest_id,
        manifest_path=Path(manifest_path).as_posix(),
        source_manifest_path=Path(sources_path).as_posix(),
        lock_path=Path(lock_path).as_posix() if Path(lock_path).exists() else None,
        cases=cases,
    )


def import_benchmark_manifest(
    manifest_path: str | Path,
    *,
    sources_path: str | Path = "benchmarks/sources.yaml",
    lock_path: str | Path = "benchmarks/lock.yaml",
    run_root: str | Path = "runs",
) -> BenchmarkImportRunIR:
    collection = collect_benchmark_cases(
        manifest_path,
        sources_path=sources_path,
        lock_path=lock_path,
    )

    import_id = f"import-{uuid.uuid4().hex[:12]}"
    run_dir = Path(run_root) / import_id
    run_dir.mkdir(parents=True, exist_ok=True)
    import_manifest_path = run_dir / "import_manifest.json"
    report_path = run_dir / "report.md"
    report_html_path = run_dir / "report.html"
    result = BenchmarkImportRunIR(
        manifest_id=collection.manifest_id,
        import_id=import_id,
        run_dir=run_dir.as_posix(),
        manifest_path=collection.manifest_path,
        source_manifest_path=collection.source_manifest_path,
        lock_path=collection.lock_path,
        import_manifest_path=import_manifest_path.as_posix(),
        report_path=report_path.as_posix(),
        report_html_path=report_html_path.as_posix(),
        summary=_summary(collection.cases),
        cases=collection.cases,
    )
    report_markdown = render_benchmark_import_markdown(result)
    import_manifest_path.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    report_path.write_text(report_markdown, encoding="utf-8")
    report_html_path.write_text(
        render_html(report_markdown, title=f"PRISM-RTL Benchmark Import: {result.manifest_id}"),
        encoding="utf-8",
    )
    return result


def render_benchmark_import_markdown(result: BenchmarkImportRunIR) -> str:
    lines = [
        f"# PRISM-RTL Benchmark Import: {result.manifest_id}",
        "",
        f"- Import ID: `{result.import_id}`",
        f"- Cases: `{result.summary.total_cases}`",
        f"- Ready local cases: `{result.summary.ready_cases}`",
        f"- Pending or incomplete cases: `{result.summary.pending_cases}`",
        "",
        "## Import Scope",
        "",
        "This import stages benchmark metadata only. No external source code is copied into "
        "the repository or the import run directory.",
        "",
        "## Cases",
        "",
        "| Case | Source | Status | Reference | Source files | Contract | License |",
        "| --- | --- | --- | --- | ---: | --- | --- |",
    ]
    for case in result.cases:
        if case.source_name == "local":
            reference = case.reference_program_path or case.external_case or "pending"
        else:
            reference = case.external_case or case.reference_program_path or "pending"
        contract = case.hardware_contract.top_module or "pending"
        license_note = case.license_note or "pending"
        source_files = len(case.source_hashes)
        lines.append(
            f"| `{case.case_id}` | `{case.source_name}` | `{case.status}` | "
            f"`{reference}` | `{source_files}` | `{contract}` | {license_note} |"
        )

    lines.extend(
        [
            "",
            "## Evidence Notes",
            "",
            "- `ready` means a local task manifest loaded, reference/source hashes were recorded, "
            "and the hardware contract summary is present.",
            "- `pending_checkout` means metadata is staged but the upstream repository has not "
            "been cloned under the configured ignored checkout root.",
            "- `pending_task_manifest` means the upstream checkout exists, but PRISM still needs "
            "a public task manifest, input generator, golden checker, and hardware contract.",
            "- External source hashes are recorded under case-relative keys from selected "
            "checkout paths when they exist; the source code stays in the ignored checkout root.",
            "- Leakage metadata defaults to `public_benchmark` for known public corpora and "
            "`holdout_candidate` for hand-written local seed cases.",
            "",
        ]
    )
    return "\n".join(lines)


def _import_local_case(
    case_path: str,
    prior_rows: dict[str, dict[str, Any]],
) -> ImportedBenchmarkCaseIR:
    try:
        task = load_task(case_path)
    except Exception as exc:  # pragma: no cover - exercised through schema status checks.
        return ImportedBenchmarkCaseIR(
            case_id=Path(case_path).parent.name or Path(case_path).stem,
            source_name="local",
            status="invalid_task",
            task_path=case_path,
            license_note="Hand-written PRISM-RTL example; use under the repository license.",
            citation="PRISM-RTL examples.",
            source_status=SourceStatusIR(upstream_available=True, license_checked=True),
            leakage=LeakageMetadataIR(
                risk="holdout_candidate",
                notes=["Local task manifest failed validation during import."],
            ),
            notes=[str(exc)],
        )

    prior = prior_rows.get(task.task_id) or prior_rows.get(case_path) or {}
    return ImportedBenchmarkCaseIR(
        case_id=task.task_id,
        source_name="local",
        status="ready",
        task_path=case_path,
        license_note="Hand-written PRISM-RTL example; use under the repository license.",
        citation="PRISM-RTL examples.",
        checkout_present=True,
        reference_program_path=_reference_display_path(case_path, task),
        reference_program_sha256=task.reference.hash,
        source_hashes=_source_hashes(case_path, task),
        input_generator=_input_generator(task),
        golden_checker=task.reference.runner,
        hardware_contract=_hardware_contract_summary(task.hardware_contract),
        source_status=SourceStatusIR.model_validate(
            prior.get(
                "source_status",
                {"upstream_available": True, "license_checked": True},
            )
        ),
        prior_claim=PriorClaimIR.model_validate(prior.get("prior_claim", {})),
        prior_reproduction=PriorReproductionIR.model_validate(prior.get("prior_reproduction", {})),
        leakage=LeakageMetadataIR(
            risk="holdout_candidate",
            notes=["Hand-written seed case intended for local smoke and holdout-style checks."],
        ),
    )


def _import_external_case(
    external_case: str,
    sources: BenchmarkSourcesIR,
    lock: dict[str, Any],
    prior_rows: dict[str, dict[str, Any]],
    *,
    task_path: str | None = None,
) -> ImportedBenchmarkCaseIR:
    source_name, _, selected_case = external_case.partition("/")
    source = sources.sources.get(source_name)
    prior = prior_rows.get(external_case) or {}
    locked_revision = _locked_revision(lock, source_name)
    if source is None:
        return ImportedBenchmarkCaseIR(
            case_id=external_case,
            source_name=source_name,
            status="missing_source_metadata",
            external_case=external_case,
            source_status=SourceStatusIR(upstream_available=False, license_checked=False),
            prior_claim=PriorClaimIR.model_validate(prior.get("prior_claim", {})),
            prior_reproduction=PriorReproductionIR.model_validate(
                prior.get("prior_reproduction", {})
            ),
            leakage=_public_benchmark_leakage(),
            task_path=task_path,
            notes=[f"No source metadata for `{source_name}` in sources manifest."],
        )

    checkout_path = Path(sources.clone_root) / source_name
    selected_path = checkout_path / selected_case if selected_case else checkout_path
    checkout_present = checkout_path.exists()
    selected_present = selected_path.exists()
    status: ImportCaseStatus
    notes: list[str] = []
    source_hashes: dict[str, str] = {}
    checkout_revision = locked_revision
    task: ProgramTaskIR | None = None
    task_error: str | None = None
    if task_path is not None:
        notes.append(f"Public PRISM task manifest configured at `{task_path}`.")
        try:
            task = load_task(task_path)
        except Exception as exc:  # pragma: no cover - parser-specific message.
            task_error = f"{type(exc).__name__}: {exc}"

    if not checkout_present:
        status = "pending_checkout"
        notes.append("Clone the upstream repository under the ignored checkout root.")
    elif not selected_present:
        status = "pending_task_manifest"
        notes.append("The checkout exists, but the selected kernel path was not found.")
    else:
        checkout_revision = locked_revision or _checkout_revision(checkout_path)
        source_hashes, total_source_files = _external_source_hashes(
            selected_path,
            external_case=external_case,
        )
        if task_path is None:
            status = "pending_task_manifest"
            notes.append(
                "Selected upstream source exists; create a PRISM task manifest before runs."
            )
        elif task_error is not None:
            status = "invalid_task"
            notes.append(f"Configured PRISM task manifest did not load: {task_error}")
        elif task is not None and not _task_sources_present(task):
            status = "invalid_task"
            notes.append("Configured PRISM task manifest points to missing external source files.")
        else:
            status = "ready"
            notes.append("Selected upstream source and PRISM task manifest are ready.")
        notes.append(
            f"Recorded {len(source_hashes)} selected upstream source hash(es)"
            + (
                f" out of {total_source_files} matching source file(s)."
                if total_source_files != len(source_hashes)
                else "."
            )
        )

    return ImportedBenchmarkCaseIR(
        case_id=external_case,
        source_name=source_name,
        status=status,
        external_case=external_case,
        source_url=source.url,
        license_note=source.license_note,
        citation=source.citation,
        locked_revision=locked_revision,
        task_path=task_path,
        checkout_path=checkout_path.as_posix(),
        checkout_present=checkout_present,
        reference_program_path=task.reference.path if task is not None else None,
        reference_program_sha256=task.reference.hash if task is not None else None,
        input_generator=_input_generator(task) if task is not None else None,
        golden_checker=task.reference.runner if task is not None else None,
        known_upstream_implementation=selected_path.as_posix() if selected_present else None,
        source_hashes=source_hashes,
        hardware_contract=_hardware_contract_summary(task.hardware_contract)
        if task is not None
        else HardwareContractSummaryIR(),
        source_status=SourceStatusIR(
            upstream_available=bool(source.url),
            license_checked=False,
            source_commit=checkout_revision,
        ),
        prior_claim=PriorClaimIR.model_validate(prior.get("prior_claim", {})),
        prior_reproduction=PriorReproductionIR.model_validate(prior.get("prior_reproduction", {})),
        leakage=_public_benchmark_leakage(),
        notes=notes,
    )


def _load_yaml(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or {}
    if not isinstance(payload, dict):
        raise ValueError(f"Expected mapping in YAML file: {path}")
    return payload


def _load_sources(path: str | Path) -> BenchmarkSourcesIR:
    return BenchmarkSourcesIR.model_validate(_load_yaml(path))


def _prior_rows_by_case(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = manifest.get("rows", [])
    if not isinstance(rows, list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("case_id"), str):
            result[row["case_id"]] = row
    return result


def _external_task_paths(manifest: dict[str, Any]) -> dict[str, str]:
    external_tasks = manifest.get("external_tasks", {})
    if not isinstance(external_tasks, dict):
        return {}
    return {
        case_id: task_path
        for case_id, task_path in external_tasks.items()
        if isinstance(case_id, str) and isinstance(task_path, str)
    }


def _summary(cases: list[ImportedBenchmarkCaseIR]) -> BenchmarkImportSummaryIR:
    pending_statuses = {"pending_checkout", "pending_task_manifest", "missing_source_metadata"}
    return BenchmarkImportSummaryIR(
        total_cases=len(cases),
        local_cases=sum(case.source_name == "local" for case in cases),
        external_cases=sum(case.source_name != "local" for case in cases),
        ready_cases=sum(case.status == "ready" for case in cases),
        pending_cases=sum(case.status in pending_statuses for case in cases),
        invalid_cases=sum(case.status == "invalid_task" for case in cases),
    )


def _reference_display_path(case_path: str, task: ProgramTaskIR) -> str:
    return (Path(case_path).parent / task.reference.path).as_posix()


def _source_hashes(case_path: str, task: ProgramTaskIR) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for source in task.sources:
        source_path = task.resolve(source)
        if source_path.exists():
            hashes[(Path(case_path).parent / source).as_posix()] = sha256_file(source_path)
    return hashes


def _task_sources_present(task: ProgramTaskIR) -> bool:
    return all(
        (Path(task.root) / source).exists() for source in [*task.sources, task.reference.path]
    )


def _external_source_hashes(
    selected_path: Path,
    *,
    external_case: str,
) -> tuple[dict[str, str], int]:
    if selected_path.is_file():
        paths = [selected_path] if _is_external_source_file(selected_path) else []
    else:
        paths = [
            path
            for path in selected_path.rglob("*")
            if path.is_file() and _is_external_source_file(path)
        ]
    sorted_paths = sorted(
        paths, key=lambda path: _external_source_key(path, selected_path, external_case)
    )
    return (
        {
            _external_source_key(path, selected_path, external_case): sha256_file(path)
            for path in sorted_paths[:MAX_EXTERNAL_SOURCE_HASHES]
        },
        len(sorted_paths),
    )


def _external_source_key(path: Path, selected_path: Path, external_case: str) -> str:
    if selected_path.is_file():
        return external_case
    return f"{external_case}/{path.relative_to(selected_path).as_posix()}"


def _is_external_source_file(path: Path) -> bool:
    if any(part.startswith(".") for part in path.parts):
        return False
    return path.suffix.lower() in EXTERNAL_SOURCE_EXTENSIONS


def _input_generator(task: ProgramTaskIR) -> str:
    if task.hardware_contract.test_vectors:
        return "hardware_contract.test_vectors"
    return task.reference.runner


def _hardware_contract_summary(contract: HardwareContractIR) -> HardwareContractSummaryIR:
    return HardwareContractSummaryIR(
        top_module=contract.top_module,
        interface_protocol=contract.interface_protocol,
        input_ports=[_port_summary(port) for port in contract.input_ports],
        output_ports=[_port_summary(port) for port in contract.output_ports],
        latency_kind=contract.latency.kind,
        latency_cycles=contract.latency.cycles,
        latency_max_cycles=contract.latency.max_cycles,
        initiation_interval=contract.throughput.initiation_interval,
        test_vector_count=len(contract.test_vectors),
    )


def _port_summary(port: PortIR) -> PortSummaryIR:
    return PortSummaryIR(
        name=port.name,
        width=port.width,
        direction=port.direction,
        signed=port.signed,
    )


def _locked_revision(lock: dict[str, Any], source_name: str) -> str | None:
    sources = lock.get("sources", {})
    if not isinstance(sources, dict):
        return None
    entry = sources.get(source_name)
    if isinstance(entry, str):
        return entry
    if not isinstance(entry, dict):
        return None
    for key in ("commit", "revision", "tag", "release"):
        value = entry.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _checkout_revision(checkout_path: Path) -> str | None:
    if not (checkout_path / ".git").exists():
        return None
    completed = subprocess.run(
        ["git", "-C", checkout_path.as_posix(), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if completed.returncode != 0:
        return None
    return completed.stdout.strip() or None


def _public_benchmark_leakage() -> LeakageMetadataIR:
    return LeakageMetadataIR(
        risk="public_benchmark",
        notes=["Public benchmark corpus; avoid treating unseen status as guaranteed."],
    )
