from __future__ import annotations

import sqlite3
from pathlib import Path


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
                "created_at text default current_timestamp)"
            )

    def versions(self) -> list[tuple[int, str]]:
        if not self.path.exists():
            return []
        with sqlite3.connect(self.path) as conn:
            return list(conn.execute("select id, label from memory_versions order by id"))
