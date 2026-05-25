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
            *_evidence_scope_lines(episodes),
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


def _evidence_scope_lines(episodes: list[CandidateEpisodeIR]) -> list[str]:
    evidence = [item for episode in episodes for item in episode.evidence]
    if not evidence:
        return [
            "No tool evidence was recorded for this run. Treat the report as planning-only.",
        ]

    lines: list[str] = []
    fake_items = [item for item in evidence if item.status == "fake-only"]
    current_real_items = [
        item
        for item in evidence
        if item.tool_flow != "fake" and item.status in {"current", "paper-claimable"}
    ]
    skipped_items = [item for item in evidence if item.status == "skipped"]
    paper_items = [item for item in evidence if item.status == "paper-claimable"]

    if fake_items:
        lines.append(
            "Fake tool evidence validates harness plumbing only. It is not "
            "hardware-correctness evidence and must not be used as paper-claimable proof."
        )
    if current_real_items:
        scopes = sorted(
            {f"{item.tool_flow}:{item.tool_name}@{item.gate_level}" for item in current_real_items}
        )
        lines.append(
            "Current non-fake tool evidence is present for "
            f"{', '.join(f'`{scope}`' for scope in scopes)}."
        )
        if not paper_items:
            lines.append(
                "Treat claims only up to the reported gate level. Weak open/commercial "
                "evidence is useful run evidence, but not paper-claimable PPA or timing proof."
            )
    if paper_items:
        paper_scopes = sorted(
            {f"{item.tool_flow}:{item.tool_name}@{item.gate_level}" for item in paper_items}
        )
        lines.append(
            "Paper-claimable evidence is present for "
            f"{', '.join(f'`{scope}`' for scope in paper_scopes)}."
        )
    if skipped_items:
        skipped_scopes = sorted(
            {f"{item.tool_flow}:{item.tool_name}@{item.gate_level}" for item in skipped_items}
        )
        lines.append(
            "Skipped evidence is recorded for "
            f"{', '.join(f'`{scope}`' for scope in skipped_scopes)}; skipped gates do not "
            "extend the max verified gate."
        )
    return lines


def _max_current_gate(evidence: list[ToolRunEvidenceIR]) -> str:
    gates: list[str] = [
        item.gate_level for item in evidence if item.status not in {"skipped", "stale"}
    ]
    return max(
        gates or ["none"], key=lambda gate: GATE_ORDER.index(gate) if gate in GATE_ORDER else 0
    )
