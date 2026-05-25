from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from prism_rtl.ir.base import PrismBaseModel, sha256_file


class RunWorkspace:
    def __init__(self, root: Path, run_id: str) -> None:
        self.root = root
        self.run_id = run_id
        self.path = root / run_id
        self.candidates_path = self.path / "candidates"

    @classmethod
    def create(cls, run_root: Path, run_id: str | None = None) -> RunWorkspace:
        selected_run_id = run_id or uuid.uuid4().hex[:12]
        workspace = cls(run_root, selected_run_id)
        workspace.candidates_path.mkdir(parents=True, exist_ok=True)
        return workspace

    def candidate_dir(self, candidate_id: str) -> Path:
        path = self.candidates_path / candidate_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def write_json(
        self, relative_path: str, value: PrismBaseModel | dict[str, Any] | list[Any]
    ) -> Path:
        path = self.path / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload: Any
        if isinstance(value, PrismBaseModel):
            payload = value.model_dump(mode="json", exclude_none=False)
        else:
            payload = value
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def append_jsonl(self, relative_path: str, value: dict[str, Any]) -> Path:
        path = self.path / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(value, sort_keys=True, default=str) + "\n")
        return path

    def write_text(self, relative_path: str, value: str) -> Path:
        path = self.path / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        return path

    def artifact_hash(self, relative_path: str) -> str:
        return sha256_file(self.path / relative_path)
