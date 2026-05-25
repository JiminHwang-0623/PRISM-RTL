from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Literal, cast

from prism_rtl.ir.episode import MemoryProposalIR
from prism_rtl.memory.models import (
    MemoryItemIR,
    MemorySnapshotIR,
    MemoryVersionIR,
    MemoryWriteDecisionIR,
)


class MemoryStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "create table if not exists memory_versions "
                "(id integer primary key autoincrement, "
                "label text not null, "
                "parent_id integer, "
                "source_run_id text, "
                "created_at text default current_timestamp, "
                "frozen integer not null default 1, "
                "item_count integer not null default 0, "
                "accepted_count integer not null default 0, "
                "rejected_count integer not null default 0, "
                "notes_json text not null default '[]')"
            )
            conn.execute(
                "create table if not exists memory_items "
                "(id integer primary key autoincrement, "
                "version_id integer not null, "
                "proposal_id text not null, "
                "source_episode_id text not null, "
                "pattern_kind text not null, "
                "summary text not null, "
                "supporting_evidence_json text not null, "
                "promotion_gate text not null, "
                "foreign key(version_id) references memory_versions(id))"
            )
            conn.execute(
                "create table if not exists memory_write_decisions "
                "(id integer primary key autoincrement, "
                "run_id text not null, "
                "proposal_id text not null, "
                "source_episode_id text not null, "
                "allowed integer not null, "
                "reason text not null, "
                "review_verdict text, "
                "evidence_confidence text, "
                "supporting_evidence_json text not null, "
                "created_at text default current_timestamp)"
            )
            _ensure_columns(
                conn,
                "memory_versions",
                {
                    "parent_id": "parent_id integer",
                    "source_run_id": "source_run_id text",
                    "frozen": "frozen integer not null default 1",
                    "item_count": "item_count integer not null default 0",
                    "accepted_count": "accepted_count integer not null default 0",
                    "rejected_count": "rejected_count integer not null default 0",
                    "notes_json": "notes_json text not null default '[]'",
                },
            )

    def ensure_base_version(self) -> MemoryVersionIR:
        self.initialize()
        existing = self.list_versions()
        if existing:
            return existing[0]
        with self._connect() as conn:
            cursor = conn.execute(
                "insert into memory_versions "
                "(label, parent_id, source_run_id, frozen, item_count, accepted_count, "
                "rejected_count, notes_json) values (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "base-empty",
                    None,
                    None,
                    1,
                    0,
                    0,
                    0,
                    json.dumps(["Initial frozen empty memory version."]),
                ),
            )
            version_id = _lastrowid(cursor)
        return self.load_version(version_id).version

    def list_versions(self) -> list[MemoryVersionIR]:
        if not self.path.exists():
            return []
        self.initialize()
        with self._connect() as conn:
            rows = conn.execute(
                "select id, label, parent_id, source_run_id, created_at, frozen, item_count, "
                "accepted_count, rejected_count, notes_json "
                "from memory_versions order by id"
            ).fetchall()
        return [_version_from_row(row) for row in rows]

    def versions(self) -> list[tuple[int, str]]:
        return [(version.id, version.label) for version in self.list_versions()]

    def latest_version(self) -> MemoryVersionIR:
        versions = self.list_versions()
        if versions:
            return versions[-1]
        return self.ensure_base_version()

    def load_version(self, version_id: int) -> MemorySnapshotIR:
        if not self.path.exists():
            raise KeyError(f"Memory version {version_id} does not exist.")
        with self._connect() as conn:
            version_row = conn.execute(
                "select id, label, parent_id, source_run_id, created_at, frozen, item_count, "
                "accepted_count, rejected_count, notes_json "
                "from memory_versions where id = ?",
                (version_id,),
            ).fetchone()
            if version_row is None:
                raise KeyError(f"Memory version {version_id} does not exist.")
            item_rows = conn.execute(
                "select version_id, proposal_id, source_episode_id, pattern_kind, summary, "
                "supporting_evidence_json, promotion_gate "
                "from memory_items where version_id = ? order by id",
                (version_id,),
            ).fetchall()
        return MemorySnapshotIR(
            version=_version_from_row(version_row),
            items=[_item_from_row(row) for row in item_rows],
        )

    def record_decisions(self, run_id: str, decisions: list[MemoryWriteDecisionIR]) -> None:
        if not decisions:
            return
        self.initialize()
        with self._connect() as conn:
            conn.executemany(
                "insert into memory_write_decisions "
                "(run_id, proposal_id, source_episode_id, allowed, reason, review_verdict, "
                "evidence_confidence, supporting_evidence_json) "
                "values (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        run_id,
                        decision.proposal_id,
                        decision.source_episode_id,
                        int(decision.allowed),
                        decision.reason,
                        decision.review_verdict,
                        decision.evidence_confidence,
                        json.dumps(decision.supporting_evidence),
                    )
                    for decision in decisions
                ],
            )

    def promote(
        self,
        *,
        run_id: str,
        parent_version_id: int,
        proposals: list[MemoryProposalIR],
        decisions: list[MemoryWriteDecisionIR],
        label: str,
    ) -> MemoryVersionIR | None:
        accepted_ids = {decision.proposal_id for decision in decisions if decision.allowed}
        accepted = [proposal for proposal in proposals if proposal.proposal_id in accepted_ids]
        if not accepted:
            return None

        self.initialize()
        with self._connect() as conn:
            cursor = conn.execute(
                "insert into memory_versions "
                "(label, parent_id, source_run_id, frozen, item_count, accepted_count, "
                "rejected_count, notes_json) values (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    label,
                    parent_version_id,
                    run_id,
                    1,
                    len(accepted),
                    len(accepted_ids),
                    len(decisions) - len(accepted_ids),
                    json.dumps(
                        ["Created by MemoryWriteGate from paper-claimable train-mode evidence."]
                    ),
                ),
            )
            version_id = _lastrowid(cursor)
            conn.executemany(
                "insert into memory_items "
                "(version_id, proposal_id, source_episode_id, pattern_kind, summary, "
                "supporting_evidence_json, promotion_gate) values (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        version_id,
                        proposal.proposal_id,
                        proposal.source_episode_id,
                        proposal.pattern_kind,
                        proposal.summary,
                        json.dumps(proposal.supporting_evidence),
                        proposal.promotion_gate,
                    )
                    for proposal in accepted
                ],
            )
        return self.load_version(version_id).version

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn


def _version_from_row(row: sqlite3.Row) -> MemoryVersionIR:
    return MemoryVersionIR(
        id=int(row["id"]),
        label=str(row["label"]),
        parent_id=int(row["parent_id"]) if row["parent_id"] is not None else None,
        source_run_id=str(row["source_run_id"]) if row["source_run_id"] is not None else None,
        created_at=str(row["created_at"]),
        frozen=bool(row["frozen"]),
        item_count=int(row["item_count"]),
        accepted_count=int(row["accepted_count"]),
        rejected_count=int(row["rejected_count"]),
        notes=list(json.loads(str(row["notes_json"]))),
    )


def _item_from_row(row: sqlite3.Row) -> MemoryItemIR:
    promotion_gate = cast(Literal["manual_review", "regression_suite"], str(row["promotion_gate"]))
    return MemoryItemIR(
        version_id=int(row["version_id"]),
        proposal_id=str(row["proposal_id"]),
        source_episode_id=str(row["source_episode_id"]),
        pattern_kind=str(row["pattern_kind"]),
        summary=str(row["summary"]),
        supporting_evidence=list(json.loads(str(row["supporting_evidence_json"]))),
        promotion_gate=promotion_gate,
    )


def _lastrowid(cursor: sqlite3.Cursor) -> int:
    if cursor.lastrowid is None:
        raise RuntimeError("SQLite did not return a row id for memory version creation.")
    return int(cursor.lastrowid)


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {str(row[1]) for row in conn.execute(f"pragma table_info({table})")}
    for name, ddl in columns.items():
        if name not in existing:
            conn.execute(f"alter table {table} add column {ddl}")
