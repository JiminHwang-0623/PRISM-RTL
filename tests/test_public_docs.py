from __future__ import annotations

from pathlib import Path


def test_readme_explains_doctor_smoke_readiness_fields() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    expected_fragments = [
        "clone_smoke_ready",
        "smoke_summary",
        "readiness",
        "smoke_failed",
        "no_secret_smoke_commands",
        "professor_seed",
        "bench fetch",
        "fake evidence",
    ]

    for fragment in expected_fragments:
        assert fragment in readme


def test_korean_readme_explains_doctor_smoke_readiness_fields() -> None:
    readme = Path("README.ko.md").read_text(encoding="utf-8")

    expected_fragments = [
        "clone_smoke_ready",
        "smoke_summary",
        "readiness",
        "smoke_failed",
        "no_secret_smoke_commands",
        "professor_seed",
        "bench fetch",
        "fake evidence",
    ]

    for fragment in expected_fragments:
        assert fragment in readme


def test_public_readmes_include_package_build_gate() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        assert "uv build" in readme
        assert "uv pip install --python" in readme
        assert "prism-wheel-smoke" in readme
        assert "/prism --help" in readme
        assert "/prism doctor" in readme
        assert "uv run pytest tests/test_public_hygiene.py" in readme


def test_public_readmes_explain_audit_conflict_ledger() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        assert "state.json" in readme
        assert "conflicts" in readme
        assert "ConflictCardIR" in readme


def test_public_readmes_explain_archive_audit_rebase() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        assert "<run_id>/..." in readme
        assert "archive" in readme
        assert "copy" in readme
        assert "success-matrix row" in readme
        assert "run_id" in readme
        assert "baseline_result.json" in readme
        assert "model telemetry" in readme
        assert "telemetry.jsonl" in readme
        assert "relative" in readme
        assert "benchmark run" in readme
        assert "raw prompt" in readme
        assert "API key" in readme
        assert "likely secret" in readme
        assert "tool_evidence.json" in readme
        assert "raw-vs-PRISM" in readme


def test_public_readmes_explain_tool_evidence_fingerprints() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        assert "contract_hash" in readme
        assert "tool_config_hash" in readme
        assert "environment_fingerprint" in readme
        assert "replay metadata" in readme
        assert "raw tool path" in readme
        assert "non-replayable tool evidence" in readme


def test_public_readmes_explain_tool_doctor_redaction() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        assert "tools doctor" in readme
        assert "tool_path_sha256" in readme
        assert "raw binary path" in readme
        assert "synthesis library path" in readme


def test_public_readmes_explain_paper_claim_gate() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        assert "paper-claimable" in readme
        assert "backend gate" in readme
        assert "non-fake provider" in readme
        assert "Skipped evidence" in readme
        assert "verification success" in readme
        assert "evidence confidence" in readme
