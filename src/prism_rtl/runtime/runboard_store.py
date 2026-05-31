from __future__ import annotations

from pathlib import Path

from prism_rtl.ir.runboard import RunBoardIR


class RunBoardStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path_for(self, run_id: str) -> Path:
        return self.root / run_id / "runboard.json"

    def save(self, runboard: RunBoardIR) -> Path:
        path = self.path_for(runboard.run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(runboard.model_dump_json(indent=2), encoding="utf-8")
        return path

    def load(self, run_id: str) -> RunBoardIR:
        path = self.path_for(run_id)
        return RunBoardIR.model_validate_json(path.read_text(encoding="utf-8"))
