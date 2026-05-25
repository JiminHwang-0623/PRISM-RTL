from __future__ import annotations

from pathlib import Path

from prism_rtl.doctor import NO_SECRET_QUALITY_COMMANDS, NO_SECRET_SMOKE_COMMANDS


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
        'prism-wheel-smoke/bin/prism" audit --help',
        'prism-wheel-smoke/bin/prism" models',
        'prism-wheel-smoke/bin/prism" inspect examples/gcd/task.yaml',
        'prism-wheel-smoke/bin/prism" dry-call --provider fake',
        'prism-wheel-smoke/bin/prism" providers',
        'prism-wheel-smoke/bin/prism" tools',
        'prism-wheel-smoke/bin/prism" bench',
        'prism-wheel-smoke/bin/prism" memory',
        'prism-wheel-smoke/bin/prism" evolve',
        'prism-wheel-smoke/bin/prism" doctor',
        (
            'prism-wheel-smoke/bin/prism" doctor --run-smoke --run-root '
            '"$RUNNER_TEMP/prism-wheel-doctor-smoke" --output '
            '"$RUNNER_TEMP/prism-wheel-doctor.json"'
        ),
        "uv run prism --help",
        "uv run prism models",
        "uv run prism inspect examples/gcd/task.yaml",
        "uv run prism dry-call --provider fake",
        "uv run prism providers",
        "uv run prism tools",
        "uv run prism bench",
        "uv run prism memory",
        "uv run prism evolve",
        "uv run prism audit --help",
        "uv run prism doctor",
        "uv run prism doctor --run-smoke",
        "uv run prism providers doctor",
        "uv run prism tools doctor",
        "uv run prism tools doctor --open",
        "uv run prism tools doctor --commercial",
        "uv run prism run examples/gcd/task.yaml --dry-run --max-candidates 1",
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


def test_ci_workflow_mirrors_doctor_no_secret_smoke_commands() -> None:
    workflow = Path("docs/ci/github-actions.yml").read_text(encoding="utf-8")

    for command in NO_SECRET_SMOKE_COMMANDS:
        assert _ci_smoke_fragment(command) in workflow


def _ci_equivalent_fragment(command: str) -> str:
    if command == "uv venv /tmp/prism-wheel-smoke":
        return 'uv venv "$RUNNER_TEMP/prism-wheel-smoke"'
    if command == 'uv pip install --python /tmp/prism-wheel-smoke/bin/python "$WHEEL"':
        return 'uv pip install --python "$RUNNER_TEMP/prism-wheel-smoke/bin/python" "$WHEEL"'
    if command == (
        "/tmp/prism-wheel-smoke/bin/prism doctor --run-smoke "
        "--run-root /tmp/prism-wheel-doctor-smoke "
        "--output /tmp/prism-wheel-doctor.json"
    ):
        return (
            '"$RUNNER_TEMP/prism-wheel-smoke/bin/prism" doctor --run-smoke --run-root '
            '"$RUNNER_TEMP/prism-wheel-doctor-smoke" --output '
            '"$RUNNER_TEMP/prism-wheel-doctor.json"'
        )
    if command.startswith("/tmp/prism-wheel-smoke/bin/prism "):
        suffix = command.removeprefix("/tmp/prism-wheel-smoke/bin/prism")
        return f'"$RUNNER_TEMP/prism-wheel-smoke/bin/prism"{suffix}'
    return command


def _ci_smoke_fragment(command: tuple[str, ...]) -> str:
    if command == (
        "uv",
        "run",
        "prism",
        "doctor",
        "--output",
        "/tmp/prism-doctor.json",
    ):
        return 'uv run prism doctor --output "$RUNNER_TEMP/prism-doctor.json"'
    if command == (
        "uv",
        "run",
        "prism",
        "doctor",
        "--run-smoke",
        "--run-root",
        "/tmp/prism-doctor-smoke",
    ):
        return 'uv run prism doctor --run-smoke --run-root "$RUNNER_TEMP/prism-doctor-smoke"'
    if command == (
        "uv",
        "run",
        "prism",
        "bench",
        "fetch",
        "benchmarks/sources.yaml",
        "--dest",
        "/tmp/prism-benchmarks-external",
        "--dry-run",
    ):
        return (
            "uv run prism bench fetch benchmarks/sources.yaml --dest "
            '"$RUNNER_TEMP/prism-benchmarks-external" --dry-run'
        )
    if command[-2:] == ("--run-root", "/tmp/prism-runs"):
        return " ".join(command[:-1]) + ' "$RUNNER_TEMP/prism-runs"'
    return " ".join(command)
