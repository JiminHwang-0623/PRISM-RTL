from __future__ import annotations

import re
import subprocess
from pathlib import Path

FORBIDDEN_TRACKED_PREFIXES = (
    ".mypy_cache/",
    ".pytest_cache/",
    ".ruff_cache/",
    ".venv/",
    "artifacts/",
    "benchmarks/cache/",
    "benchmarks/external/",
    "benchmarks/imported/",
    "csrc/",
    "dist/",
    "docs/internal/",
    "docs/plans/",
    "docs/superpowers/",
    "graphify-out/",
    "outputs/",
    "proposals/",
    "reports/generated/",
    "research-notes/",
    "runs/",
    "telemetry/",
    "work/",
)

FORBIDDEN_TRACKED_NAMES = {
    "AGENTS.local.md",
    "GOAL.md",
    "Professor.md",
    "ucli.key",
}

PUBLIC_RUNTIME_PREFIXES = (
    "README.md",
    "README.ko.md",
    "benchmarks/",
    "docs/",
    "examples/",
    "pyproject.toml",
    "src/",
)

PRIVATE_CONTEXT_PATTERNS = (
    "GOAL.md",
    "Professor.md",
    "graphify-out",
    "research-notes",
    "docs/superpowers",
    "docs/plans",
)

LOCAL_PATH_PATTERNS = (
    "/home/" + "jiminhwang",
    "/Users" + "/",
    "C:" + "\\Users\\",
)

SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{30,}\b"),
    re.compile(r"\bsk-(?!test)[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
)


def test_tracked_files_exclude_private_generated_and_external_roots() -> None:
    bad_paths = [
        path
        for path in _tracked_files()
        if path.name == "__pycache__"
        or path.name in FORBIDDEN_TRACKED_NAMES
        or any(path.as_posix().startswith(prefix) for prefix in FORBIDDEN_TRACKED_PREFIXES)
        or "__pycache__/" in path.as_posix()
    ]

    assert bad_paths == []


def test_public_runtime_files_do_not_reference_private_context() -> None:
    matches: list[str] = []
    for path in _public_runtime_files():
        text = _read_text(path)
        for pattern in PRIVATE_CONTEXT_PATTERNS:
            if pattern in text:
                matches.append(f"{path.as_posix()}: {pattern}")

    assert matches == []


def test_tracked_files_do_not_contain_local_paths_or_likely_secrets() -> None:
    matches: list[str] = []
    for path in _tracked_files():
        text = _read_text(path)
        for pattern in LOCAL_PATH_PATTERNS:
            if pattern in text:
                matches.append(f"{path.as_posix()}: local path {pattern}")
        for secret_pattern in SECRET_PATTERNS:
            if secret_pattern.search(text):
                matches.append(f"{path.as_posix()}: {secret_pattern.pattern}")

    assert matches == []


def _tracked_files() -> list[Path]:
    completed = subprocess.run(
        ["git", "ls-files"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return [Path(line) for line in completed.stdout.splitlines() if line]


def _public_runtime_files() -> list[Path]:
    return [
        path
        for path in _tracked_files()
        if any(
            path.as_posix() == prefix or path.as_posix().startswith(prefix)
            for prefix in PUBLIC_RUNTIME_PREFIXES
        )
    ]


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")
