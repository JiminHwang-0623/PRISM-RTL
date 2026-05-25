from __future__ import annotations

import json
import subprocess
from pathlib import Path

from prism_rtl.datasets.importer import import_benchmark_manifest


def test_benchmark_import_stages_local_and_external_metadata(tmp_path: Path) -> None:
    sources_path = _write_sources_with_clone_root(tmp_path, tmp_path / "missing-external")
    result = import_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path=sources_path,
        lock_path="benchmarks/lock.yaml",
        run_root=tmp_path,
    )

    import_manifest = Path(result.import_manifest_path)
    report = Path(result.report_path)
    report_html = Path(result.report_html_path)
    assert import_manifest.exists()
    assert report.exists()
    assert report_html.exists()
    assert result.summary.total_cases == 8
    assert result.summary.ready_cases == 3
    assert result.summary.pending_cases == 5

    local_cases = {case.case_id: case for case in result.cases if case.source_name == "local"}
    assert set(local_cases) == {"fir_16tap", "gcd", "matrix_vector_4x4"}
    fir = local_cases["fir_16tap"]
    assert fir.status == "ready"
    assert fir.reference_program_path == "examples/fir_16tap/fir_16tap.py"
    assert fir.reference_program_sha256
    assert fir.input_generator == "hardware_contract.test_vectors"
    assert fir.golden_checker == "python fir_16tap.py {samples}"
    assert fir.hardware_contract.top_module == "prism_fir_16tap"
    assert fir.hardware_contract.test_vector_count == 2
    assert "examples/fir_16tap/fir_16tap.py" in fir.source_hashes

    external_cases = {
        case.case_id: case for case in result.cases if case.source_name == "machsuite"
    }
    assert external_cases["machsuite/aes/aes"].status == "pending_checkout"
    assert external_cases["machsuite/aes/aes"].source_url is not None
    assert external_cases["machsuite/aes/aes"].source_url.endswith("MachSuite.git")
    assert external_cases["machsuite/aes/aes"].license_note
    assert external_cases["machsuite/aes/aes"].leakage.risk == "public_benchmark"

    payload = json.loads(import_manifest.read_text(encoding="utf-8"))
    assert payload["summary"]["ready_cases"] == 3
    assert "No external source code is copied" in report.read_text(encoding="utf-8")
    html = report_html.read_text(encoding="utf-8")
    assert "<table>" in html
    assert "PRISM-RTL Benchmark Import: professor_seed" in html


def test_benchmark_import_records_fetched_external_source_hashes(tmp_path: Path) -> None:
    checkout = _make_external_checkout(tmp_path)
    revision = _git_revision(checkout)
    sources_path = tmp_path / "sources.yaml"
    sources_path.write_text(
        "\n".join(
            [
                f"clone_root: {(tmp_path / 'external').as_posix()}",
                "sources:",
                "  toybench:",
                "    url: https://example.invalid/toybench.git",
                "    license_note: Local test fixture.",
                "    citation: Local test fixture.",
                "    priority: 1",
                "    selected:",
                "      - kernels/toy",
                "",
            ]
        ),
        encoding="utf-8",
    )
    manifest_path = tmp_path / "manifest.yaml"
    manifest_path.write_text(
        "\n".join(
            [
                "manifest_id: external_smoke",
                "cases: []",
                "external_cases:",
                "  - toybench/kernels/toy",
                "",
            ]
        ),
        encoding="utf-8",
    )

    result = import_benchmark_manifest(
        manifest_path,
        sources_path=sources_path,
        lock_path=tmp_path / "missing-lock.yaml",
        run_root=tmp_path / "runs",
    )

    case = result.cases[0]
    report = Path(result.report_path).read_text(encoding="utf-8")
    assert case.status == "pending_task_manifest"
    assert case.checkout_present is True
    assert (
        case.known_upstream_implementation
        == (tmp_path / "external" / "toybench" / "kernels" / "toy").as_posix()
    )
    assert case.source_status.source_commit == revision
    assert len(case.source_hashes) == 2
    assert "toybench/kernels/toy/kernel.c" in case.source_hashes
    assert all(not path.startswith(tmp_path.as_posix()) for path in case.source_hashes)
    assert all(".git" not in path for path in case.source_hashes)
    assert "Recorded 2 selected upstream source hash(es)." in case.notes
    assert "| `toybench/kernels/toy` | `toybench` | `pending_task_manifest` |" in report
    assert "| `2` | `pending` | Local test fixture." in report


def test_benchmark_import_marks_external_case_ready_with_task_manifest(
    tmp_path: Path,
) -> None:
    checkout = _make_external_checkout(tmp_path)
    revision = _git_revision(checkout)
    kernel = checkout / "kernels" / "toy"
    task_path = tmp_path / "toy_task.yaml"
    task_path.write_text(
        "\n".join(
            [
                "task_id: toybench_toy",
                "name: Toy external kernel",
                "language: c",
                "sources:",
                f"  - {(kernel / 'kernel.c').as_posix()}",
                f"  - {(kernel / 'kernel.h').as_posix()}",
                "reference:",
                f"  path: {(kernel / 'kernel.c').as_posix()}",
                '  runner: "cc kernel.c && ./a.out"',
                "  determinism: external",
                "hardware_contract:",
                "  top_module: prism_toybench_toy",
                "  interface_protocol: start_done",
                "  input_ports:",
                "    - {name: in_value, width: 8, direction: input}",
                "  output_ports:",
                "    - {name: result, width: 8, direction: output}",
                "  latency:",
                "    kind: fixed",
                "    cycles: 1",
                "  throughput:",
                "    initiation_interval: 1",
                "  test_vectors:",
                "    - {in_value: 7, result: 7}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    sources_path = tmp_path / "sources.yaml"
    sources_path.write_text(
        "\n".join(
            [
                f"clone_root: {(tmp_path / 'external').as_posix()}",
                "sources:",
                "  toybench:",
                "    url: https://example.invalid/toybench.git",
                "    license_note: Local test fixture.",
                "    citation: Local test fixture.",
                "    priority: 1",
                "    selected:",
                "      - kernels/toy",
                "",
            ]
        ),
        encoding="utf-8",
    )
    manifest_path = tmp_path / "manifest.yaml"
    manifest_path.write_text(
        "\n".join(
            [
                "manifest_id: external_ready",
                "cases: []",
                "external_cases:",
                "  - toybench/kernels/toy",
                "external_tasks:",
                f"  toybench/kernels/toy: {task_path.as_posix()}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    result = import_benchmark_manifest(
        manifest_path,
        sources_path=sources_path,
        lock_path=tmp_path / "missing-lock.yaml",
        run_root=tmp_path / "runs",
    )

    case = result.cases[0]
    report = Path(result.report_path).read_text(encoding="utf-8")
    assert result.summary.ready_cases == 1
    assert result.summary.pending_cases == 0
    assert case.status == "ready"
    assert case.task_path == task_path.as_posix()
    assert case.reference_program_sha256
    assert case.source_status.source_commit == revision
    assert case.input_generator == "hardware_contract.test_vectors"
    assert case.golden_checker == "cc kernel.c && ./a.out"
    assert case.hardware_contract.top_module == "prism_toybench_toy"
    assert "toybench/kernels/toy/kernel.c" in case.source_hashes
    assert "Selected upstream source and PRISM task manifest are ready." in case.notes
    assert "| `toybench/kernels/toy` | `toybench` | `ready` |" in report
    assert "| `2` | `prism_toybench_toy` | Local test fixture." in report


def test_chstone_smoke_manifest_stages_public_task_without_checkout(tmp_path: Path) -> None:
    sources_path = _write_sources_with_clone_root(tmp_path, tmp_path / "missing-external")

    result = import_benchmark_manifest(
        "benchmarks/manifests/chstone_smoke.yaml",
        sources_path=sources_path,
        lock_path="benchmarks/lock.yaml",
        run_root=tmp_path,
    )

    assert result.summary.total_cases == 1
    assert result.summary.ready_cases == 0
    assert result.summary.pending_cases == 1
    case = result.cases[0]
    report = Path(result.report_path).read_text(encoding="utf-8")
    assert case.case_id == "chstone/sha"
    assert case.source_name == "chstone"
    assert case.status == "pending_checkout"
    assert case.task_path == "benchmarks/tasks/chstone/sha/task.yaml"
    assert case.checkout_present is False
    assert case.source_url is not None
    assert case.source_url.endswith("CHStone.git")
    assert case.hardware_contract.top_module == "prism_chstone_sha"
    assert case.hardware_contract.test_vector_count == 1
    assert "Clone the upstream repository under the ignored checkout root." in case.notes
    assert "| `chstone/sha` | `chstone` | `pending_checkout` |" in report


def _make_external_checkout(tmp_path: Path) -> Path:
    checkout = tmp_path / "external" / "toybench"
    kernel = checkout / "kernels" / "toy"
    kernel.mkdir(parents=True)
    (kernel / "kernel.c").write_text("int toy(void) { return 7; }\n", encoding="utf-8")
    (kernel / "kernel.h").write_text("int toy(void);\n", encoding="utf-8")
    (kernel / "README.txt").write_text("not hashed as source\n", encoding="utf-8")
    _git(["init"], checkout)
    _git(["add", "."], checkout)
    _git(
        ["-c", "user.email=test@example.com", "-c", "user.name=Test", "commit", "-m", "seed"],
        checkout,
    )
    return checkout


def _write_sources_with_clone_root(tmp_path: Path, clone_root: Path) -> Path:
    sources_path = tmp_path / "sources.yaml"
    sources_path.write_text(
        Path("benchmarks/sources.yaml")
        .read_text(encoding="utf-8")
        .replace("clone_root: benchmarks/external", f"clone_root: {clone_root.as_posix()}"),
        encoding="utf-8",
    )
    return sources_path


def _git_revision(checkout: Path) -> str:
    completed = subprocess.run(
        ["git", "-C", checkout.as_posix(), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.strip()


def _git(args: list[str], cwd: Path) -> None:
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
