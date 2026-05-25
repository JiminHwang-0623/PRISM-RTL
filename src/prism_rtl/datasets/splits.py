from __future__ import annotations

import math
import uuid
from pathlib import Path
from typing import Literal

from pydantic import Field

from prism_rtl.datasets.importer import ImportedBenchmarkCaseIR, collect_benchmark_cases
from prism_rtl.ir.base import PrismBaseModel, stable_json_hash
from prism_rtl.reports.html import render_html

SplitName = Literal["train", "validation", "holdout"]


class SplitPolicyIR(PrismBaseModel):
    name: str = "deterministic-hash-v1"
    seed: str = "prism-rtl-split-v1"
    train_ratio: float = Field(default=0.6, ge=0, le=1)
    validation_ratio: float = Field(default=0.2, ge=0, le=1)
    holdout_ratio: float = Field(default=0.2, ge=0, le=1)
    memory_writes_allowed: dict[SplitName, bool] = Field(
        default_factory=lambda: _default_memory_writes_allowed()
    )
    notes: list[str] = Field(
        default_factory=lambda: [
            "Split assignment is deterministic for the manifest, case IDs, ratios, and seed.",
            "Only train cases may be used for memory or prompt evolution proposals.",
            "Validation and holdout cases must be evaluated with frozen inference settings.",
        ]
    )


class BenchmarkSplitCaseIR(PrismBaseModel):
    case_id: str
    split: SplitName
    source_name: str
    task_path: str | None = None
    external_case: str | None = None
    upstream_available: bool = True
    license_checked: bool = True
    source_commit: str | None = None
    leakage_risk: str = "unknown"
    status: str
    stable_score: int = Field(ge=0)
    memory_writes_allowed: bool = False
    selection_reason: str


class BenchmarkSplitSummaryIR(PrismBaseModel):
    total_cases: int = Field(ge=0)
    train_cases: int = Field(ge=0)
    validation_cases: int = Field(ge=0)
    holdout_cases: int = Field(ge=0)
    memory_write_cases: int = Field(ge=0)


class BenchmarkSplitRunIR(PrismBaseModel):
    manifest_id: str
    split_id: str
    run_dir: str
    manifest_path: str
    source_manifest_path: str | None = None
    lock_path: str | None = None
    split_manifest_path: str
    report_path: str
    report_html_path: str
    policy: SplitPolicyIR
    summary: BenchmarkSplitSummaryIR
    cases: list[BenchmarkSplitCaseIR]


def split_benchmark_manifest(
    manifest_path: str | Path,
    *,
    sources_path: str | Path = "benchmarks/sources.yaml",
    lock_path: str | Path = "benchmarks/lock.yaml",
    run_root: str | Path = "runs",
    seed: str = "prism-rtl-split-v1",
    train_ratio: float = 0.6,
    validation_ratio: float = 0.2,
    holdout_ratio: float = 0.2,
) -> BenchmarkSplitRunIR:
    policy = SplitPolicyIR(
        seed=seed,
        train_ratio=train_ratio,
        validation_ratio=validation_ratio,
        holdout_ratio=holdout_ratio,
    )
    _validate_ratios(policy)
    collection = collect_benchmark_cases(
        manifest_path,
        sources_path=sources_path,
        lock_path=lock_path,
    )
    assigned = _assign_cases(policy, collection.cases)

    split_id = f"split-{uuid.uuid4().hex[:12]}"
    run_dir = Path(run_root) / split_id
    run_dir.mkdir(parents=True, exist_ok=True)
    split_manifest_path = run_dir / "split_manifest.json"
    report_path = run_dir / "report.md"
    report_html_path = run_dir / "report.html"
    result = BenchmarkSplitRunIR(
        manifest_id=collection.manifest_id,
        split_id=split_id,
        run_dir=run_dir.as_posix(),
        manifest_path=collection.manifest_path,
        source_manifest_path=collection.source_manifest_path,
        lock_path=collection.lock_path,
        split_manifest_path=split_manifest_path.as_posix(),
        report_path=report_path.as_posix(),
        report_html_path=report_html_path.as_posix(),
        policy=policy,
        summary=_summary(assigned),
        cases=assigned,
    )
    report_markdown = render_benchmark_split_markdown(result)
    split_manifest_path.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    report_path.write_text(report_markdown, encoding="utf-8")
    report_html_path.write_text(
        render_html(report_markdown, title=f"PRISM-RTL Benchmark Split: {result.manifest_id}"),
        encoding="utf-8",
    )
    return result


def render_benchmark_split_markdown(result: BenchmarkSplitRunIR) -> str:
    lines = [
        f"# PRISM-RTL Benchmark Split: {result.manifest_id}",
        "",
        f"- Split ID: `{result.split_id}`",
        f"- Policy: `{result.policy.name}`",
        f"- Seed: `{result.policy.seed}`",
        f"- Cases: `{result.summary.total_cases}`",
        f"- Train / validation / holdout: `{result.summary.train_cases}` / "
        f"`{result.summary.validation_cases}` / `{result.summary.holdout_cases}`",
        "",
        "## Policy",
        "",
        "Memory writes are allowed only for `train` cases. `validation` and `holdout` "
        "cases are reserved for frozen inference-mode evaluation so prompt, memory, or "
        "harness updates do not learn from them.",
        "",
        "## Cases",
        "",
        "| Case | Split | Source | Status | Leakage | Memory writes |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for case in result.cases:
        memory = "yes" if case.memory_writes_allowed else "no"
        lines.append(
            f"| `{case.case_id}` | `{case.split}` | `{case.source_name}` | "
            f"`{case.status}` | `{case.leakage_risk}` | `{memory}` |"
        )
    lines.append("")
    return "\n".join(lines)


def _validate_ratios(policy: SplitPolicyIR) -> None:
    total = policy.train_ratio + policy.validation_ratio + policy.holdout_ratio
    if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=1e-9):
        raise ValueError("Split ratios must sum to 1.0.")


def _default_memory_writes_allowed() -> dict[SplitName, bool]:
    return {
        "train": True,
        "validation": False,
        "holdout": False,
    }


def _assign_cases(
    policy: SplitPolicyIR, cases: list[ImportedBenchmarkCaseIR]
) -> list[BenchmarkSplitCaseIR]:
    scored = sorted(
        ((case, _stable_score(policy.seed, case.case_id)) for case in cases),
        key=lambda item: (item[1], item[0].case_id),
    )
    counts = _target_counts(len(scored), policy)
    split_sequence: list[SplitName] = []
    split_sequence.extend(["train"] * counts["train"])
    split_sequence.extend(["validation"] * counts["validation"])
    split_sequence.extend(["holdout"] * counts["holdout"])

    assigned: list[BenchmarkSplitCaseIR] = []
    for (case, score), split in zip(scored, split_sequence, strict=True):
        memory_allowed = policy.memory_writes_allowed[split]
        assigned.append(
            BenchmarkSplitCaseIR(
                case_id=case.case_id,
                split=split,
                source_name=case.source_name,
                task_path=case.task_path,
                external_case=case.external_case,
                upstream_available=case.source_status.upstream_available,
                license_checked=case.source_status.license_checked,
                source_commit=case.source_status.source_commit,
                leakage_risk=case.leakage.risk,
                status=case.status,
                stable_score=score,
                memory_writes_allowed=memory_allowed,
                selection_reason=(
                    "deterministic hash bucket; memory writes allowed"
                    if memory_allowed
                    else "deterministic hash bucket; frozen evaluation split"
                ),
            )
        )
    return sorted(assigned, key=lambda case: case.case_id)


def _target_counts(total: int, policy: SplitPolicyIR) -> dict[SplitName, int]:
    ratios: dict[SplitName, float] = {
        "train": policy.train_ratio,
        "validation": policy.validation_ratio,
        "holdout": policy.holdout_ratio,
    }
    counts: dict[SplitName, int] = {
        split: math.floor(total * ratio) for split, ratio in ratios.items()
    }
    remaining = total - sum(counts.values())
    remainders = sorted(
        ratios,
        key=lambda split: (total * ratios[split] - counts[split], split),
        reverse=True,
    )
    for split in remainders[:remaining]:
        counts[split] += 1

    for split, ratio in ratios.items():
        if total >= 3 and ratio > 0 and counts[split] == 0:
            donor = max(counts, key=lambda name: counts[name])
            counts[donor] -= 1
            counts[split] = 1
    return counts


def _stable_score(seed: str, case_id: str) -> int:
    digest = stable_json_hash({"case_id": case_id, "seed": seed})
    return int(digest[:12], 16)


def _summary(cases: list[BenchmarkSplitCaseIR]) -> BenchmarkSplitSummaryIR:
    return BenchmarkSplitSummaryIR(
        total_cases=len(cases),
        train_cases=sum(case.split == "train" for case in cases),
        validation_cases=sum(case.split == "validation" for case in cases),
        holdout_cases=sum(case.split == "holdout" for case in cases),
        memory_write_cases=sum(case.memory_writes_allowed for case in cases),
    )
