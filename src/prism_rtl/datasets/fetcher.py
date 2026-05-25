from __future__ import annotations

import subprocess
import uuid
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

import yaml
from pydantic import Field

from prism_rtl.datasets.manifest import BenchmarkSourcesIR
from prism_rtl.ir.base import PrismBaseModel

FetchStatus = Literal["planned", "cloned", "updated", "exists", "failed"]


class BenchmarkFetchOperationIR(PrismBaseModel):
    source_name: str
    url: str
    dest: str
    selected: list[str] = Field(default_factory=list)
    locked_revision: str | None = None
    resolved_revision: str | None = None
    status: FetchStatus
    command: list[str] = Field(default_factory=list)
    return_code: int | None = None
    notes: list[str] = Field(default_factory=list)


class BenchmarkFetchSummaryIR(PrismBaseModel):
    total_sources: int = Field(ge=0)
    planned_sources: int = Field(default=0, ge=0)
    cloned_sources: int = Field(default=0, ge=0)
    updated_sources: int = Field(default=0, ge=0)
    existing_sources: int = Field(default=0, ge=0)
    failed_sources: int = Field(default=0, ge=0)


class BenchmarkFetchRunIR(PrismBaseModel):
    fetch_id: str
    sources_path: str
    lock_path: str | None = None
    lock_written_path: str | None = None
    dest: str
    dry_run: bool
    update: bool = False
    summary: BenchmarkFetchSummaryIR
    operations: list[BenchmarkFetchOperationIR]


def fetch_benchmark_sources(
    sources_path: str | Path,
    *,
    dest: str | Path | None = None,
    lock_path: str | Path | None = None,
    dry_run: bool = True,
    update: bool = False,
    write_lock: bool = False,
) -> BenchmarkFetchRunIR:
    sources = _load_sources(sources_path)
    lock = _load_yaml(lock_path) if lock_path is not None and Path(lock_path).exists() else {}
    clone_root = Path(dest) if dest is not None else Path(sources.clone_root)
    operations = [
        _operation_for_source(
            source_name,
            source.url,
            clone_root / source_name,
            selected=source.selected,
            locked_revision=_locked_revision(lock, source_name),
            dry_run=dry_run,
            update=update,
        )
        for source_name, source in sorted(
            sources.sources.items(), key=lambda item: (item[1].priority, item[0])
        )
    ]
    lock_written_path = (
        _write_lock(lock_path, lock, operations)
        if write_lock and not dry_run and lock_path is not None
        else None
    )
    return BenchmarkFetchRunIR(
        fetch_id=f"fetch-{uuid.uuid4().hex[:12]}",
        sources_path=Path(sources_path).as_posix(),
        lock_path=Path(lock_path).as_posix() if lock_path is not None else None,
        lock_written_path=lock_written_path,
        dest=clone_root.as_posix(),
        dry_run=dry_run,
        update=update,
        summary=_summary(operations),
        operations=operations,
    )


def _operation_for_source(
    source_name: str,
    url: str,
    dest: Path,
    *,
    selected: list[str],
    locked_revision: str | None,
    dry_run: bool,
    update: bool,
) -> BenchmarkFetchOperationIR:
    clone_command = ["git", "clone", url, dest.as_posix()]
    display_clone_command = ["git", "clone", _redact_url(url), dest.as_posix()]
    if dry_run:
        return BenchmarkFetchOperationIR(
            source_name=source_name,
            url=_redact_url(url),
            dest=dest.as_posix(),
            selected=selected,
            locked_revision=locked_revision,
            status="planned",
            command=display_clone_command,
            notes=["Dry-run only; no external source checkout was written."],
        )

    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if not (dest / ".git").exists():
            return BenchmarkFetchOperationIR(
                source_name=source_name,
                url=_redact_url(url),
                dest=dest.as_posix(),
                selected=selected,
                locked_revision=locked_revision,
                status="failed",
                command=[],
                notes=["Destination exists but is not a Git checkout."],
            )
        if not update:
            return BenchmarkFetchOperationIR(
                source_name=source_name,
                url=_redact_url(url),
                dest=dest.as_posix(),
                selected=selected,
                locked_revision=locked_revision,
                resolved_revision=_git_revision(dest),
                status="exists",
                command=["git", "-C", dest.as_posix(), "rev-parse", "HEAD"],
                notes=["Checkout already exists; rerun with --update to fetch remote changes."],
            )
        fetch = _run(["git", "-C", dest.as_posix(), "fetch", "--tags", "--prune"])
        if fetch.returncode != 0:
            return _failed_operation(
                source_name,
                url,
                dest,
                selected,
                locked_revision,
                ["git", "-C", dest.as_posix(), "fetch", "--tags", "--prune"],
                fetch,
            )
        checkout = _checkout_locked_revision(dest, locked_revision)
        if checkout is not None and checkout.returncode != 0:
            return _failed_operation(
                source_name,
                url,
                dest,
                selected,
                locked_revision,
                ["git", "-C", dest.as_posix(), "checkout", locked_revision or ""],
                checkout,
            )
        return BenchmarkFetchOperationIR(
            source_name=source_name,
            url=_redact_url(url),
            dest=dest.as_posix(),
            selected=selected,
            locked_revision=locked_revision,
            resolved_revision=_git_revision(dest),
            status="updated",
            command=["git", "-C", dest.as_posix(), "fetch", "--tags", "--prune"],
            return_code=0,
            notes=_selected_path_notes(dest, selected),
        )

    clone = _run(clone_command)
    if clone.returncode != 0:
        return _failed_operation(
            source_name,
            url,
            dest,
            selected,
            locked_revision,
            display_clone_command,
            clone,
        )
    checkout = _checkout_locked_revision(dest, locked_revision)
    if checkout is not None and checkout.returncode != 0:
        return _failed_operation(
            source_name,
            url,
            dest,
            selected,
            locked_revision,
            ["git", "-C", dest.as_posix(), "checkout", locked_revision or ""],
            checkout,
        )
    return BenchmarkFetchOperationIR(
        source_name=source_name,
        url=_redact_url(url),
        dest=dest.as_posix(),
        selected=selected,
        locked_revision=locked_revision,
        resolved_revision=_git_revision(dest),
        status="cloned",
        command=display_clone_command,
        return_code=0,
        notes=_selected_path_notes(dest, selected),
    )


def _failed_operation(
    source_name: str,
    url: str,
    dest: Path,
    selected: list[str],
    locked_revision: str | None,
    command: list[str],
    completed: subprocess.CompletedProcess[str],
) -> BenchmarkFetchOperationIR:
    output = (completed.stderr or completed.stdout or "").strip()
    return BenchmarkFetchOperationIR(
        source_name=source_name,
        url=_redact_url(url),
        dest=dest.as_posix(),
        selected=selected,
        locked_revision=locked_revision,
        resolved_revision=_git_revision(dest) if (dest / ".git").exists() else None,
        status="failed",
        command=command,
        return_code=completed.returncode,
        notes=[output.splitlines()[0][:500] if output else "Git command failed."],
    )


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=300)


def _checkout_locked_revision(
    checkout_path: Path, locked_revision: str | None
) -> subprocess.CompletedProcess[str] | None:
    if locked_revision is None:
        return None
    return _run(["git", "-C", checkout_path.as_posix(), "checkout", locked_revision])


def _git_revision(checkout_path: Path) -> str | None:
    completed = _run(["git", "-C", checkout_path.as_posix(), "rev-parse", "HEAD"])
    if completed.returncode != 0:
        return None
    return completed.stdout.strip() or None


def _selected_path_notes(checkout_path: Path, selected: list[str]) -> list[str]:
    missing = [item for item in selected if not (checkout_path / item).exists()]
    if missing:
        return [
            "Checkout succeeded, but selected benchmark paths are missing: "
            + ", ".join(missing[:5])
        ]
    if selected:
        return ["Checkout succeeded and selected benchmark paths are present."]
    return ["Checkout succeeded."]


def _summary(operations: list[BenchmarkFetchOperationIR]) -> BenchmarkFetchSummaryIR:
    return BenchmarkFetchSummaryIR(
        total_sources=len(operations),
        planned_sources=sum(operation.status == "planned" for operation in operations),
        cloned_sources=sum(operation.status == "cloned" for operation in operations),
        updated_sources=sum(operation.status == "updated" for operation in operations),
        existing_sources=sum(operation.status == "exists" for operation in operations),
        failed_sources=sum(operation.status == "failed" for operation in operations),
    )


def _load_sources(path: str | Path) -> BenchmarkSourcesIR:
    return BenchmarkSourcesIR.model_validate(_load_yaml(path))


def _load_yaml(path: str | Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    with Path(path).open("r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or {}
    if not isinstance(payload, dict):
        raise ValueError(f"Expected mapping in YAML file: {path}")
    return payload


def _write_lock(
    lock_path: str | Path,
    existing_lock: dict[str, Any],
    operations: list[BenchmarkFetchOperationIR],
) -> str:
    payload = dict(existing_lock)
    sources = payload.get("sources", {})
    if not isinstance(sources, dict):
        sources = {}
    for operation in operations:
        if operation.status == "failed" or operation.resolved_revision is None:
            continue
        sources[operation.source_name] = {"commit": operation.resolved_revision}
    payload["sources"] = sources
    path = Path(lock_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=True), encoding="utf-8")
    return path.as_posix()


def _locked_revision(lock: dict[str, Any], source_name: str) -> str | None:
    sources = lock.get("sources", {})
    if not isinstance(sources, dict):
        return None
    entry = sources.get(source_name)
    if isinstance(entry, str):
        return entry
    if not isinstance(entry, dict):
        return None
    for key in ("commit", "revision", "tag", "release"):
        value = entry.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _redact_url(url: str) -> str:
    parsed = urlsplit(url)
    if not parsed.netloc or "@" not in parsed.netloc:
        return url
    host = parsed.netloc.rsplit("@", maxsplit=1)[-1]
    return urlunsplit((parsed.scheme, f"<redacted>@{host}", parsed.path, parsed.query, ""))
