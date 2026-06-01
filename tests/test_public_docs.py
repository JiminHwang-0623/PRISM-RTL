from __future__ import annotations

from pathlib import Path

from prism_rtl.doctor import NO_SECRET_QUALITY_COMMANDS


def test_env_example_documents_runtime_environment() -> None:
    env_example = Path(".env.example").read_text(encoding="utf-8")
    assignments = {
        line.split("=", 1)[0]: line.split("=", 1)[1]
        for line in env_example.splitlines()
        if line and not line.startswith("#") and "=" in line
    }

    expected = {
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "PRISM_OPENAI_MODEL",
        "PRISM_ANTHROPIC_MODEL",
        "PRISM_LOCAL_BASE_URL",
        "PRISM_LOCAL_API_KEY",
        "PRISM_LOCAL_MODEL",
        "PRISM_DEFAULT_PROVIDER",
        "PRISM_RUN_ROOT",
        "PRISM_MEMORY_DB",
        "PRISM_MEMORY_VERSION",
        "PRISM_SYNTH_TARGET_LIBRARY",
        "PRISM_SYNTH_LINK_LIBRARY",
        "PRISM_SYNTH_CLOCK_PERIOD_NS",
        "PRISM_MEMORY_COMPILER_COMMAND",
    }

    assert expected.issubset(assignments)
    assert assignments["PRISM_DEFAULT_PROVIDER"] == "fake"
    assert assignments["PRISM_LOCAL_BASE_URL"] == ""
    assert assignments["PRISM_LOCAL_MODEL"] == ""
    assert "Blank optional values are treated as unset" in env_example


def test_public_readmes_explain_env_example_and_memory_config() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        assert ".env.example" in readme
        assert "PRISM_DEFAULT_PROVIDER=fake" in readme
        assert "PRISM_MEMORY_DB" in readme
        assert "PRISM_MEMORY_VERSION" in readme
        assert "PRISM_MEMORY_COMPILER_COMMAND" in readme


def test_public_readmes_explain_uv_install_and_locked_sync() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        assert "https://docs.astral.sh/uv/getting-started/installation/" in readme
        assert "uv sync --locked --dev" in readme
        assert "uv.lock" in readme


def test_readme_explains_doctor_smoke_readiness_fields() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    expected_fragments = [
        "clone_smoke_ready",
        "LICENSE",
        "smoke_summary",
        "readiness",
        "smoke_failed",
        "no_secret_smoke_commands",
        "no_secret_quality_commands",
        "support_context",
        "research_claim_readiness",
        "--output",
        "doctor.json",
        "git commit",
        "Python/platform",
        "scoped command-group help",
        "audit --help",
        "professor_seed",
        "bench fetch",
        "fake evidence",
        "PRISM_SYNTH_TARGET_LIBRARY",
        "claim_readiness.paper_claimable",
        "quickstart",
        "fir_16tap",
    ]

    for fragment in expected_fragments:
        assert fragment in readme


def test_korean_readme_explains_doctor_smoke_readiness_fields() -> None:
    readme = Path("README.ko.md").read_text(encoding="utf-8")

    expected_fragments = [
        "clone_smoke_ready",
        "LICENSE",
        "smoke_summary",
        "readiness",
        "smoke_failed",
        "no_secret_smoke_commands",
        "no_secret_quality_commands",
        "support_context",
        "research_claim_readiness",
        "--output",
        "doctor.json",
        "git commit",
        "Python/platform",
        "scoped command-group help",
        "audit --help",
        "professor_seed",
        "bench fetch",
        "fake evidence",
        "PRISM_SYNTH_TARGET_LIBRARY",
        "claim_readiness.paper_claimable",
        "quickstart",
        "fir_16tap",
    ]

    for fragment in expected_fragments:
        assert fragment in readme


def test_public_readmes_include_package_build_gate() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        assert "uv run ruff format --check ." in readme
        assert "uv build" in readme
        assert "uv pip install --python" in readme
        assert "prism-wheel-smoke" in readme
        assert "/prism --help" in readme
        assert "/prism --version" in readme
        assert "/prism audit --help" in readme
        assert "/prism models" in readme
        assert "/prism inspect examples/gcd/task.yaml" in readme
        assert "/prism dry-call --provider fake" in readme
        assert "/prism providers" in readme
        assert "/prism tools" in readme
        assert "/prism bench" in readme
        assert "/prism memory" in readme
        assert "/prism evolve" in readme
        assert "/prism doctor" in readme
        assert "/prism doctor --run-smoke" in readme
        assert "/tmp/prism-wheel-doctor.json" in readme
        assert "uv run pytest tests/test_public_hygiene.py" in readme


def test_public_readmes_mirror_doctor_quality_gate_commands() -> None:
    for path in (Path("README.md"), Path("README.ko.md")):
        readme = path.read_text(encoding="utf-8")
        for command in NO_SECRET_QUALITY_COMMANDS:
            assert command in readme


def test_public_readmes_scope_no_secret_smoke_without_implying_offline_install() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")
    korean_readme = Path("README.ko.md").read_text(encoding="utf-8")

    assert "without API keys, external benchmark checkouts" in readme
    assert "without API keys, network fetches" not in readme
    assert "API key, external benchmark checkout" in korean_readme
    assert "API key, network fetch" not in korean_readme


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
        assert "claim_readiness" in readme
        assert "--require-paper-claimable" in readme
        assert "recomputed claim readiness" in readme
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
