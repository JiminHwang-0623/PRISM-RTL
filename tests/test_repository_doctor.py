from __future__ import annotations

from pathlib import Path

from prism_rtl.doctor import repository_doctor_report


def test_repository_doctor_marks_missing_required_paths(tmp_path: Path) -> None:
    report = repository_doctor_report(tmp_path)

    assert report.clone_smoke_ready is False
    assert report.readiness == "missing_required_paths"
    assert report.required_path_summary["missing"] > 0
    assert any(row.path == "pyproject.toml" and not row.present for row in report.required_paths)
    assert report.tool_smoke.readiness == "ready"


def test_repository_doctor_run_smoke_records_harness_and_import_evidence(tmp_path: Path) -> None:
    report = repository_doctor_report(run_smoke=True, run_root=tmp_path)
    by_name = {check.name: check for check in report.smoke_checks}

    assert report.clone_smoke_ready is True
    assert set(by_name) == {
        "gcd_dry_run",
        "gcd_run_audit",
        "smoke_benchmark_audit",
        "chstone_import",
    }
    assert by_name["gcd_dry_run"].status == "pass"
    assert "--run-root" in by_name["gcd_dry_run"].command
    assert str(tmp_path / "doctor-smoke" / "gcd-run") in by_name["gcd_dry_run"].command
    assert "--max-repairs" in by_name["gcd_dry_run"].command
    assert by_name["gcd_dry_run"].details["verdict"] == "pass"
    assert Path(str(by_name["gcd_dry_run"].details["report_path"])).exists()
    assert Path(str(by_name["gcd_dry_run"].details["report_html_path"])).exists()
    assert by_name["gcd_run_audit"].status == "pass"
    assert by_name["gcd_run_audit"].details["audit_kind"] == "run"
    assert by_name["gcd_run_audit"].details["artifact_hashes_checked"] >= 3
    assert by_name["gcd_run_audit"].details["evidence_hashes_checked"] >= 3
    assert by_name["smoke_benchmark_audit"].status == "pass"
    assert "--run-root" in by_name["smoke_benchmark_audit"].command
    assert str(tmp_path / "doctor-smoke" / "bench-run") in by_name["smoke_benchmark_audit"].command
    assert "--max-repairs" in by_name["smoke_benchmark_audit"].command
    assert by_name["smoke_benchmark_audit"].details["audit_kind"] == "benchmark"
    assert by_name["smoke_benchmark_audit"].details["benchmark_rows"] == 1
    assert by_name["smoke_benchmark_audit"].details["nested_runs_checked"] == 1
    assert by_name["chstone_import"].status == "pass"
    assert by_name["chstone_import"].details["total_cases"] == 1
    assert Path(str(by_name["chstone_import"].details["report_path"])).exists()
    assert Path(str(by_name["chstone_import"].details["report_html_path"])).exists()
