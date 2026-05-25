from __future__ import annotations

import json
from pathlib import Path

from prism_rtl.datasets.importer import import_benchmark_manifest


def test_benchmark_import_stages_local_and_external_metadata(tmp_path: Path) -> None:
    result = import_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path="benchmarks/sources.yaml",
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
