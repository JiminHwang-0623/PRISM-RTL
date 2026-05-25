from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

from prism_rtl.datasets.fetcher import fetch_benchmark_sources


def test_benchmark_fetch_dry_run_plans_without_checkout(tmp_path: Path) -> None:
    source_repo = _make_source_repo(tmp_path)
    sources_path = _write_sources_manifest(tmp_path, source_repo)
    dest = tmp_path / "external"

    result = fetch_benchmark_sources(sources_path, dest=dest, dry_run=True)

    assert result.dry_run is True
    assert result.summary.planned_sources == 1
    assert result.operations[0].status == "planned"
    assert result.operations[0].command[:2] == ["git", "clone"]
    assert not (dest / "toybench").exists()


def test_benchmark_fetch_clones_local_git_source(tmp_path: Path) -> None:
    source_repo = _make_source_repo(tmp_path)
    sources_path = _write_sources_manifest(tmp_path, source_repo)
    lock_path = tmp_path / "lock.yaml"
    dest = tmp_path / "external"

    result = fetch_benchmark_sources(
        sources_path,
        dest=dest,
        lock_path=lock_path,
        dry_run=False,
        write_lock=True,
    )

    checkout = dest / "toybench"
    lock = yaml.safe_load(lock_path.read_text(encoding="utf-8"))
    assert result.summary.cloned_sources == 1
    assert result.summary.failed_sources == 0
    assert result.lock_written_path == lock_path.as_posix()
    assert result.operations[0].status == "cloned"
    assert result.operations[0].resolved_revision
    assert lock["sources"]["toybench"]["commit"] == result.operations[0].resolved_revision
    assert (checkout / ".git").exists()
    assert (checkout / "kernels" / "toy" / "kernel.c").exists()
    assert "selected benchmark paths are present" in result.operations[0].notes[0]


def test_benchmark_fetch_reports_existing_checkout(tmp_path: Path) -> None:
    source_repo = _make_source_repo(tmp_path)
    sources_path = _write_sources_manifest(tmp_path, source_repo)
    dest = tmp_path / "external"

    first = fetch_benchmark_sources(sources_path, dest=dest, dry_run=False)
    second = fetch_benchmark_sources(sources_path, dest=dest, dry_run=False)

    assert first.summary.cloned_sources == 1
    assert second.summary.existing_sources == 1
    assert second.operations[0].status == "exists"
    assert second.operations[0].resolved_revision == first.operations[0].resolved_revision


def test_benchmark_fetch_dry_run_surfaces_locked_revision(tmp_path: Path) -> None:
    source_repo = _make_source_repo(tmp_path)
    revision = _git_revision(source_repo)
    sources_path = _write_sources_manifest(tmp_path, source_repo)
    lock_path = tmp_path / "lock.yaml"
    lock_path.write_text(
        "\n".join(["sources:", "  toybench:", f"    commit: {revision}", ""]),
        encoding="utf-8",
    )

    result = fetch_benchmark_sources(
        sources_path,
        dest=tmp_path / "external",
        lock_path=lock_path,
        dry_run=True,
    )

    assert result.operations[0].status == "planned"
    assert result.operations[0].locked_revision == revision


def test_public_benchmark_lock_pins_configured_sources() -> None:
    lock = yaml.safe_load(Path("benchmarks/lock.yaml").read_text(encoding="utf-8"))

    assert lock["sources"]["machsuite"]["commit"] == ("6236e593012cb86b0d2f08d9fb9ba0411ff989b4")
    assert lock["sources"]["chstone"]["commit"] == ("2b7e20ffd3365016faf1e4e2b86496a5c95445fb")


def _make_source_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "source_repo"
    kernel = repo / "kernels" / "toy"
    kernel.mkdir(parents=True)
    (kernel / "kernel.c").write_text("int toy(void) { return 7; }\n", encoding="utf-8")
    _git(["init"], repo)
    _git(["add", "."], repo)
    _git(
        ["-c", "user.email=test@example.com", "-c", "user.name=Test", "commit", "-m", "seed"], repo
    )
    return repo


def _git_revision(repo: Path) -> str:
    completed = subprocess.run(
        ["git", "-C", repo.as_posix(), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.strip()


def _write_sources_manifest(tmp_path: Path, source_repo: Path) -> Path:
    path = tmp_path / "sources.yaml"
    path.write_text(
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
    return path


def _git(args: list[str], cwd: Path) -> None:
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
