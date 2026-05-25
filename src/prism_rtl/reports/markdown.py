from __future__ import annotations

from prism_rtl.ir.episode import CandidateEpisodeIR
from prism_rtl.ir.evidence import ToolRunEvidenceIR
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.ir.transaction import HarnessStateIR

GATE_ORDER = [
    "none",
    "parse",
    "compile",
    "elaborate",
    "sim_gold",
    "assert",
    "synth",
    "equiv",
    "timing",
    "ppa_target",
]


def render_run_report(
    task: ProgramTaskIR, state: HarnessStateIR, episodes: list[CandidateEpisodeIR]
) -> str:
    lines = [
        f"# PRISM-RTL Run Report: {task.task_id}",
        "",
        f"- Run ID: `{state.run_id}`",
        f"- Task: `{task.name}`",
        f"- Harness state hash: `{state.state_hash}`",
        f"- Program analysis accepted: `{state.accepted_analysis is not None}`",
        f"- Candidates: `{len(episodes)}`",
        "",
        "## Candidate Verdicts",
        "",
        "| Candidate | Verdict | Evidence confidence | Max gate | Notes |",
        "| --- | --- | --- | --- | --- |",
    ]
    for episode in episodes:
        review = episode.review
        verdict = review.verdict if review is not None else "skip"
        confidence = review.evidence_confidence if review is not None else "weak"
        max_gate = _max_current_gate(episode.evidence)
        notes = "; ".join(review.notes) if review is not None else ""
        lines.append(
            f"| `{episode.candidate_id}` | `{verdict}` | `{confidence}` | `{max_gate}` | {notes} |"
        )
    repairs = [repair for episode in episodes for repair in episode.repair_attempts]
    if repairs:
        lines.extend(
            [
                "",
                "## Repair Attempts",
                "",
                "| Candidate | Attempt | Blamed stage | Actions |",
                "| --- | --- | --- | --- |",
            ]
        )
        for repair in repairs:
            actions = "; ".join(repair.actions)
            lines.append(
                f"| `{repair.candidate_id}` | `{repair.attempt_index}` | "
                f"`{repair.blamed_stage}` | {actions} |"
            )
    lines.extend(
        [
            "",
            "## Evidence Scope",
            "",
            "Fake tool evidence validates harness plumbing only. It is not "
            "hardware-correctness evidence and must not be used as paper-claimable proof.",
            "",
            "## Artifacts",
            "",
        ]
    )
    for artifact in state.artifacts:
        for path in _artifact_paths(artifact):
            lines.append(f"- `{path}`")
    return "\n".join(lines) + "\n"


def _artifact_paths(artifact: dict[str, object]) -> list[str]:
    direct_path = artifact.get("path")
    if isinstance(direct_path, str):
        return [direct_path]

    paths: list[str] = []
    for key in ("files", "testbenches", "assertions"):
        entries = artifact.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                paths.append(entry["path"])
    return paths or ["<unknown>"]


def _max_current_gate(evidence: list[ToolRunEvidenceIR]) -> str:
    gates: list[str] = [
        item.gate_level for item in evidence if item.status not in {"skipped", "stale"}
    ]
    return max(
        gates or ["none"], key=lambda gate: GATE_ORDER.index(gate) if gate in GATE_ORDER else 0
    )
