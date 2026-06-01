from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from prism_rtl import __version__
from prism_rtl.cli import main
from prism_rtl.datasets.splits import split_benchmark_manifest


def test_cli_help_builds_all_nested_parsers(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    captured = capsys.readouterr()
    assert exc.value.code == 0
    assert "PRISM-RTL program-to-RTL harness" in captured.out


def test_cli_version_matches_package_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    captured = capsys.readouterr()

    assert exc.value.code == 0
    assert captured.out.strip() == f"prism {__version__}"


@pytest.mark.parametrize(
    ("argv", "snippet"),
    [
        (["providers"], "Provider utilities"),
        (["tools"], "Tool-flow utilities"),
        (["bench"], "Benchmark utilities"),
        (["memory"], "Memory utilities"),
        (["evolve"], "Governed harness-evolution utilities"),
    ],
)
def test_cli_command_groups_print_scoped_help(
    argv: list[str], snippet: str, capsys: pytest.CaptureFixture[str]
) -> None:
    result = main(argv)
    captured = capsys.readouterr()

    assert result == 0
    assert snippet in captured.out
    assert "PRISM-RTL program-to-RTL harness" not in captured.out


def test_cli_models_reports_provider_alias_and_role_override_hints(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = main(["models"])

    payload = json.loads(capsys.readouterr().out)

    assert result == 0
    assert payload["providers"]["openai"]["aliases"] == ["chatgpt"]
    assert payload["providers"]["anthropic"]["aliases"] == ["claude"]
    assert "local-llm" in payload["providers"]["local"]["aliases"]
    assert payload["providers"]["local"]["first_experiment_track"] is False
    assert payload["first_experiment_tracks"] == [
        "codex",
        "claude-code",
        "prism-openai",
        "prism-anthropic",
    ]
    assert payload["generic_agent_baselines"]["default"] == ["codex", "claude-code"]
    assert payload["generic_agent_baselines"]["selection_env"] == "PRISM_GENERIC_AGENT_BASELINES"
    assert payload["generic_agent_baselines"]["codex_command_env"] == (
        "PRISM_CODEX_BASELINE_COMMAND"
    )
    assert payload["generic_agent_baselines"]["claude_code_command_env"] == (
        "PRISM_CLAUDE_CODE_BASELINE_COMMAND"
    )
    assert payload["usage_tracking"]["run_artifact"] == "usage_summary.json"
    assert payload["prism_ablations"]["default"] == [
        "prism-without-plan",
        "prism-without-repair",
    ]
    assert payload["prism_ablations"]["selection_env"] == "PRISM_ABLATIONS"
    assert payload["prism_ablations"]["disable"] == "--ablation none"
    assert payload["role_overrides"]["provider_env"] == "PRISM_ROLE_PROVIDERS"
    assert payload["role_overrides"]["cli_provider"] == "--role-provider role=provider"


def test_cli_bench_preflight_reports_first_experiment_axes_and_excludes_local(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "PRISM_CODEX_BASELINE_COMMAND",
        "PRISM_CLAUDE_CODE_BASELINE_COMMAND",
        "PRISM_GENERIC_AGENT_BASELINES",
        "PRISM_SYNTH_TARGET_LIBRARY",
        "PRISM_PRICE_TABLE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PRISM_LOCAL_BASE_URL", "http://127.0.0.1:9999/v1")

    result = main(["bench", "preflight", "benchmarks/manifests/professor_seed.yaml"])

    captured = capsys.readouterr().out
    payload = json.loads(captured)
    axes = {axis["axis"]: axis for axis in payload["first_experiment_axes"]}
    blockers = "\n".join(payload["blockers"])

    assert result == 1
    assert set(axes) == {"codex", "claude-code", "prism-openai", "prism-anthropic"}
    assert [track["track"] for track in payload["excluded_tracks"]] == ["prism-local"]
    assert "127.0.0.1" not in captured
    assert "PRISM_LOCAL_BASE_URL" not in captured
    assert axes["codex"]["ready"] is False
    assert axes["claude-code"]["ready"] is False
    assert axes["prism-openai"]["ready"] is False
    assert axes["prism-anthropic"]["ready"] is False
    assert payload["benchmark"]["manifest_id"] == "professor_seed"
    assert payload["benchmark"]["machsuite_aes_task_path"] == (
        "benchmarks/tasks/machsuite/aes/aes/task.yaml"
    )
    assert payload["benchmark"]["machsuite_aes_input"]["ready"] is True
    assert "codex.command" in blockers
    assert "claude-code.command" in blockers
    assert "prism-openai.api_key" in blockers
    assert "prism-anthropic.api_key" in blockers
    assert "tool_flow.paper_flow" in blockers


def test_cli_bench_preflight_can_pass_when_first_experiment_axes_are_configured(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest_path = _write_ready_preflight_manifest(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-anthropic-token")
    monkeypatch.setenv("PRISM_OPENAI_MODEL", "gpt-paper-test")
    monkeypatch.setenv("PRISM_ANTHROPIC_MODEL", "claude-paper-test")
    monkeypatch.setenv(
        "PRISM_CODEX_BASELINE_COMMAND",
        "codex exec --input {prompt_path} --token fake-baseline-token",
    )
    monkeypatch.setenv(
        "PRISM_CLAUDE_CODE_BASELINE_COMMAND",
        "claude -p {prompt_path} --token fake-baseline-token",
    )
    monkeypatch.setenv("PRISM_LOCAL_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setattr(
        "prism_rtl.experiments.preflight.shutil.which",
        lambda tool: f"/eda/{tool}",
    )

    result = main(
        [
            "bench",
            "preflight",
            manifest_path.as_posix(),
            "--tool-flow",
            "commercial",
            "--synthesis-target-library",
            "/pdk/slow.db",
        ]
    )

    captured = capsys.readouterr().out
    payload = json.loads(captured)

    assert result == 0
    assert payload["ready"] is True
    assert payload["blockers"] == []
    assert "fake-openai-token" not in captured
    assert "fake-anthropic-token" not in captured
    assert "fake-baseline-token" not in captured
    assert "127.0.0.1" not in captured
    assert "/pdk/slow.db" not in captured
    assert all(axis["ready"] for axis in payload["first_experiment_axes"])
    assert payload["benchmark"]["machsuite_aes_input"]["ready"] is True
    assert payload["tool_flow"]["requested_tool_flow"] == "commercial"
    memory_compiler_check = {check["check_id"]: check for check in payload["tool_flow"]["checks"]}[
        "tool_flow.commercial.memory_compiler"
    ]
    assert memory_compiler_check["status"] == "optional"
    assert memory_compiler_check["required"] is False
    assert memory_compiler_check["details"]["env"] == "PRISM_MEMORY_COMPILER_COMMAND"


def test_cli_bench_preflight_can_run_fake_harness_rehearsal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest_path = _write_ready_preflight_manifest(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-anthropic-token")
    monkeypatch.setenv(
        "PRISM_CODEX_BASELINE_COMMAND",
        "codex exec --input {prompt_path} --token fake-baseline-token",
    )
    monkeypatch.setenv(
        "PRISM_CLAUDE_CODE_BASELINE_COMMAND",
        "claude -p {prompt_path} --token fake-baseline-token",
    )
    monkeypatch.setattr(
        "prism_rtl.experiments.preflight.shutil.which",
        lambda tool: f"/eda/{tool}",
    )

    result = main(
        [
            "bench",
            "preflight",
            manifest_path.as_posix(),
            "--tool-flow",
            "commercial",
            "--synthesis-target-library",
            "/pdk/slow.db",
            "--run-rehearsal",
            "--rehearsal-root",
            (tmp_path / "rehearsal").as_posix(),
        ]
    )

    captured = capsys.readouterr().out
    payload = json.loads(captured)
    rehearsal = payload["harness_rehearsal"]

    assert result == 0
    assert payload["ready"] is True
    assert rehearsal["enabled"] is True
    assert rehearsal["audit_ok"] is True
    assert rehearsal["nested_runs_checked"] == 1
    assert rehearsal["candidates"] > 0
    assert rehearsal["evidence_items"] > 0
    assert rehearsal["max_gate"] != "none"
    assert rehearsal["work_orders"] > 0
    assert rehearsal["agent_contexts"] == rehearsal["work_orders"]
    assert rehearsal["prompt_layout_readiness"]["ready"] == rehearsal["agent_contexts"]
    assert Path(rehearsal["run_dir"]).exists()
    assert all(check["status"] == "ready" for check in rehearsal["checks"])
    stage_evidence = {check["check_id"]: check for check in rehearsal["checks"]}[
        "harness_rehearsal.stage_evidence"
    ]
    assert stage_evidence["details"]["candidates"] == rehearsal["candidates"]
    assert stage_evidence["details"]["evidence_items"] == rehearsal["evidence_items"]
    assert stage_evidence["details"]["max_gate"] == rehearsal["max_gate"]
    assert "fake-openai-token" not in captured
    assert "fake-anthropic-token" not in captured
    assert "fake-baseline-token" not in captured
    assert "/pdk/slow.db" not in captured


@pytest.mark.parametrize(
    "argv",
    [
        ["inspect", "--help"],
        ["run", "--help"],
        ["audit", "--help"],
        ["doctor", "--help"],
        ["models", "--help"],
        ["providers", "--help"],
        ["providers", "doctor", "--help"],
        ["dry-call", "--help"],
        ["tools", "--help"],
        ["tools", "doctor", "--help"],
        ["tools", "probe", "--help"],
        ["bench", "--help"],
        ["bench", "fetch", "--help"],
        ["bench", "import", "--help"],
        ["bench", "split", "--help"],
        ["bench", "run", "--help"],
        ["bench", "preflight", "--help"],
        ["bench", "compare", "--help"],
        ["bench", "report", "--help"],
        ["memory", "--help"],
        ["memory", "list", "--help"],
        ["evolve", "--help"],
        ["evolve", "propose", "--help"],
        ["evolve", "eval", "--help"],
    ],
)
def test_cli_nested_help_paths_build(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(argv)
    captured = capsys.readouterr()

    assert exc.value.code == 0
    assert "usage:" in captured.out


def test_cli_doctor_reports_clone_readiness_without_leaking_config_values(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-anthropic-token")
    monkeypatch.setenv("PRISM_LOCAL_BASE_URL", "http://127.0.0.1:8000/v1")
    monkeypatch.delenv("PRISM_SYNTH_TARGET_LIBRARY", raising=False)

    result = main(["doctor"])

    captured = capsys.readouterr().out
    payload = json.loads(captured)
    required_paths = {row["path"]: row for row in payload["required_paths"]}

    assert result == 0
    assert "fake-openai-token" not in captured
    assert "fake-anthropic-token" not in captured
    assert "127.0.0.1" not in captured
    assert payload["readiness"] == "ready"
    assert payload["clone_smoke_ready"] is True
    assert payload["support_context"]["prism_version"] == __version__
    assert payload["support_context"]["git"]["is_worktree"] is True
    assert "commit" in payload["support_context"]["git"]
    assert str(Path.cwd()) not in captured
    assert payload["required_path_summary"]["missing"] == 0
    assert required_paths["LICENSE"]["present"] is True
    assert required_paths["docs/ci/github-actions.yml"]["present"] is True
    assert payload["research_claim_readiness"]["paper_claimable"] is False
    assert payload["research_claim_readiness"]["ready_to_collect_paper_evidence"] is False
    assert payload["research_claim_readiness"]["real_provider_ready"] is True
    assert payload["research_claim_readiness"]["benchmark_manifests_ready"] is True
    assert payload["research_claim_readiness"]["commercial_backend_configured"] is False
    assert payload["research_claim_readiness"]["workflow_ci_ready"] is False
    assert any(
        "PRISM_SYNTH_TARGET_LIBRARY" in blocker
        for blocker in payload["research_claim_readiness"]["blockers"]
    )
    assert any(
        "claim_readiness.paper_claimable" in blocker
        for blocker in payload["research_claim_readiness"]["blockers"]
    )
    assert payload["tool_smoke"]["readiness"] == "ready"
    assert ["uv", "run", "prism", "doctor"] in payload["no_secret_smoke_commands"]
    assert ["uv", "run", "prism", "--version"] in payload["no_secret_smoke_commands"]
    assert ["uv", "run", "prism", "audit", "--help"] in payload["no_secret_smoke_commands"]
    assert ["uv", "run", "prism", "models"] in payload["no_secret_smoke_commands"]
    assert [
        "uv",
        "run",
        "prism",
        "inspect",
        "examples/gcd/task.yaml",
    ] in payload["no_secret_smoke_commands"]
    assert ["uv", "run", "prism", "dry-call", "--provider", "fake"] in (
        payload["no_secret_smoke_commands"]
    )
    assert [
        "uv",
        "run",
        "prism",
        "doctor",
        "--output",
        "/tmp/prism-doctor.json",
    ] in payload["no_secret_smoke_commands"]
    for command_group in ("providers", "tools", "bench", "memory", "evolve"):
        assert ["uv", "run", "prism", command_group] in payload["no_secret_smoke_commands"]
    assert "uv run ruff format --check ." in payload["no_secret_quality_commands"]
    assert "uv run pytest tests/test_public_hygiene.py" in payload["no_secret_quality_commands"]
    assert "uv build" in payload["no_secret_quality_commands"]
    assert (
        'uv pip install --python /tmp/prism-wheel-smoke/bin/python "$WHEEL"'
        in payload["no_secret_quality_commands"]
    )
    assert "/tmp/prism-wheel-smoke/bin/prism --version" in payload["no_secret_quality_commands"]
    assert "/tmp/prism-wheel-smoke/bin/prism audit --help" in payload["no_secret_quality_commands"]
    assert "/tmp/prism-wheel-smoke/bin/prism models" in payload["no_secret_quality_commands"]
    assert (
        "/tmp/prism-wheel-smoke/bin/prism inspect examples/gcd/task.yaml"
        in payload["no_secret_quality_commands"]
    )
    assert (
        "/tmp/prism-wheel-smoke/bin/prism dry-call --provider fake"
        in payload["no_secret_quality_commands"]
    )
    for command_group in ("providers", "tools", "bench", "memory", "evolve"):
        assert (
            f"/tmp/prism-wheel-smoke/bin/prism {command_group}"
            in payload["no_secret_quality_commands"]
        )
    assert "/tmp/prism-wheel-smoke/bin/prism doctor" in payload["no_secret_quality_commands"]
    assert (
        "/tmp/prism-wheel-smoke/bin/prism doctor --run-smoke "
        "--run-root /tmp/prism-wheel-doctor-smoke "
        "--output /tmp/prism-wheel-doctor.json"
    ) in payload["no_secret_quality_commands"]
    assert [
        "uv",
        "run",
        "prism",
        "doctor",
        "--run-smoke",
        "--run-root",
        "/tmp/prism-doctor-smoke",
    ] in payload["no_secret_smoke_commands"]
    assert [
        "uv",
        "run",
        "prism",
        "bench",
        "fetch",
        "benchmarks/sources.yaml",
        "--dest",
        "/tmp/prism-benchmarks-external",
        "--dry-run",
    ] in payload["no_secret_smoke_commands"]
    assert [
        "uv",
        "run",
        "prism",
        "tools",
        "doctor",
        "--open",
    ] in payload["no_secret_smoke_commands"]
    assert [
        "uv",
        "run",
        "prism",
        "tools",
        "doctor",
        "--commercial",
    ] in payload["no_secret_smoke_commands"]
    assert [
        "uv",
        "run",
        "prism",
        "bench",
        "import",
        "benchmarks/manifests/professor_seed.yaml",
        "--run-root",
        "/tmp/prism-runs",
    ] in payload["no_secret_smoke_commands"]
    assert [
        "uv",
        "run",
        "prism",
        "run",
        "examples/gcd/task.yaml",
        "--dry-run",
        "--max-candidates",
        "1",
    ] in payload["no_secret_smoke_commands"]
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
    ] in payload["no_secret_smoke_commands"]


def test_cli_doctor_can_write_shareable_output_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output_path = tmp_path / "support" / "doctor.json"

    result = main(["doctor", "--output", output_path.as_posix()])

    captured = capsys.readouterr().out
    stdout_payload = json.loads(captured)
    file_payload = json.loads(output_path.read_text(encoding="utf-8"))

    assert result == 0
    assert stdout_payload == file_payload
    assert file_payload["clone_smoke_ready"] is True
    assert "support_context" in file_payload
    assert str(Path.cwd()) not in output_path.read_text(encoding="utf-8")


def test_cli_doctor_run_smoke_records_evidence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = main(["doctor", "--run-smoke", "--run-root", tmp_path.as_posix()])

    payload = json.loads(capsys.readouterr().out)
    by_name = {check["name"]: check for check in payload["smoke_checks"]}

    assert result == 0
    assert payload["clone_smoke_ready"] is True
    assert payload["readiness"] == "ready"
    assert payload["smoke_summary"] == {"fail": 0, "pass": 8, "total": 8}
    assert by_name["gcd_dry_run"]["status"] == "pass"
    assert "--run-root" in by_name["gcd_dry_run"]["command"]
    assert str(tmp_path / "doctor-smoke" / "gcd-run") in by_name["gcd_dry_run"]["command"]
    assert by_name["gcd_dry_run"]["details"]["verdict"] == "pass"
    assert by_name["gcd_run_audit"]["status"] == "pass"
    assert by_name["gcd_run_audit"]["details"]["audit_kind"] == "run"
    assert by_name["fir_fake_run"]["status"] == "pass"
    assert "--tool-flow" in by_name["fir_fake_run"]["command"]
    assert str(tmp_path / "doctor-smoke" / "fir-run") in by_name["fir_fake_run"]["command"]
    assert by_name["fir_fake_run"]["details"]["verdict"] == "pass"
    assert by_name["fir_run_audit"]["status"] == "pass"
    assert by_name["fir_run_audit"]["details"]["audit_kind"] == "run"
    assert by_name["smoke_benchmark_audit"]["status"] == "pass"
    assert "--run-root" in by_name["smoke_benchmark_audit"]["command"]
    assert (
        str(tmp_path / "doctor-smoke" / "bench-run") in by_name["smoke_benchmark_audit"]["command"]
    )
    assert by_name["smoke_benchmark_audit"]["details"]["audit_kind"] == "benchmark"
    assert by_name["benchmark_fetch_dry_run"]["status"] == "pass"
    assert by_name["benchmark_fetch_dry_run"]["details"]["dry_run"] is True
    assert by_name["benchmark_fetch_dry_run"]["details"]["planned_sources"] == 2
    assert by_name["benchmark_fetch_dry_run"]["details"]["failed_sources"] == 0
    assert by_name["professor_seed_import"]["status"] == "pass"
    assert by_name["professor_seed_import"]["details"]["total_cases"] == 8
    assert by_name["professor_seed_import"]["details"]["ready_cases"] >= 3
    assert by_name["professor_seed_import"]["details"]["pending_cases"] <= 5
    assert by_name["professor_seed_import"]["details"]["invalid_cases"] == 0
    assert Path(by_name["professor_seed_import"]["details"]["report_html_path"]).exists()
    assert by_name["chstone_import"]["status"] == "pass"
    assert by_name["chstone_import"]["details"]["total_cases"] == 1
    assert Path(by_name["chstone_import"]["details"]["report_html_path"]).exists()


def test_cli_bench_fetch_dry_run(capsys: pytest.CaptureFixture[str]) -> None:
    result = main(
        [
            "bench",
            "fetch",
            "benchmarks/sources.yaml",
            "--dest",
            "benchmarks/external",
            "--dry-run",
        ]
    )

    captured = capsys.readouterr()
    assert result == 0
    assert "machsuite" in captured.out


def test_cli_bench_fetch_clones_local_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source_repo = _make_source_repo(tmp_path)
    sources_path = tmp_path / "sources.yaml"
    sources_path.write_text(
        "\n".join(
            [
                "clone_root: external",
                "sources:",
                "  toybench:",
                f"    url: {source_repo.as_posix()}",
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

    result = main(
        [
            "bench",
            "fetch",
            sources_path.as_posix(),
            "--dest",
            (tmp_path / "external").as_posix(),
            "--lock",
            (tmp_path / "lock.yaml").as_posix(),
            "--write-lock",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert result == 0
    assert Path(payload["lock_written_path"]).exists()
    assert payload["summary"]["cloned_sources"] == 1
    assert payload["operations"][0]["status"] == "cloned"
    assert Path(payload["operations"][0]["dest"], "kernels", "toy", "kernel.c").exists()


def test_cli_bench_import_writes_metadata_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sources_path = _write_sources_with_clone_root(tmp_path, tmp_path / "missing-external")
    result = main(
        [
            "bench",
            "import",
            "benchmarks/manifests/professor_seed.yaml",
            "--sources",
            sources_path.as_posix(),
            "--lock",
            "benchmarks/lock.yaml",
            "--run-root",
            str(tmp_path),
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["manifest_id"] == "professor_seed"
    assert payload["summary"]["ready_cases"] == 3
    assert payload["summary"]["pending_cases"] == 5
    assert Path(payload["import_manifest_path"]).exists()
    assert Path(payload["report_path"]).exists()
    assert Path(payload["report_html_path"]).exists()


def test_cli_bench_split_writes_split_manifest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = main(
        [
            "bench",
            "split",
            "benchmarks/manifests/professor_seed.yaml",
            "--sources",
            "benchmarks/sources.yaml",
            "--lock",
            "benchmarks/lock.yaml",
            "--run-root",
            str(tmp_path),
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["manifest_id"] == "professor_seed"
    assert payload["summary"]["train_cases"] == 5
    assert payload["summary"]["validation_cases"] == 2
    assert payload["summary"]["holdout_cases"] == 1
    assert Path(payload["split_manifest_path"]).exists()
    assert Path(payload["report_path"]).exists()
    assert Path(payload["report_html_path"]).exists()


def test_cli_bench_run_writes_matrix(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["manifest_id"] == "smoke"
    assert payload["rows"][0]["prism_result"]["status"] == "weak_success"
    assert payload["claim_readiness"]["paper_claimable"] is False


def test_cli_bench_run_accepts_split_filter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    split_run = split_benchmark_manifest(
        "benchmarks/manifests/professor_seed.yaml",
        sources_path="benchmarks/sources.yaml",
        lock_path="benchmarks/lock.yaml",
        run_root=tmp_path / "splits",
    )

    result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/professor_seed.yaml",
            "--split-manifest",
            split_run.split_manifest_path,
            "--split",
            "holdout",
            "--dry-run",
            "--run-root",
            str(tmp_path / "runs"),
            "--max-candidates",
            "1",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["manifest_id"] == "professor_seed"
    assert payload["selected_split"] == "holdout"
    assert payload["attempted_cases"] == 0
    assert payload["skipped_cases"] == 1
    assert payload["rows"][0]["case_id"] == "machsuite/gemm/blocked"
    assert payload["rows"][0]["prism_result"]["status"] == "not_attempted"


def test_cli_run_accepts_timeout_seconds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
            "--timeout-seconds",
            "7",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    episode = json.loads(Path(payload["run_dir"], "episode.json").read_text(encoding="utf-8"))

    assert result == 0
    assert episode["candidates"][0]["evidence"][0]["timeout_seconds"] == 7


def test_cli_run_accepts_synthesis_options(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
            "--synthesis-target-library",
            "/pdk/slow.db",
            "--synthesis-link-library",
            "/pdk/slow.db /pdk/io.db",
            "--synthesis-clock-period-ns",
            "3.2",
        ]
    )

    payload = json.loads(capsys.readouterr().out)

    assert result == 0
    assert Path(payload["run_dir"], "episode.json").exists()


def test_cli_audit_run_directory_checks_archived_hashes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path / "runs"),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    original_run_dir = Path(run_payload["run_dir"])
    archived_run_dir = tmp_path / "archive" / original_run_dir.name
    shutil.copytree(original_run_dir, archived_run_dir)
    shutil.rmtree(original_run_dir)

    audit_result = main(["audit", archived_run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 0
    assert audit_payload["ok"] is True
    assert audit_payload["run_id"] == run_payload["run_id"]
    assert audit_payload["candidates"] == 1
    assert audit_payload["evidence_items"] == 4
    assert audit_payload["max_gate"] == "sim_gold"
    assert audit_payload["conflicts"] == 0
    assert audit_payload["artifact_hashes_checked"] >= 3
    assert audit_payload["evidence_hashes_checked"] >= 3
    assert audit_payload["paper_claimable_evidence"] == 0
    assert {check["status"] for check in audit_payload["required_files"]} == {"ok"}


def test_cli_audit_archive_prefers_archived_files_when_original_exists(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path / "runs"),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    original_run_dir = Path(run_payload["run_dir"])
    archived_run_dir = tmp_path / "archive" / original_run_dir.name
    shutil.copytree(original_run_dir, archived_run_dir)

    artifacts = json.loads((archived_run_dir / "artifacts.json").read_text(encoding="utf-8"))
    recorded_rtl_path = Path(
        next(
            entry["path"]
            for artifact in artifacts["artifacts"]
            for entry in artifact.get("files", [])
            if entry.get("kind") == "rtl"
        )
    )
    archived_rtl_path = _archived_path_for_recorded_path(
        recorded_rtl_path, archived_run_dir, original_run_dir.name
    )
    archived_rtl_path.write_text(
        archived_rtl_path.read_text(encoding="utf-8") + "\n// archived tamper\n",
        encoding="utf-8",
    )

    audit_result = main(["audit", archived_run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert any("hash mismatch" in blocker for blocker in audit_payload["blockers"])
    assert any(
        check["resolved_path"] == archived_rtl_path.as_posix()
        and check["status"] == "hash_mismatch"
        for check in audit_payload["artifact_checks"]
    )


def test_cli_audit_run_directory_checks_run_package_manifest_hashes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    package_path = run_dir / "run_package_manifest.json"
    package = json.loads(package_path.read_text(encoding="utf-8"))
    package["artifact_hashes"]["report.md"] = "0" * 64
    package_path.write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert any(
        "run package artifact hash mismatch" in blocker for blocker in audit_payload["blockers"]
    )


def test_cli_audit_run_directory_validates_run_package_manifest_traceability(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    package_path = run_dir / "run_package_manifest.json"
    package = json.loads(package_path.read_text(encoding="utf-8"))
    package["microarchitecture_candidate_ids"] = []
    package["evidence_by_gate"] = {}
    package["evidence_statuses"] = {}
    package["evidence_tool_flows"] = []
    package["max_gate"] = "none"
    package_path.write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    blockers = "\n".join(audit_payload["blockers"])
    assert "microarchitecture candidate IDs mismatch" in blockers
    assert "evidence gate summary mismatch" in blockers
    assert "evidence status summary mismatch" in blockers
    assert "evidence tool flow summary mismatch" in blockers
    assert "max evidence gate mismatch" in blockers


def test_cli_audit_run_directory_validates_work_order_completion_and_contexts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    work_orders_path = run_dir / "work_orders.json"
    contexts_path = run_dir / "work_order_agent_contexts.json"
    work_orders = json.loads(work_orders_path.read_text(encoding="utf-8"))
    contexts = json.loads(contexts_path.read_text(encoding="utf-8"))
    first_work_order_id = work_orders["work_orders"][0]["work_order_id"]
    work_orders["active_work_orders"] = [first_work_order_id]
    work_orders["completed_work_orders"] = []
    contexts["contexts"] = contexts["contexts"][:-1]
    work_orders_path.write_text(json.dumps(work_orders), encoding="utf-8")
    contexts_path.write_text(json.dumps(contexts), encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert audit_payload["work_orders"] == len(work_orders["work_orders"])
    assert audit_payload["active_work_orders"] == 1
    assert audit_payload["completed_work_orders"] == 0
    assert audit_payload["agent_contexts"] == len(contexts["contexts"])
    assert any("active work orders" in blocker for blocker in audit_payload["blockers"])
    assert any(
        "missing completed_work_orders entries" in blocker for blocker in audit_payload["blockers"]
    )
    assert any(
        "missing contexts for work orders" in blocker for blocker in audit_payload["blockers"]
    )


def test_cli_audit_run_directory_rejects_blocked_work_order_prompt_layout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    contexts_path = run_dir / "work_order_agent_contexts.json"
    contexts = json.loads(contexts_path.read_text(encoding="utf-8"))
    contexts["contexts"][0]["layout_audit"]["readiness"] = "blocked"
    contexts["contexts"][0]["layout_audit"]["cache_friendly"] = False
    contexts["contexts"][0]["layout_audit"]["blockers"] = ["stable_prefix is empty"]
    contexts["contexts"][0]["omitted_allowed_tools"] = ["missing_tool"]
    contexts_path.write_text(json.dumps(contexts), encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert audit_payload["prompt_layout_readiness"]["blocked"] == 1
    assert any("prompt layout is blocked" in blocker for blocker in audit_payload["blockers"])
    assert any("allowed tools omitted" in blocker for blocker in audit_payload["blockers"])


def test_cli_audit_run_directory_validates_state_schema(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    state_payload = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    state_payload["unexpected_private_note"] = "audit should reject unmodeled state"
    (run_dir / "state.json").write_text(json.dumps(state_payload), encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert any("state.json" in error for error in audit_payload["schema_errors"])


def test_cli_audit_run_directory_validates_telemetry_jsonl(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    likely_secret = "sk-" + "live-" + ("a" * 20)
    (run_dir / "telemetry.jsonl").write_text(
        '{"event":"model_call","payload":{"provider":"fake"}}\n'
        '{"event":"leak","payload":{"raw_prompt":"secret design prompt"}}\n'
        f'{{"event":"leak","payload":{{"model":"{likely_secret}"}}}}\n',
        encoding="utf-8",
    )

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert audit_payload["telemetry_events"] == 3
    assert any("forbidden telemetry key" in blocker for blocker in audit_payload["blockers"])
    assert any("likely secret value" in blocker for blocker in audit_payload["blockers"])


def test_cli_audit_run_directory_rejects_invalid_telemetry_jsonl(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    (run_dir / "telemetry.jsonl").write_text('{"event":"run_started"}\nnot-json\n')

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert any("telemetry.jsonl line 2" in error for error in audit_payload["schema_errors"])


def test_cli_audit_run_directory_reports_hash_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    artifacts = json.loads((run_dir / "artifacts.json").read_text(encoding="utf-8"))
    rtl_path = Path(
        next(
            entry["path"]
            for artifact in artifacts["artifacts"]
            for entry in artifact.get("files", [])
            if entry.get("kind") == "rtl"
        )
    )
    rtl_path.write_text(rtl_path.read_text(encoding="utf-8") + "\n// tampered\n", encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert any("hash mismatch" in blocker for blocker in audit_payload["blockers"])
    assert any(
        check["status"] == "hash_mismatch" and check["kind"] == "artifact"
        for check in audit_payload["artifact_checks"]
    )
    assert any(
        check["status"] == "hash_mismatch" and check["kind"] == "evidence_input"
        for check in audit_payload["evidence_checks"]
    )


def test_cli_audit_run_directory_reports_contract_hash_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    episode_payload = json.loads((run_dir / "episode.json").read_text(encoding="utf-8"))
    episode_payload["candidates"][0]["evidence"][0]["contract_hash"] = "tampered-contract"
    (run_dir / "episode.json").write_text(json.dumps(episode_payload), encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert any("contract hash mismatch" in blocker for blocker in audit_payload["blockers"])


def test_cli_audit_run_directory_reports_missing_state_contract_hash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    state_payload = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    state_payload["contract_hash"] = ""
    (run_dir / "state.json").write_text(json.dumps(state_payload), encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert any("state.json contract_hash" in blocker for blocker in audit_payload["blockers"])


def test_cli_audit_run_directory_reports_missing_evidence_replay_metadata(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    episode_payload = json.loads((run_dir / "episode.json").read_text(encoding="utf-8"))
    episode_payload["candidates"][0]["evidence"][0]["tool_config_hash"] = ""
    episode_payload["candidates"][0]["evidence"][0]["environment_fingerprint"] = {}
    (run_dir / "episode.json").write_text(json.dumps(episode_payload), encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert any("missing tool_config_hash" in blocker for blocker in audit_payload["blockers"])
    assert any(
        "missing environment_fingerprint" in blocker for blocker in audit_payload["blockers"]
    )


def test_cli_audit_run_directory_rejects_raw_tool_path_fingerprint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_result = main(
        [
            "run",
            "examples/gcd/task.yaml",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    run_payload = json.loads(capsys.readouterr().out)
    run_dir = Path(run_payload["run_dir"])
    episode_payload = json.loads((run_dir / "episode.json").read_text(encoding="utf-8"))
    episode_payload["candidates"][0]["evidence"][0]["environment_fingerprint"]["tool_path"] = (
        "/private/tool/path"
    )
    (run_dir / "episode.json").write_text(json.dumps(episode_payload), encoding="utf-8")

    audit_result = main(["audit", run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert run_result == 0
    assert audit_result == 1
    assert audit_payload["ok"] is False
    assert any("raw tool path" in blocker for blocker in audit_payload["blockers"])


def test_cli_audit_benchmark_directory_checks_matrix_links(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench_result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--provider",
            "fake",
            "--tool-flow",
            "fake",
            "--run-root",
            str(tmp_path / "bench"),
            "--max-candidates",
            "1",
        ]
    )
    bench_payload = json.loads(capsys.readouterr().out)
    original_run_dir = Path(bench_payload["run_dir"])
    archived_run_dir = tmp_path / "archive" / original_run_dir.name
    shutil.copytree(original_run_dir, archived_run_dir)
    shutil.rmtree(original_run_dir)

    audit_result = main(["audit", archived_run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert bench_result == 0
    assert audit_result == 0
    assert audit_payload["audit_kind"] == "benchmark"
    assert audit_payload["ok"] is True
    assert audit_payload["run_id"] == bench_payload["run_id"]
    assert audit_payload["benchmark_rows"] == 1
    assert audit_payload["linked_reports_checked"] >= 2
    assert audit_payload["nested_runs_checked"] == 1
    assert audit_payload["artifact_hashes_checked"] >= 3
    assert audit_payload["evidence_hashes_checked"] >= 3
    assert audit_payload["claim_readiness"]["paper_claimable"] is False
    assert audit_payload["claim_readiness"]["weak_success_cases"] == 1
    assert any(
        "PRISM reached sim_gold" in blocker
        for blocker in audit_payload["claim_readiness"]["blockers"]
    )


def test_cli_audit_benchmark_directory_can_require_paper_claimable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench_result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--provider",
            "fake",
            "--tool-flow",
            "fake",
            "--run-root",
            str(tmp_path / "bench"),
            "--max-candidates",
            "1",
        ]
    )
    bench_payload = json.loads(capsys.readouterr().out)

    audit_result = main(["audit", bench_payload["run_dir"], "--require-paper-claimable"])
    audit_payload = json.loads(capsys.readouterr().out)

    assert bench_result == 0
    assert audit_result == 1
    assert audit_payload["audit_kind"] == "benchmark"
    assert audit_payload["ok"] is True
    assert audit_payload["claim_readiness"]["paper_claimable"] is False
    assert any(
        "PRISM reached sim_gold" in blocker
        for blocker in audit_payload["claim_readiness"]["blockers"]
    )


def test_cli_audit_benchmark_archive_prefers_archived_nested_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench_result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--provider",
            "fake",
            "--tool-flow",
            "fake",
            "--run-root",
            str(tmp_path / "bench"),
            "--max-candidates",
            "1",
        ]
    )
    bench_payload = json.loads(capsys.readouterr().out)
    original_run_dir = Path(bench_payload["run_dir"])
    archived_run_dir = tmp_path / "archive" / original_run_dir.name
    shutil.copytree(original_run_dir, archived_run_dir)

    matrix = json.loads((archived_run_dir / "success_matrix.json").read_text(encoding="utf-8"))
    nested_report_path = Path(matrix["rows"][0]["prism_result"]["report_path"])
    archived_report_path = _archived_path_for_recorded_path(
        nested_report_path, archived_run_dir, original_run_dir.name
    )
    nested_archived_run_dir = archived_report_path.parent
    artifacts = json.loads((nested_archived_run_dir / "artifacts.json").read_text(encoding="utf-8"))
    recorded_rtl_path = Path(
        next(
            entry["path"]
            for artifact in artifacts["artifacts"]
            for entry in artifact.get("files", [])
            if entry.get("kind") == "rtl"
        )
    )
    archived_rtl_path = _archived_path_for_recorded_path(
        recorded_rtl_path, nested_archived_run_dir, nested_archived_run_dir.name
    )
    archived_rtl_path.write_text(
        archived_rtl_path.read_text(encoding="utf-8") + "\n// archived nested tamper\n",
        encoding="utf-8",
    )

    audit_result = main(["audit", archived_run_dir.as_posix()])
    audit_payload = json.loads(capsys.readouterr().out)

    assert bench_result == 0
    assert audit_result == 1
    assert audit_payload["audit_kind"] == "benchmark"
    assert audit_payload["ok"] is False
    assert any("nested PRISM run audit failed" in blocker for blocker in audit_payload["blockers"])


def test_cli_audit_benchmark_directory_reports_prism_run_id_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench_result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--provider",
            "fake",
            "--tool-flow",
            "fake",
            "--run-root",
            str(tmp_path / "bench"),
            "--max-candidates",
            "1",
        ]
    )
    bench_payload = json.loads(capsys.readouterr().out)
    matrix_path = Path(bench_payload["success_matrix_path"])
    matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
    matrix["rows"][0]["prism_result"]["run_id"] = "wrong-prism-run"
    matrix_path.write_text(json.dumps(matrix, indent=2) + "\n", encoding="utf-8")

    audit_result = main(["audit", bench_payload["run_dir"]])
    audit_payload = json.loads(capsys.readouterr().out)

    assert bench_result == 0
    assert audit_result == 1
    assert audit_payload["audit_kind"] == "benchmark"
    assert audit_payload["ok"] is False
    assert any(
        "linked PRISM report run_id mismatch" in blocker for blocker in audit_payload["blockers"]
    )


def test_cli_audit_benchmark_directory_reports_direct_baseline_run_id_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench_result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--provider",
            "fake",
            "--tool-flow",
            "fake",
            "--run-root",
            str(tmp_path / "bench"),
            "--max-candidates",
            "1",
        ]
    )
    bench_payload = json.loads(capsys.readouterr().out)
    matrix_path = Path(bench_payload["success_matrix_path"])
    matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
    matrix["rows"][0]["direct_baseline"]["run_id"] = "wrong-direct-run"
    matrix_path.write_text(json.dumps(matrix, indent=2) + "\n", encoding="utf-8")

    audit_result = main(["audit", bench_payload["run_dir"]])
    audit_payload = json.loads(capsys.readouterr().out)

    assert bench_result == 0
    assert audit_result == 1
    assert audit_payload["audit_kind"] == "benchmark"
    assert audit_payload["ok"] is False
    assert any(
        "linked direct baseline report run_id mismatch" in blocker
        for blocker in audit_payload["blockers"]
    )


def test_cli_audit_benchmark_directory_checks_direct_baseline_result_payload(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench_result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--provider",
            "fake",
            "--tool-flow",
            "fake",
            "--run-root",
            str(tmp_path / "bench"),
            "--max-candidates",
            "1",
        ]
    )
    bench_payload = json.loads(capsys.readouterr().out)
    matrix = json.loads(Path(bench_payload["success_matrix_path"]).read_text(encoding="utf-8"))
    baseline_report_path = Path(matrix["rows"][0]["direct_baseline"]["report_path"])
    baseline_result_path = baseline_report_path.parent / "baseline_result.json"
    baseline_result = json.loads(baseline_result_path.read_text(encoding="utf-8"))
    baseline_result["status"] = "failure"
    baseline_result_path.write_text(json.dumps(baseline_result, indent=2) + "\n", encoding="utf-8")

    audit_result = main(["audit", bench_payload["run_dir"]])
    audit_payload = json.loads(capsys.readouterr().out)

    assert bench_result == 0
    assert audit_result == 1
    assert audit_payload["audit_kind"] == "benchmark"
    assert audit_payload["ok"] is False
    assert any(
        "direct baseline outcome mismatch" in blocker for blocker in audit_payload["blockers"]
    )


def test_cli_audit_benchmark_directory_checks_generic_agent_baseline_result_payload(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench_result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--provider",
            "fake",
            "--tool-flow",
            "fake",
            "--run-root",
            str(tmp_path / "bench"),
            "--max-candidates",
            "1",
        ]
    )
    bench_payload = json.loads(capsys.readouterr().out)
    matrix = json.loads(Path(bench_payload["success_matrix_path"]).read_text(encoding="utf-8"))
    generic_report_path = Path(matrix["rows"][0]["generic_agent_baselines"][0]["report_path"])
    generic_result_path = generic_report_path.parent / "generic_agent_baseline_result.json"
    generic_result = json.loads(generic_result_path.read_text(encoding="utf-8"))
    generic_result["status"] = "failure"
    generic_result_path.write_text(json.dumps(generic_result, indent=2) + "\n", encoding="utf-8")

    audit_result = main(["audit", bench_payload["run_dir"]])
    audit_payload = json.loads(capsys.readouterr().out)

    assert bench_result == 0
    assert audit_result == 1
    assert audit_payload["audit_kind"] == "benchmark"
    assert audit_payload["ok"] is False
    assert any(
        "generic agent baseline outcome mismatch" in blocker
        for blocker in audit_payload["blockers"]
    )


def test_cli_audit_benchmark_directory_checks_direct_baseline_evidence_hashes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench_result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--provider",
            "fake",
            "--tool-flow",
            "fake",
            "--run-root",
            str(tmp_path / "bench"),
            "--max-candidates",
            "1",
        ]
    )
    bench_payload = json.loads(capsys.readouterr().out)
    matrix = json.loads(Path(bench_payload["success_matrix_path"]).read_text(encoding="utf-8"))
    baseline_report_path = Path(matrix["rows"][0]["direct_baseline"]["report_path"])
    baseline_dir = baseline_report_path.parent
    tool_evidence = json.loads((baseline_dir / "tool_evidence.json").read_text(encoding="utf-8"))
    recorded_rtl_path = Path(
        next(
            path
            for evidence in tool_evidence["evidence"]
            for path in evidence.get("input_artifact_hashes", {})
            if path.endswith(".sv")
        )
    )
    recorded_rtl_path.write_text(
        recorded_rtl_path.read_text(encoding="utf-8") + "\n// tampered direct baseline\n",
        encoding="utf-8",
    )

    audit_result = main(["audit", bench_payload["run_dir"]])
    audit_payload = json.loads(capsys.readouterr().out)

    assert bench_result == 0
    assert audit_result == 1
    assert audit_payload["audit_kind"] == "benchmark"
    assert audit_payload["ok"] is False
    assert any(
        "direct baseline evidence hash mismatch" in blocker for blocker in audit_payload["blockers"]
    )


def test_cli_audit_benchmark_directory_recomputes_claim_readiness(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench_result = main(
        [
            "bench",
            "run",
            "benchmarks/manifests/smoke.yaml",
            "--limit",
            "1",
            "--dry-run",
            "--run-root",
            str(tmp_path),
            "--max-candidates",
            "1",
        ]
    )
    bench_payload = json.loads(capsys.readouterr().out)
    matrix_path = Path(bench_payload["success_matrix_path"])
    matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
    matrix["claim_readiness"]["paper_claimable"] = True
    matrix_path.write_text(json.dumps(matrix, indent=2) + "\n", encoding="utf-8")

    audit_result = main(["audit", bench_payload["run_dir"]])
    audit_payload = json.loads(capsys.readouterr().out)

    assert bench_result == 0
    assert audit_result == 1
    assert audit_payload["audit_kind"] == "benchmark"
    assert audit_payload["ok"] is False
    assert audit_payload["claim_readiness"]["paper_claimable"] is False
    assert any("claim readiness" in blocker for blocker in audit_payload["blockers"])


def test_cli_memory_list_initializes_base_version(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory_db = tmp_path / "memory.sqlite"

    result = main(["memory", "list", "--memory-db", memory_db.as_posix()])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert payload["memory_db_path"] == memory_db.as_posix()
    assert payload["base_version_id"] == 1
    assert payload["versions"][0]["label"] == "base-empty"


def test_cli_providers_doctor_reports_redacted_readiness(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai-token")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-anthropic-token")
    monkeypatch.setenv("PRISM_OPENAI_MODEL", "gpt-test")
    monkeypatch.delenv("PRISM_LOCAL_BASE_URL", raising=False)
    monkeypatch.delenv("PRISM_LOCAL_API_KEY", raising=False)
    monkeypatch.delenv("PRISM_LOCAL_MODEL", raising=False)

    result = main(["providers", "doctor"])

    captured = capsys.readouterr().out
    payload = json.loads(captured)
    by_provider = {row["provider"]: row for row in payload["providers"]}

    assert result == 0
    assert "fake-openai-token" not in captured
    assert "fake-anthropic-token" not in captured
    assert payload["summary"] == {"missing_config": 1, "ready": 3}
    assert by_provider["openai"]["readiness"] == "ready"
    assert by_provider["openai"]["api_key_configured"] is True
    assert by_provider["openai"]["model"] == "gpt-test"
    assert by_provider["anthropic"]["readiness"] == "ready"
    assert by_provider["local"]["readiness"] == "missing_config"
    assert by_provider["local"]["missing_config"] == ["PRISM_LOCAL_BASE_URL"]
    assert by_provider["fake"]["readiness"] == "ready"


def test_cli_providers_doctor_treats_blank_env_values_as_unset(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "   ")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("PRISM_LOCAL_BASE_URL", "   ")
    monkeypatch.setenv("PRISM_LOCAL_MODEL", "")

    result = main(["providers", "doctor"])

    captured = capsys.readouterr().out
    payload = json.loads(captured)
    by_provider = {row["provider"]: row for row in payload["providers"]}

    assert result == 0
    assert payload["summary"] == {"missing_config": 3, "ready": 1}
    assert by_provider["openai"]["readiness"] == "missing_config"
    assert by_provider["openai"]["api_key_configured"] is False
    assert by_provider["anthropic"]["readiness"] == "missing_config"
    assert by_provider["local"]["readiness"] == "missing_config"
    assert by_provider["local"]["base_url_configured"] is False
    assert by_provider["local"]["model"] == "local-model"
    assert by_provider["fake"]["readiness"] == "ready"


def test_cli_providers_doctor_filters_without_leaking_local_endpoint(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PRISM_LOCAL_BASE_URL", "http://127.0.0.1:8000/v1")
    monkeypatch.setenv("PRISM_LOCAL_MODEL", "local-smoke")

    result = main(["providers", "doctor", "--provider", "local-llm"])

    captured = capsys.readouterr().out
    payload = json.loads(captured)

    assert result == 0
    assert "127.0.0.1" not in captured
    assert payload["summary"] == {"missing_config": 0, "ready": 1}
    assert [row["provider"] for row in payload["providers"]] == ["local"]
    assert payload["providers"][0]["readiness"] == "ready"
    assert payload["providers"][0]["base_url_configured"] is True
    assert payload["providers"][0]["model"] == "local-smoke"


def test_cli_tools_doctor_open_reports_gate_scopes(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prism_rtl.cli.shutil.which", lambda tool: f"/eda/{tool}")
    monkeypatch.setattr(
        "prism_rtl.cli.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, "version ok", ""),
    )

    result = main(["tools", "doctor", "--open"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert result == 0
    assert [(row["tool"], row["gate_level"]) for row in payload["tools"]] == [
        ("verilator", "compile"),
        ("iverilog", "compile"),
        ("vvp", "sim_gold"),
        ("yosys", "synth"),
    ]
    assert {row["tool_flow"] for row in payload["tools"]} == {"open"}
    assert {row["readiness"] for row in payload["tools"]} == {"ready"}
    assert all(row["probe"]["ok"] is True for row in payload["tools"])
    assert "/eda/" not in captured.out
    assert all("path" not in row for row in payload["tools"])
    assert all(row["tool_path_kind"] == "path" for row in payload["tools"])
    assert all(row["tool_path_sha256"] for row in payload["tools"])
    assert payload["tools"][0]["probe"]["command"] == ["verilator", "--version"]


def test_cli_tools_doctor_open_reports_unusable_tool_when_probe_fails(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "prism_rtl.cli.shutil.which",
        lambda tool: "/eda/verilator" if tool == "verilator" else None,
    )
    monkeypatch.setattr(
        "prism_rtl.cli.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 2, "", "Can't locate FindBin.pm in @INC at /eda/verilator line 15."
        ),
    )

    result = main(["tools", "doctor", "--open"])

    payload = json.loads(capsys.readouterr().out)
    by_tool = {row["tool"]: row for row in payload["tools"]}

    assert result == 0
    assert "/eda/" not in json.dumps(payload)
    assert by_tool["verilator"]["available"] is True
    assert by_tool["verilator"]["readiness"] == "unusable_tool"
    assert by_tool["verilator"]["probe"]["return_code"] == 2
    assert "FindBin.pm" in by_tool["verilator"]["probe"]["stderr_excerpt"]
    assert by_tool["iverilog"]["readiness"] == "missing_tool"


def test_cli_tools_doctor_commercial_reports_config_readiness(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prism_rtl.cli.shutil.which", lambda tool: f"/eda/{tool}")
    monkeypatch.delenv("PRISM_SYNTH_TARGET_LIBRARY", raising=False)

    result = main(["tools", "doctor", "--commercial"])

    captured = capsys.readouterr().out
    payload = json.loads(captured)
    by_tool = {row["tool"]: row for row in payload["tools"]}

    assert result == 0
    assert "/eda/" not in captured
    assert payload["config"]["synthesis_target_library_configured"] is False
    assert payload["config"]["memory_compiler_command_configured"] is False
    assert all("path" not in row for row in payload["tools"])
    assert by_tool["vcs"]["tool_path_kind"] == "path"
    assert by_tool["vcs"]["tool_path_sha256"]
    assert by_tool["vcs"]["readiness"] == "ready"
    assert by_tool["dc_shell"]["readiness"] == "missing_config"
    assert by_tool["dc_shell"]["missing_config"] == ["PRISM_SYNTH_TARGET_LIBRARY"]
    assert by_tool["fm_shell"]["readiness"] == "requires_run_artifact"
    assert by_tool["fm_shell"]["prerequisites"] == ["dc_shell synthesized netlist"]
    assert by_tool["pt_shell"]["readiness"] == "missing_config"
    assert by_tool["pt_shell"]["missing_config"] == ["PRISM_SYNTH_TARGET_LIBRARY"]
    assert by_tool["pt_shell"]["prerequisites"] == ["dc_shell synthesized netlist"]


def test_cli_tools_doctor_commercial_accepts_synthesis_config_flags(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("prism_rtl.cli.shutil.which", lambda tool: f"/eda/{tool}")

    result = main(
        [
            "tools",
            "doctor",
            "--commercial",
            "--synthesis-target-library",
            "/pdk/slow.db",
            "--synthesis-clock-period-ns",
            "2.5",
            "--memory-compiler-command",
            "sramgen --config hidden-sram-config",
        ]
    )

    captured = capsys.readouterr().out
    payload = json.loads(captured)
    by_tool = {row["tool"]: row for row in payload["tools"]}

    assert result == 0
    assert "/pdk/slow.db" not in captured
    assert "hidden-sram-config" not in captured
    assert payload["config"]["synthesis_target_library_configured"] is True
    assert payload["config"]["synthesis_clock_period_ns_configured"] is True
    assert payload["config"]["memory_compiler_command_configured"] is True
    assert by_tool["dc_shell"]["readiness"] == "ready"
    assert by_tool["pt_shell"]["readiness"] == "requires_run_artifact"
    assert by_tool["pt_shell"]["missing_config"] == []


def test_cli_tools_probe_prepares_vcs_workspace(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: None)

    result = main(["tools", "probe", "--work-root", tmp_path.as_posix()])

    payload = json.loads(capsys.readouterr().out)
    assert result == 0
    assert payload["status"] == "planned"
    assert payload["execute"] is False
    assert payload["commands"][0]["command"][0] == "vcs"
    assert Path(payload["work_dir"]).name == "vcs_minimal"
    assert Path(payload["manifest_path"]).name == "probe_result.json"
    assert (tmp_path / "vcs_minimal" / "prism_vcs_probe_top.sv").exists()


def test_cli_tools_probe_prepares_dc_workspace_without_leaking_config(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: f"/eda/{tool}")

    result = main(
        [
            "tools",
            "probe",
            "--tool",
            "dc_shell",
            "--work-root",
            tmp_path.as_posix(),
            "--synthesis-target-library",
            "/pdk/slow.db",
        ]
    )

    captured = capsys.readouterr().out
    payload = json.loads(captured)
    assert result == 0
    assert payload["status"] == "planned"
    assert payload["commands"][0]["command"] == ["dc_shell", "-f", "prism_dc_probe.tcl"]
    assert Path(payload["work_dir"]).name == "dc_minimal"
    assert Path(payload["manifest_path"]).name == "probe_result.json"
    assert "/pdk/slow.db" not in captured
    assert "/eda/" not in captured


def test_cli_tools_probe_prepares_formality_workspace(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: None)

    result = main(["tools", "probe", "--tool", "fm_shell", "--work-root", tmp_path.as_posix()])

    payload = json.loads(capsys.readouterr().out)
    assert result == 0
    assert payload["status"] == "planned"
    assert payload["commands"][0]["command"] == ["fm_shell", "-f", "prism_fm_probe.tcl"]
    assert Path(payload["work_dir"]).name == "formality_minimal"


def test_cli_tools_probe_prepares_primetime_workspace_without_leaking_config(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("prism_rtl.eda.probes.shutil.which", lambda tool: f"/eda/{tool}")

    result = main(
        [
            "tools",
            "probe",
            "--tool",
            "pt_shell",
            "--work-root",
            tmp_path.as_posix(),
            "--synthesis-target-library",
            "/pdk/slow.db",
        ]
    )

    captured = capsys.readouterr().out
    payload = json.loads(captured)
    assert result == 0
    assert payload["status"] == "planned"
    assert payload["commands"][0]["command"] == ["pt_shell", "-f", "prism_pt_probe.tcl"]
    assert Path(payload["work_dir"]).name == "primetime_minimal"
    assert "/pdk/slow.db" not in captured
    assert "/eda/" not in captured


def test_cli_evolve_propose_and_eval_skip_regression(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = tmp_path / "runs" / "run-a"
    run_dir.mkdir(parents=True)
    (run_dir / "episode.json").write_text(
        json.dumps(
            {
                "run_id": "run-a",
                "candidates": [
                    {
                        "candidate_id": "cand-a",
                        "review": {"verdict": "pass"},
                        "evidence": [{"status": "fake-only"}],
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    propose_result = main(
        [
            "evolve",
            "propose",
            str(tmp_path / "runs"),
            "--output-dir",
            str(tmp_path / "proposals"),
        ]
    )
    proposed = json.loads(capsys.readouterr().out)
    proposal_path = proposed["proposal_paths"][0]

    eval_result = main(["evolve", "eval", proposal_path, "--skip-regression"])
    evaluated = json.loads(capsys.readouterr().out)

    assert propose_result == 0
    assert eval_result == 0
    assert Path(proposal_path).exists()
    assert evaluated["passed"] is True
    assert evaluated["skipped_regression"] is True


def _write_ready_preflight_manifest(tmp_path: Path) -> Path:
    task_dir = tmp_path / "aes"
    task_dir.mkdir()
    for name in ("aes.c", "aes.h", "aes_test.c", "input.data", "check.data"):
        (task_dir / name).write_text(f"/* {name} */\n", encoding="utf-8")
    task_path = task_dir / "task.yaml"
    task_path.write_text(
        "\n".join(
            [
                "task_id: preflight_aes",
                "name: Preflight AES",
                "language: c",
                "sources:",
                "  - aes.c",
                "  - aes.h",
                "  - aes_test.c",
                "reference:",
                "  path: aes_test.c",
                '  runner: "cc aes_test.c"',
                "  determinism: deterministic",
                "hardware_contract:",
                "  top_module: prism_preflight_aes",
                "  interface_protocol: start_done",
                "  input_ports:",
                "    - {name: block_in, width: 128, direction: input}",
                "  output_ports:",
                "    - {name: block_out, width: 128, direction: output}",
                "  latency:",
                "    kind: target",
                "    max_cycles: 256",
                "  throughput:",
                "    initiation_interval: 257",
                "  test_vectors:",
                "    - {block_in: 1, block_out: 1}",
                "metadata:",
                "  source: machsuite",
                "  upstream_case: machsuite/aes/aes",
                "",
            ]
        ),
        encoding="utf-8",
    )
    manifest_path = tmp_path / "manifest.yaml"
    manifest_path.write_text(
        "\n".join(
            [
                "manifest_id: preflight_ready",
                "cases:",
                f"  - {task_path.as_posix()}",
                "external_cases:",
                "  - machsuite/aes/aes",
                "external_tasks:",
                f"  machsuite/aes/aes: {task_path.as_posix()}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return manifest_path


def _make_source_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "source_repo"
    kernel = repo / "kernels" / "toy"
    kernel.mkdir(parents=True)
    (kernel / "kernel.c").write_text("int toy(void) { return 7; }\n", encoding="utf-8")
    _git(["init"], repo)
    _git(["add", "."], repo)
    _git(
        ["-c", "user.email=test@example.com", "-c", "user.name=Test", "commit", "-m", "seed"],
        repo,
    )
    return repo


def _git(args: list[str], cwd: Path) -> None:
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def _archived_path_for_recorded_path(recorded_path: Path, archive_root: Path, run_id: str) -> Path:
    parts = recorded_path.parts
    assert run_id in parts
    index = len(parts) - 1 - list(reversed(parts)).index(run_id)
    suffix = Path(*parts[index + 1 :])
    return archive_root / suffix


def _write_sources_with_clone_root(tmp_path: Path, clone_root: Path) -> Path:
    sources_path = tmp_path / "sources.yaml"
    sources_path.write_text(
        Path("benchmarks/sources.yaml")
        .read_text(encoding="utf-8")
        .replace("clone_root: benchmarks/external", f"clone_root: {clone_root.as_posix()}"),
        encoding="utf-8",
    )
    return sources_path
