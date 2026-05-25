from __future__ import annotations

from prism_rtl.ir.episode import CandidateEpisodeIR
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.ir.transaction import HarnessStateIR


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
        max_gate = episode.evidence[-1].gate_level if episode.evidence else "none"
        notes = "; ".join(review.notes) if review is not None else ""
        lines.append(
            f"| `{episode.candidate_id}` | `{verdict}` | `{confidence}` | `{max_gate}` | {notes} |"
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
        path = artifact.get("path") or artifact.get("files", [{}])[0].get("path", "<unknown>")
        lines.append(f"- `{path}`")
    return "\n".join(lines) + "\n"
