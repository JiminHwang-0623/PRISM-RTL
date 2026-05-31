from __future__ import annotations

from pathlib import Path

from prism_rtl.benchmarks.machsuite import MACHSUITE_AES_CASE, prepare_machsuite_aes
from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.stages import RunStage


def test_prepare_machsuite_aes_records_hashes_and_runboard_inputs(tmp_path: Path) -> None:
    sources_path, lock_path, task_path = _make_machsuite_fixture(tmp_path)
    runboard = RunBoardIR(run_id="run-aes")

    result = prepare_machsuite_aes(
        run_id="run-aes",
        sources_path=sources_path,
        lock_path=lock_path,
        task_path=task_path,
        runboard=runboard,
    )

    assert result.ready is True
    assert result.case_id == MACHSUITE_AES_CASE
    assert result.locked_revision == "abc123"
    assert result.task_id == "machsuite_aes256_ecb"
    assert result.reference_runner == "make run"
    assert result.hardware_top_module == "prism_machsuite_aes256_ecb"
    assert f"{MACHSUITE_AES_CASE}/aes.c" in result.source_hashes
    assert f"{MACHSUITE_AES_CASE}/input.data" in result.data_hashes
    assert result.task_hash is not None
    assert "MachSuite AES benchmark input is ready for PRISM." in result.notes

    assert runboard.current_stage == RunStage.BENCHMARK_PREPARED
    assert f"benchmark:{MACHSUITE_AES_CASE}:task" in runboard.input_hashes
    assert (
        f"benchmark:{MACHSUITE_AES_CASE}:source:{MACHSUITE_AES_CASE}/aes.c"
        in runboard.input_hashes
    )
    assert any(event.event_type == "input_registered" for event in runboard.events)


def test_prepare_machsuite_aes_reports_missing_checkout(tmp_path: Path) -> None:
    sources_path = tmp_path / "sources.yaml"
    sources_path.write_text(
        "\n".join(
            [
                f"clone_root: {(tmp_path / 'external').as_posix()}",
                "sources:",
                "  machsuite:",
                "    url: https://example.invalid/MachSuite.git",
                "    license_note: local fixture",
                "    citation: local fixture",
                "    priority: 1",
                "    selected:",
                "      - aes/aes",
                "",
            ]
        ),
        encoding="utf-8",
    )
    lock_path = tmp_path / "lock.yaml"
    lock_path.write_text("sources:\n  machsuite:\n    commit: abc123\n", encoding="utf-8")
    task_path = tmp_path / "missing-task.yaml"
    runboard = RunBoardIR(run_id="run-missing")

    result = prepare_machsuite_aes(
        run_id="run-missing",
        sources_path=sources_path,
        lock_path=lock_path,
        task_path=task_path,
        runboard=runboard,
    )

    assert result.ready is False
    assert "MachSuite checkout is missing; run benchmark fetch first." in result.notes
    assert "MachSuite AES PRISM task manifest is missing." in result.notes
    assert runboard.current_stage == RunStage.INPUT_INGESTED
    assert runboard.input_hashes == {}
    assert runboard.events[-1].event_type == "note"


def _make_machsuite_fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
    kernel = tmp_path / "external" / "machsuite" / "aes" / "aes"
    kernel.mkdir(parents=True)
    for file_name, content in {
        "aes.c": "void aes256_encrypt_ecb(void) {}\n",
        "aes.h": "void aes256_encrypt_ecb(void);\n",
        "aes_test.c": "int main(void) { return 0; }\n",
        "input.data": "input\n",
        "check.data": "check\n",
        "hls.tcl": "set_top aes256_encrypt_ecb\n",
        "local_support.c": "void support(void) {}\n",
        "generate.c": "int generate(void) { return 0; }\n",
        "Makefile": "run:\n\ttrue\n",
    }.items():
        (kernel / file_name).write_text(content, encoding="utf-8")

    sources_path = tmp_path / "sources.yaml"
    sources_path.write_text(
        "\n".join(
            [
                f"clone_root: {(tmp_path / 'external').as_posix()}",
                "sources:",
                "  machsuite:",
                "    url: https://example.invalid/MachSuite.git",
                "    license_note: local fixture",
                "    citation: local fixture",
                "    priority: 1",
                "    selected:",
                "      - aes/aes",
                "",
            ]
        ),
        encoding="utf-8",
    )
    lock_path = tmp_path / "lock.yaml"
    lock_path.write_text("sources:\n  machsuite:\n    commit: abc123\n", encoding="utf-8")
    task_path = tmp_path / "task.yaml"
    task_path.write_text(
        "\n".join(
            [
                "task_id: machsuite_aes256_ecb",
                "name: MachSuite AES fixture",
                "language: c",
                "sources:",
                f"  - {(kernel / 'aes.c').as_posix()}",
                f"  - {(kernel / 'aes.h').as_posix()}",
                "reference:",
                f"  path: {(kernel / 'aes_test.c').as_posix()}",
                '  runner: "make run"',
                "  determinism: external",
                "hardware_contract:",
                "  top_module: prism_machsuite_aes256_ecb",
                "  interface_protocol: start_done",
                "  input_ports:",
                "    - {name: key, width: 256, direction: input}",
                "    - {name: block_in, width: 128, direction: input}",
                "  output_ports:",
                "    - {name: block_out, width: 128, direction: output}",
                "  latency:",
                "    kind: target",
                "    max_cycles: 256",
                "  throughput:",
                "    initiation_interval: 257",
                "  test_vectors:",
                "    - {key: 1, block_in: 2, block_out: 3}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return sources_path, lock_path, task_path
