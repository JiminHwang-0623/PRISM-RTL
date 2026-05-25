from __future__ import annotations

from pathlib import Path

from prism_rtl.doctor import NO_SECRET_QUALITY_COMMANDS


def test_ci_workflow_runs_public_quality_gates() -> None:
    workflow = Path("docs/ci/github-actions.yml").read_text(encoding="utf-8")

    expected_fragments = [
        "uses: actions/checkout@v6",
        "uses: astral-sh/setup-uv@08807647e7069bb48b6ef5acd8ec9567f424441b",
        "run: uv python install 3.11",
        "run: uv sync --locked --dev",
        "run: uv run ruff format --check .",
        "run: uv run ruff check .",
        "run: uv run mypy src tests",
        "run: uv run pytest",
        "run: uv run pytest tests/test_public_hygiene.py",
        "run: uv build",
        "Smoke built wheel",
        "uv pip install --python",
        'prism-wheel-smoke/bin/prism" --help',
        'prism-wheel-smoke/bin/prism" doctor',
        "uv run prism --help",
        "uv run prism doctor --run-smoke",
        "uv run prism providers doctor",
        "uv run prism tools doctor",
        "uv run prism tools doctor --open",
        "uv run prism tools doctor --commercial",
        "uv run prism bench fetch benchmarks/sources.yaml",
        "uv run prism bench import benchmarks/manifests/professor_seed.yaml",
        "uv run prism bench import benchmarks/manifests/chstone_smoke.yaml",
    ]

    for fragment in expected_fragments:
        assert fragment in workflow


def test_ci_workflow_does_not_require_secret_backed_smoke() -> None:
    workflow = Path("docs/ci/github-actions.yml").read_text(encoding="utf-8")

    forbidden_fragments = [
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "PRISM_LOCAL_BASE_URL",
        "PRISM_SYNTH_TARGET_LIBRARY",
        "dry-call --provider openai",
        "dry-call --provider anthropic",
        "--tool-flow commercial",
    ]

    for fragment in forbidden_fragments:
        assert fragment not in workflow


def test_ci_workflow_mirrors_doctor_no_secret_quality_commands() -> None:
    workflow = Path("docs/ci/github-actions.yml").read_text(encoding="utf-8")

    for command in NO_SECRET_QUALITY_COMMANDS:
        assert _ci_equivalent_fragment(command) in workflow


def _ci_equivalent_fragment(command: str) -> str:
    if command == "uv venv /tmp/prism-wheel-smoke":
        return 'uv venv "$RUNNER_TEMP/prism-wheel-smoke"'
    if command == 'uv pip install --python /tmp/prism-wheel-smoke/bin/python "$WHEEL"':
        return 'uv pip install --python "$RUNNER_TEMP/prism-wheel-smoke/bin/python" "$WHEEL"'
    if command.startswith("/tmp/prism-wheel-smoke/bin/prism "):
        suffix = command.removeprefix("/tmp/prism-wheel-smoke/bin/prism")
        return f'"$RUNNER_TEMP/prism-wheel-smoke/bin/prism"{suffix}'
    return command
