from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from prism_rtl.evolution.models import (
    EvolutionProposeResultIR,
    EvolutionSignal,
    HarnessMutationProposalIR,
    HarnessMutationType,
    TelemetryClusterIR,
)
from prism_rtl.ir.base import stable_json_hash

RUN_ARTIFACT_NAMES = (
    "telemetry.jsonl",
    "episode.json",
    "memory_promotions.json",
    "success_matrix.json",
)

DEFAULT_REGRESSION_COMMANDS = [
    ["uv", "run", "ruff", "check", "."],
    ["uv", "run", "mypy", "src", "tests"],
    ["uv", "run", "pytest"],
]


@dataclass(frozen=True)
class _SignalRecord:
    signal: EvolutionSignal
    run_id: str
    run_dir: Path
    summary: str
    evidence_ref: str


def propose_harness_evolution(
    runs_dir: str | Path,
    *,
    output_dir: str | Path = "proposals",
) -> EvolutionProposeResultIR:
    """Cluster run telemetry into governed harness-mutation proposal artifacts."""

    root = Path(runs_dir)
    proposal_root = Path(output_dir)
    proposal_root.mkdir(parents=True, exist_ok=True)

    run_dirs = _discover_run_dirs(root)
    signals = [signal for run_dir in run_dirs for signal in _collect_signals(run_dir, root=root)]
    clusters = _cluster_signals(signals)
    if not clusters:
        clusters = [
            TelemetryClusterIR(
                cluster_id="cluster-no-signal",
                signal="no_signal",
                summary="No actionable harness-evolution signals were found.",
                count=0,
            )
        ]

    proposals = [_proposal_for_cluster(cluster, run_dirs) for cluster in clusters]
    proposal_paths: list[str] = []
    for proposal in proposals:
        path = proposal_root / f"{proposal.proposal_id}.json"
        path.write_text(proposal.model_dump_json(indent=2) + "\n", encoding="utf-8")
        proposal_paths.append(path.as_posix())

    result = EvolutionProposeResultIR(
        runs_dir=root.as_posix(),
        output_dir=proposal_root.as_posix(),
        source_run_count=len(run_dirs),
        clusters=clusters,
        proposal_paths=proposal_paths,
        proposals=proposals,
    )
    (proposal_root / "index.json").write_text(
        result.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    return result


def _discover_run_dirs(root: Path) -> list[Path]:
    if not root.exists():
        return []
    if _looks_like_run_dir(root):
        return [root]
    return sorted(path for path in root.rglob("*") if path.is_dir() and _looks_like_run_dir(path))


def _looks_like_run_dir(path: Path) -> bool:
    if (path / "telemetry.jsonl").exists():
        return True
    if (path / "memory_promotions.json").exists() or (path / "success_matrix.json").exists():
        return True
    episode_path = path / "episode.json"
    if not episode_path.exists():
        return False
    payload = _load_json(episode_path)
    return isinstance(payload, dict) and isinstance(payload.get("candidates"), list)


def _collect_signals(run_dir: Path, *, root: Path) -> list[_SignalRecord]:
    run_id = _run_id_for(run_dir)
    signals: list[_SignalRecord] = []
    signals.extend(_collect_telemetry_signals(run_dir, run_id, root=root))
    signals.extend(_collect_episode_signals(run_dir, run_id, root=root))
    signals.extend(_collect_memory_signals(run_dir, run_id, root=root))
    signals.extend(_collect_success_matrix_signals(run_dir, run_id, root=root))
    return signals


def _collect_telemetry_signals(
    run_dir: Path,
    run_id: str,
    *,
    root: Path,
) -> list[_SignalRecord]:
    telemetry_path = run_dir / "telemetry.jsonl"
    records: list[_SignalRecord] = []
    for index, line in enumerate(_iter_jsonl(telemetry_path), start=1):
        event = line.get("event")
        if event == "failure_routed":
            records.append(
                _SignalRecord(
                    signal="tool_failure",
                    run_id=run_id,
                    run_dir=run_dir,
                    summary="A run routed verifier or tool failures into repair.",
                    evidence_ref=f"{_display_path(telemetry_path, root)}:{index}",
                )
            )
        elif event == "repair_attempt_committed":
            records.append(
                _SignalRecord(
                    signal="repair_attempt",
                    run_id=run_id,
                    run_dir=run_dir,
                    summary="A run committed a bounded repair attempt.",
                    evidence_ref=f"{_display_path(telemetry_path, root)}:{index}",
                )
            )
    return records


def _collect_episode_signals(
    run_dir: Path,
    run_id: str,
    *,
    root: Path,
) -> list[_SignalRecord]:
    episode_path = run_dir / "episode.json"
    payload = _load_json(episode_path)
    if not isinstance(payload, dict):
        return []
    records: list[_SignalRecord] = []
    candidates = payload.get("candidates", [])
    if not isinstance(candidates, list):
        return []
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            continue
        review = candidate.get("review")
        evidence = candidate.get("evidence", [])
        evidence_items = evidence if isinstance(evidence, list) else []
        review_passed = isinstance(review, dict) and review.get("verdict") == "pass"
        has_fake_only = any(
            isinstance(item, dict) and item.get("status") == "fake-only" for item in evidence_items
        )
        if review_passed and has_fake_only:
            records.append(
                _SignalRecord(
                    signal="fake_only_evidence",
                    run_id=run_id,
                    run_dir=run_dir,
                    summary="A passing candidate relied on fake-only evidence.",
                    evidence_ref=f"{_display_path(episode_path, root)}#/candidates/{index}",
                )
            )
    return records


def _collect_memory_signals(
    run_dir: Path,
    run_id: str,
    *,
    root: Path,
) -> list[_SignalRecord]:
    promotions_path = run_dir / "memory_promotions.json"
    payload = _load_json(promotions_path)
    if not isinstance(payload, dict):
        return []
    records: list[_SignalRecord] = []
    decisions = payload.get("decisions", [])
    if not isinstance(decisions, list):
        return []
    for index, decision in enumerate(decisions):
        if isinstance(decision, dict) and decision.get("allowed") is False:
            reason = str(decision.get("reason") or "rejected")
            records.append(
                _SignalRecord(
                    signal="memory_rejection",
                    run_id=run_id,
                    run_dir=run_dir,
                    summary=f"Memory promotion was rejected by the write gate: {reason}.",
                    evidence_ref=f"{_display_path(promotions_path, root)}#/decisions/{index}",
                )
            )
    return records


def _collect_success_matrix_signals(
    run_dir: Path,
    run_id: str,
    *,
    root: Path,
) -> list[_SignalRecord]:
    matrix_path = run_dir / "success_matrix.json"
    payload = _load_json(matrix_path)
    if not isinstance(payload, dict):
        return []
    rows = payload.get("rows", [])
    if not isinstance(rows, list):
        return []
    records: list[_SignalRecord] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        prism_result = row.get("prism_result")
        if not isinstance(prism_result, dict):
            continue
        confidence = prism_result.get("evidence_confidence")
        status = prism_result.get("status")
        if status == "weak_success" and confidence in {"fake-only", "weak"}:
            records.append(
                _SignalRecord(
                    signal="fake_only_evidence",
                    run_id=run_id,
                    run_dir=run_dir,
                    summary="Benchmark matrix recorded a weak PRISM success.",
                    evidence_ref=f"{_display_path(matrix_path, root)}#/rows/{index}",
                )
            )
    return records


def _cluster_signals(signals: list[_SignalRecord]) -> list[TelemetryClusterIR]:
    grouped: dict[EvolutionSignal, list[_SignalRecord]] = defaultdict(list)
    for record in signals:
        grouped[record.signal].append(record)
    clusters: list[TelemetryClusterIR] = []
    for signal_name in sorted(grouped):
        records = grouped[signal_name]
        digest = stable_json_hash(
            {
                "signal": signal_name,
                "run_ids": sorted({record.run_id for record in records}),
                "evidence_refs": sorted(record.evidence_ref for record in records),
            }
        )
        clusters.append(
            TelemetryClusterIR(
                cluster_id=f"cluster-{signal_name}-{digest[:10]}",
                signal=signal_name,
                summary=_cluster_summary(signal_name, records),
                count=len(records),
                run_ids=sorted({record.run_id for record in records}),
                evidence_refs=sorted(record.evidence_ref for record in records),
            )
        )
    return clusters


def _cluster_summary(signal: EvolutionSignal, records: list[_SignalRecord]) -> str:
    if signal == "tool_failure":
        return f"{len(records)} tool or verifier failure signal(s) reached repair routing."
    if signal == "repair_attempt":
        return f"{len(records)} bounded repair attempt signal(s) were committed."
    if signal == "fake_only_evidence":
        return f"{len(records)} success signal(s) depended on fake-only or weak evidence."
    if signal == "memory_rejection":
        return f"{len(records)} memory promotion signal(s) were rejected by the write gate."
    return "No actionable harness-evolution signals were found."


def _proposal_for_cluster(
    cluster: TelemetryClusterIR,
    run_dirs: list[Path],
) -> HarnessMutationProposalIR:
    mutation_type, title, summary, targets, contract = _proposal_template(cluster)
    digest = stable_json_hash(
        {
            "signal": cluster.signal,
            "cluster_id": cluster.cluster_id,
            "run_ids": cluster.run_ids,
            "evidence_refs": cluster.evidence_refs,
            "mutation_type": mutation_type,
        }
    )
    return HarnessMutationProposalIR(
        proposal_id=f"evo-{digest[:12]}",
        mutation_type=mutation_type,
        title=title,
        summary=summary,
        source_run_dirs=sorted({path.as_posix() for path in run_dirs}),
        telemetry_clusters=[cluster],
        target_files=targets,
        change_contract=contract,
        regression_commands=[list(command) for command in DEFAULT_REGRESSION_COMMANDS],
        rollback_plan=[
            "Do not apply this proposal automatically.",
            "Review the referenced telemetry and approve a scoped code change before editing.",
            (
                "If the approved change regresses, revert that change and re-run the "
                "listed regressions."
            ),
        ],
        human_approval_required=True,
    )


def _proposal_template(
    cluster: TelemetryClusterIR,
) -> tuple[HarnessMutationType, str, str, list[str], list[str]]:
    signal = cluster.signal
    if signal == "tool_failure":
        return (
            "validator",
            "Tighten failure normalization before repair",
            "Tool failures reached repair routing; evaluate whether normalized failure cards need "
            "more precise stage, anchor, or recurrence metadata.",
            ["src/prism_rtl/eda/failure_normalizer.py", "src/prism_rtl/agents/repair_agent.py"],
            [
                "Any accepted change must preserve typed FailureCardIR output.",
                "New failure routing behavior must include deterministic unit coverage.",
                "Repair attempts must cite the exact failing evidence they intend to address.",
            ],
        )
    if signal == "repair_attempt":
        return (
            "retry_policy",
            "Review bounded repair retry policy",
            "Repair attempts were committed; check whether retry limits, duplicate dispatch keys, "
            "or stale-evidence guards should be tuned.",
            ["src/prism_rtl/harness/team_leader.py", "src/prism_rtl/harness/dispatch_gate.py"],
            [
                "Any accepted change must keep repair bounded by explicit configuration.",
                "Duplicate dispatch prevention must remain deterministic.",
                "Repair telemetry must still record committed and skipped attempts.",
            ],
        )
    if signal == "fake_only_evidence":
        return (
            "tool_flow",
            "Gate fake-only successes before claims",
            "Passing or weak-success runs used fake-only evidence; consider making claim gates "
            "clearer in tool-flow selection, benchmark reports, or memory promotion.",
            [
                "src/prism_rtl/eda/tool_runner.py",
                "src/prism_rtl/experiments/reports.py",
                "src/prism_rtl/memory/write_gate.py",
            ],
            [
                "Fake-only evidence must remain useful for smoke tests but never paper-claimable.",
                "Reports must continue to distinguish weak_success from success.",
                "Memory promotion must stay blocked unless evidence is paper-claimable.",
            ],
        )
    if signal == "memory_rejection":
        return (
            "memory_gate",
            "Inspect rejected memory promotion patterns",
            "Memory promotion proposals were rejected; review whether write-gate notes or curator "
            "inputs should explain rejections more clearly.",
            ["src/prism_rtl/memory/write_gate.py", "src/prism_rtl/agents/memory_curator.py"],
            [
                "Inference mode must never write memory.",
                "Train-mode promotions must keep frozen-version lineage.",
                "Rejected decisions must remain auditable in memory_promotions.json.",
            ],
        )
    return (
        "no_op",
        "No harness mutation proposed",
        "No actionable telemetry cluster was found; no harness change should be applied.",
        [],
        [
            "Collect more run telemetry before mutating harness behavior.",
            "Keep proposal generation side-effect free except for ignored proposal artifacts.",
        ],
    )


def _run_id_for(run_dir: Path) -> str:
    for artifact in ("episode.json", "memory_promotions.json", "success_matrix.json"):
        payload = _load_json(run_dir / artifact)
        if isinstance(payload, dict) and isinstance(payload.get("run_id"), str):
            return cast(str, payload["run_id"])
    return run_dir.name


def _load_json(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _iter_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            records.append(payload)
    return records


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()
