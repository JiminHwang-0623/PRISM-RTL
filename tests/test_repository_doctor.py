from __future__ import annotations

from pathlib import Path

import pytest

from prism_rtl import __version__
from prism_rtl.doctor import SmokeCheckIR, repository_doctor_report


def test_repository_doctor_marks_missing_required_paths(tmp_path: Path) -> None:
    report = repository_doctor_report(tmp_path)

    assert report.clone_smoke_ready is False
    assert report.readiness == "missing_required_paths"
    assert report.required_path_summary["missing"] > 0
    assert any(row.path == "pyproject.toml" and not row.present for row in report.required_paths)
    assert report.tool_smoke.readiness == "ready"


def test_repository_doctor_requires_public_license_file() -> None:
    report = repository_doctor_report()
    by_path = {row.path: row for row in report.required_paths}

    assert by_path["LICENSE"].present is True
    assert by_path["LICENSE"].kind == "file"


def test_repository_doctor_reports_no_secret_quality_gate_commands() -> None:
    report = repository_doctor_report()

    assert "uv run ruff format --check ." in report.no_secret_quality_commands
    assert "uv run ruff check ." in report.no_secret_quality_commands
    assert "uv run mypy src tests" in report.no_secret_quality_commands
    assert "uv run pytest tests/test_public_hygiene.py" in report.no_secret_quality_commands
    assert "uv run pytest" in report.no_secret_quality_commands
    assert "uv build" in report.no_secret_quality_commands
    assert (
        "WHEEL=\"$(find dist -name 'prism_rtl-*.whl' | sort | tail -n 1)\""
        in report.no_secret_quality_commands
    )
    assert "/tmp/prism-wheel-smoke/bin/prism --help" in report.no_secret_quality_commands
    assert "/tmp/prism-wheel-smoke/bin/prism --version" in report.no_secret_quality_commands
    assert "/tmp/prism-wheel-smoke/bin/prism audit --help" in report.no_secret_quality_commands
    assert "/tmp/prism-wheel-smoke/bin/prism models" in report.no_secret_quality_commands
    assert (
        "/tmp/prism-wheel-smoke/bin/prism inspect examples/gcd/task.yaml"
        in report.no_secret_quality_commands
    )
    assert (
        "/tmp/prism-wheel-smoke/bin/prism dry-call --provider fake"
        in report.no_secret_quality_commands
    )
    for command_group in ("providers", "tools", "bench", "memory", "evolve"):
        assert (
            f"/tmp/prism-wheel-smoke/bin/prism {command_group}" in report.no_secret_quality_commands
        )
    assert "/tmp/prism-wheel-smoke/bin/prism doctor" in report.no_secret_quality_commands
    assert (
        "/tmp/prism-wheel-smoke/bin/prism doctor --run-smoke "
        "--run-root /tmp/prism-wheel-doctor-smoke "
        "--output /tmp/prism-wheel-doctor.json"
    ) in report.no_secret_quality_commands


def test_repository_doctor_reports_scoped_cli_help_smoke_commands() -> None:
    report = repository_doctor_report()

    assert ["uv", "run", "prism", "--version"] in report.no_secret_smoke_commands
    assert ["uv", "run", "prism", "audit", "--help"] in report.no_secret_smoke_commands
    assert ["uv", "run", "prism", "models"] in report.no_secret_smoke_commands
    assert [
        "uv",
        "run",
        "prism",
        "inspect",
        "examples/gcd/task.yaml",
    ] in report.no_secret_smoke_commands
    assert ["uv", "run", "prism", "dry-call", "--provider", "fake"] in (
        report.no_secret_smoke_commands
    )
    assert [
        "uv",
        "run",
        "prism",
        "doctor",
        "--output",
        "/tmp/prism-doctor.json",
    ] in report.no_secret_smoke_commands
    assert [
        "uv",
        "run",
        "prism",
        "run",
        "examples/fir_16tap/task.yaml",
        "--tool-flow",
        "fake",
        "--max-candidates",
        "1",
    ] in report.no_secret_smoke_commands
    for command_group in ("providers", "tools", "bench", "memory", "evolve"):
        assert ["uv", "run", "prism", command_group] in report.no_secret_smoke_commands


def test_repository_doctor_reports_research_claim_readiness_blockers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("PRISM_LOCAL_BASE_URL", raising=False)
    monkeypatch.delenv("PRISM_SYNTH_TARGET_LIBRARY", raising=False)

    report = repository_doctor_report()
    readiness = report.research_claim_readiness
    blockers = "\n".join(readiness.blockers)
    required_evidence = "\n".join(readiness.required_evidence)

    assert readiness.paper_claimable is False
    assert readiness.ready_to_collect_paper_evidence is False
    assert readiness.real_provider_ready is False
    assert readiness.benchmark_manifests_ready is True
    assert readiness.commercial_backend_configured is False
    assert readiness.workflow_ci_ready is False
    assert "OPENAI_API_KEY" in blockers
    assert "ANTHROPIC_API_KEY" in blockers
    assert "PRISM_LOCAL_BASE_URL" in blockers
    assert "PRISM_SYNTH_TARGET_LIBRARY" in blockers
    assert ".github/workflows/ci.yml" in blockers
    assert "claim_readiness.paper_claimable" in blockers
    assert "professor_seed" in required_evidence
    assert "direct/raw baseline" in required_evidence
    assert "generic-agent baselines" in required_evidence


def test_repository_doctor_redacts_commercial_library_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRISM_SYNTH_TARGET_LIBRARY", "/private/pdk/slow.db")

    report = repository_doctor_report()
    payload = report.model_dump_json()

    assert report.research_claim_readiness.commercial_backend_configured is True
    assert "/private/pdk/slow.db" not in payload


def test_repository_doctor_reports_redacted_support_context() -> None:
    report = repository_doctor_report()

    assert report.support_context.prism_version == __version__
    assert report.support_context.python_version
    assert report.support_context.platform_system
    assert report.support_context.platform_machine
    assert isinstance(report.support_context.uv_available, bool)
    assert isinstance(report.support_context.git_available, bool)
    assert report.support_context.git.is_worktree is True
    assert report.support_context.git.status in {"clean", "dirty"}
    assert report.support_context.git.commit is not None
    assert len(report.support_context.git.commit) == 40

    payload = report.model_dump_json()
    assert str(Path.cwd()) not in payload
    assert str(Path.home()) not in payload


def test_repository_doctor_support_context_handles_non_git_roots(tmp_path: Path) -> None:
    report = repository_doctor_report(tmp_path)

    assert report.support_context.git.is_worktree is False
    assert report.support_context.git.branch is None
    assert report.support_context.git.commit is None
    assert report.support_context.git.status == "unavailable"


def test_repository_doctor_run_smoke_records_harness_and_import_evidence(tmp_path: Path) -> None:
    report = repository_doctor_report(run_smoke=True, run_root=tmp_path)
    by_name = {check.name: check for check in report.smoke_checks}

    assert report.clone_smoke_ready is True
    assert report.smoke_summary == {"fail": 0, "pass": 8, "total": 8}
    assert set(by_name) == {
        "gcd_dry_run",
        "gcd_run_audit",
        "fir_fake_run",
        "fir_run_audit",
        "smoke_benchmark_audit",
        "benchmark_fetch_dry_run",
        "professor_seed_import",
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
    assert by_name["fir_fake_run"].status == "pass"
    assert "--tool-flow" in by_name["fir_fake_run"].command
    assert "fake" in by_name["fir_fake_run"].command
    assert str(tmp_path / "doctor-smoke" / "fir-run") in by_name["fir_fake_run"].command
    assert by_name["fir_fake_run"].details["verdict"] == "pass"
    assert Path(str(by_name["fir_fake_run"].details["report_path"])).exists()
    assert Path(str(by_name["fir_fake_run"].details["report_html_path"])).exists()
    assert by_name["fir_run_audit"].status == "pass"
    assert by_name["fir_run_audit"].details["audit_kind"] == "run"
    assert by_name["fir_run_audit"].details["artifact_hashes_checked"] >= 3
    assert by_name["fir_run_audit"].details["evidence_hashes_checked"] >= 3
    assert by_name["smoke_benchmark_audit"].status == "pass"
    assert "--run-root" in by_name["smoke_benchmark_audit"].command
    assert str(tmp_path / "doctor-smoke" / "bench-run") in by_name["smoke_benchmark_audit"].command
    assert "--max-repairs" in by_name["smoke_benchmark_audit"].command
    assert by_name["smoke_benchmark_audit"].details["audit_kind"] == "benchmark"
    assert by_name["smoke_benchmark_audit"].details["benchmark_rows"] == 1
    assert by_name["smoke_benchmark_audit"].details["nested_runs_checked"] == 1
    assert by_name["smoke_benchmark_audit"].details["work_orders"] > 0
    assert (
        by_name["smoke_benchmark_audit"].details["agent_contexts"]
        == (by_name["smoke_benchmark_audit"].details["work_orders"])
    )
    assert (
        by_name["smoke_benchmark_audit"].details["prompt_layout_readiness"]["ready"]
        == (by_name["smoke_benchmark_audit"].details["agent_contexts"])
    )
    assert by_name["benchmark_fetch_dry_run"].status == "pass"
    assert by_name["benchmark_fetch_dry_run"].command == [
        "uv",
        "run",
        "prism",
        "bench",
        "fetch",
        "benchmarks/sources.yaml",
        "--dest",
        str(tmp_path / "doctor-smoke" / "bench-fetch-dry-run"),
        "--dry-run",
    ]
    assert by_name["benchmark_fetch_dry_run"].details["dry_run"] is True
    assert by_name["benchmark_fetch_dry_run"].details["total_sources"] == 2
    assert by_name["benchmark_fetch_dry_run"].details["planned_sources"] == 2
    assert by_name["benchmark_fetch_dry_run"].details["failed_sources"] == 0
    assert by_name["professor_seed_import"].status == "pass"
    assert by_name["professor_seed_import"].details["total_cases"] == 8
    assert by_name["professor_seed_import"].details["ready_cases"] >= 3
    assert by_name["professor_seed_import"].details["pending_cases"] <= 5
    assert by_name["professor_seed_import"].details["invalid_cases"] == 0
    assert Path(str(by_name["professor_seed_import"].details["report_path"])).exists()
    assert Path(str(by_name["professor_seed_import"].details["report_html_path"])).exists()
    assert by_name["chstone_import"].status == "pass"
    assert by_name["chstone_import"].details["total_cases"] == 1
    assert Path(str(by_name["chstone_import"].details["report_path"])).exists()
    assert Path(str(by_name["chstone_import"].details["report_html_path"])).exists()


def test_repository_doctor_run_smoke_failure_affects_readiness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_smoke_checks(root_path: Path, run_root: Path) -> list[SmokeCheckIR]:
        return [
            SmokeCheckIR(
                name="gcd_dry_run",
                command=["uv", "run", "prism", "run", "examples/gcd/task.yaml"],
                status="fail",
                latency_ms=0,
                details={"error": "intentional smoke failure"},
            )
        ]

    monkeypatch.setattr("prism_rtl.doctor._run_smoke_checks", fake_smoke_checks)

    report = repository_doctor_report(run_smoke=True, run_root=tmp_path)

    assert report.clone_smoke_ready is False
    assert report.readiness == "smoke_failed"
    assert report.smoke_summary == {"fail": 1, "pass": 0, "total": 1}
