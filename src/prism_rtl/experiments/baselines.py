from __future__ import annotations

from typing import Literal

from prism_rtl.ir.base import PrismBaseModel


class BaselineResultIR(PrismBaseModel):
    case_id: str
    baseline: Literal[
        "direct_prompt", "natural_language_spec", "program_to_hls", "prism_without_plan"
    ]
    status: Literal["success", "failure", "weak_success", "not_attempted"]
    max_gate: str = "none"
    notes: str = ""
