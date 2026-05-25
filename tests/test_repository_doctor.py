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
