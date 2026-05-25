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
    assert set(by_name) == {"gcd_dry_run", "chstone_import"}
    assert by_name["gcd_dry_run"].status == "pass"
    assert by_name["gcd_dry_run"].details["verdict"] == "pass"
    assert Path(str(by_name["gcd_dry_run"].details["report_path"])).exists()
    assert Path(str(by_name["gcd_dry_run"].details["report_html_path"])).exists()
    assert by_name["chstone_import"].status == "pass"
    assert by_name["chstone_import"].details["total_cases"] == 1
    assert Path(str(by_name["chstone_import"].details["report_path"])).exists()
