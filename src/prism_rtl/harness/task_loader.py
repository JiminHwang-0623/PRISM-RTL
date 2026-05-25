from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from prism_rtl.ir.base import sha256_file
from prism_rtl.ir.task import ProgramTaskIR


def load_task(path: str | Path) -> ProgramTaskIR:
    task_path = Path(path)
    with task_path.open("r", encoding="utf-8") as handle:
        data: dict[str, Any] = yaml.safe_load(handle) or {}

    root = task_path.parent.resolve()
    data["root"] = str(root)
    reference = data.setdefault("reference", {})
    reference_path = root / reference["path"]
    if reference_path.exists():
        reference["hash"] = sha256_file(reference_path)
    return ProgramTaskIR.model_validate(data)
