from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Literal

import pytest

from prism_rtl.agents.microarchitecture_planner import DeterministicMicroarchitecturePlanner
from prism_rtl.agents.program_analyzer import DeterministicProgramAnalyzer
from prism_rtl.config import RunConfig
from prism_rtl.eda.tool_runner import ToolAdapter, tool_config_hash
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.team_leader import TeamLeader
from prism_rtl.ir.artifacts import RTLArtifactIR
from prism_rtl.ir.base import sha256_text, utc_now
from prism_rtl.ir.episode import CandidateEpisodeIR, CandidateReviewIR, MemoryProposalIR
from prism_rtl.ir.evidence import ToolRunEvidenceIR
from prism_rtl.ir.verification import VerificationPlanIR
from prism_rtl.memory.models import MemoryWriteDecisionIR
from prism_rtl.memory.sqlite_store import MemoryStore
from prism_rtl.memory.write_gate import MemoryWriteGate


def test_memory_write_gate_requires_paper_claimable_passing_episode() -> None:
    proposal = _proposal()
    gate = MemoryWriteGate()

    accepted = gate.decide(proposal, [_episode()])
    fake_only = gate.decide(
        proposal,
        [_episode(evidence_confidence="fake-only", evidence_status="fake-only")],
    )
    failed = gate.decide(proposal, [_episode(verdict="fail")])
    missing_support = gate.decide(
        proposal.model_copy(update={"supporting_evidence": []}), [_episode()]
    )

    assert accepted.allowed is True
    assert accepted.reason == "accepted_paper_claimable_train_evidence"
    assert fake_only.allowed is False
    assert fake_only.reason == "evidence_is_not_paper_claimable"
    assert failed.allowed is False
    assert failed.reason == "source_episode_did_not_pass"
    assert missing_support.allowed is False
    assert missing_support.reason == "missing_supporting_evidence"


def test_memory_store_creates_frozen_versions_from_accepted_decisions(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.sqlite")
    proposal = _proposal()
    decision = MemoryWriteDecisionIR(
        proposal_id=proposal.proposal_id,
        source_episode_id=proposal.source_episode_id,
        allowed=True,
        reason="accepted_paper_claimable_train_evidence",
        review_verdict="pass",
        evidence_confidence="paper-claimable",
        supporting_evidence=proposal.supporting_evidence,
    )

    base = store.ensure_base_version()
    promoted = store.promote(
        run_id="run",
        parent_version_id=base.id,
        proposals=[proposal],
        decisions=[decision],
        label="train:run",
    )

    assert base.id == 1
    assert promoted is not None
    assert promoted.id == 2
    assert promoted.parent_id == base.id
    assert promoted.frozen is True
    snapshot = store.load_version(promoted.id)
    assert snapshot.items[0].proposal_id == proposal.proposal_id
    assert [version.id for version in store.list_versions()] == [1, 2]


def test_memory_store_migrates_legacy_version_table(tmp_path: Path) -> None:
    memory_db = tmp_path / "legacy.sqlite"
    with sqlite3.connect(memory_db) as conn:
        conn.execute(
            "create table memory_versions "
            "(id integer primary key autoincrement, label text not null, "
            "created_at text default current_timestamp)"
        )
        conn.execute("insert into memory_versions (label) values (?)", ("legacy",))

    versions = MemoryStore(memory_db).list_versions()

    assert versions[0].label == "legacy"
    assert versions[0].frozen is True
    assert versions[0].notes == []


def test_train_mode_records_rejected_fake_only_memory_proposals(tmp_path: Path) -> None:
    task = load_task("examples/fir_16tap/task.yaml")
    memory_db = tmp_path / "memory.sqlite"
    config = RunConfig(
        provider="fake",
        model="deterministic",
        dry_run=True,
        run_root=str(tmp_path / "runs"),
        max_candidates=1,
        mode="train",
        memory_db=memory_db.as_posix(),
    )

    result = TeamLeader(config).run(task)

    payload = json.loads(Path(result.memory_promotions_path or "").read_text(encoding="utf-8"))
    versions = MemoryStore(memory_db).list_versions()
    assert result.verdict == "pass"
    assert payload["promoted_version_id"] is None
    assert payload["decisions"][0]["allowed"] is False
    assert payload["decisions"][0]["reason"] == "evidence_is_not_paper_claimable"
    assert [version.label for version in versions] == ["base-empty"]


def test_train_mode_promotes_paper_claimable_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = PaperClaimableAdapter()
    monkeypatch.setattr("prism_rtl.harness.team_leader.adapter_for", lambda config: adapter)
    task = load_task("examples/gcd/task.yaml")
    memory_db = tmp_path / "memory.sqlite"
    config = RunConfig(
        provider="fake",
        model="deterministic",
        dry_run=True,
        run_root=str(tmp_path / "runs"),
        max_candidates=1,
        max_repairs=0,
        mode="train",
        memory_db=memory_db.as_posix(),
    )

    result = TeamLeader(config).run(task)

    payload = json.loads(Path(result.memory_promotions_path or "").read_text(encoding="utf-8"))
    store = MemoryStore(memory_db)
    versions = store.list_versions()
    assert result.verdict == "pass"
    assert payload["promoted_version_id"] == 2
    assert payload["decisions"][0]["allowed"] is True
    assert [version.id for version in versions] == [1, 2]
    assert store.load_version(2).items[0].source_episode_id.startswith(result.run_id)


def test_inference_mode_loads_frozen_memory_without_promoting(tmp_path: Path) -> None:
    task = load_task("examples/gcd/task.yaml")
    memory_db = tmp_path / "memory.sqlite"
    store = MemoryStore(memory_db)
    base = store.ensure_base_version()
    config = RunConfig(
        provider="fake",
        model="deterministic",
        dry_run=True,
        run_root=str(tmp_path / "runs"),
        max_candidates=1,
        mode="inference",
        memory_db=memory_db.as_posix(),
        memory_version=base.id,
    )

    result = TeamLeader(config).run(task)

    snapshot = json.loads(Path(result.memory_snapshot_path or "").read_text(encoding="utf-8"))
    assert snapshot["version"]["id"] == base.id
    assert result.memory_promotions_path is None
    assert [version.id for version in store.list_versions()] == [base.id]


class PaperClaimableAdapter(ToolAdapter):
    name = "paper-claimable-test-tool"
    tool_flow = "fake"

    def run(
        self,
        *,
        run_id: str,
        candidate_id: str,
        rtl: RTLArtifactIR,
        verification: VerificationPlanIR,
        config: RunConfig,
    ) -> list[ToolRunEvidenceIR]:
        _ = rtl
        now = utc_now()
        log_digest = sha256_text(f"{run_id}:{candidate_id}:paper")
        return [
            ToolRunEvidenceIR(
                run_id=run_id,
                candidate_id=candidate_id,
                tool_flow="fake",
                tool_name=self.name,
                gate_level="sim_gold",
                command=[self.name, candidate_id],
                cwd=".",
                timeout_seconds=config.timeout_seconds,
                return_code=0,
                verdict="pass",
                status="paper-claimable",
                started_at=now,
                completed_at=now,
                contract_hash=verification.contract_hash,
                tool_config_hash=tool_config_hash(config),
                environment_fingerprint=_fake_adapter_fingerprint(self.name),
                log_digest=log_digest,
            )
        ]


def _proposal() -> MemoryProposalIR:
    return MemoryProposalIR(
        proposal_id="memory-run-cand",
        source_episode_id="run:cand",
        pattern_kind="microarchitecture",
        summary="Use staged datapath with explicit verification evidence.",
        supporting_evidence=["digest"],
    )


def _fake_adapter_fingerprint(tool_name: str) -> dict[str, str]:
    return {
        "tool_flow": "fake",
        "tool_name": tool_name,
        "tool_available": "true",
        "tool_path_kind": "built-in",
        "tool_path_sha256": sha256_text("built-in"),
        "python_version": "3.11.0",
        "platform_system": "Linux",
        "platform_machine": "x86_64",
    }


def _episode(
    *,
    verdict: Literal["pass", "fail", "skip"] = "pass",
    evidence_confidence: Literal["fake-only", "weak", "paper-claimable"] = "paper-claimable",
    evidence_status: Literal["current", "stale", "skipped", "fake-only", "paper-claimable"] = (
        "paper-claimable"
    ),
) -> CandidateEpisodeIR:
    task = load_task("examples/gcd/task.yaml")
    analysis = DeterministicProgramAnalyzer().analyze(task)
    plan = DeterministicMicroarchitecturePlanner().plan(task, analysis)[0]
    return CandidateEpisodeIR(
        run_id="run",
        candidate_id="cand",
        analysis=analysis,
        plan=plan,
        evidence=[
            ToolRunEvidenceIR(
                run_id="run",
                candidate_id="cand",
                tool_flow="fake",
                tool_name="test-tool",
                gate_level="sim_gold",
                command=["test-tool"],
                cwd=".",
                timeout_seconds=1,
                verdict="pass",
                status=evidence_status,
                log_digest="digest",
            )
        ],
        review=CandidateReviewIR(
            candidate_id="cand",
            verdict=verdict,
            evidence_confidence=evidence_confidence,
        ),
    )
