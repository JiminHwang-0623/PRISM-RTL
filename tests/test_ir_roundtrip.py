from __future__ import annotations

import pytest
from pydantic import ValidationError

from prism_rtl.harness.task_loader import load_task
from prism_rtl.ir.task import ProgramTaskIR


def test_task_manifest_roundtrip() -> None:
    task = load_task("examples/gcd/task.yaml")

    encoded = task.model_dump_json()
    decoded = ProgramTaskIR.model_validate_json(encoded)

    assert decoded.task_id == "gcd"
    assert decoded.reference.hash is not None
    assert decoded.hardware_contract.top_module == "prism_gcd"


def test_ir_forbids_extra_fields() -> None:
    payload = load_task("examples/gcd/task.yaml").model_dump(mode="json")
    payload["private_note"] = "not public schema"

    with pytest.raises(ValidationError):
        ProgramTaskIR.model_validate(payload)
