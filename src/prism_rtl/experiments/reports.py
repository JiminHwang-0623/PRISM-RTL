from __future__ import annotations

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class SuccessMatrixRowIR(PrismBaseModel):
    case_id: str
    prior_status: str = "not_reported"
    direct_baseline_status: str = "not_attempted"
    prism_status: str = "not_attempted"
    max_gate: str = "none"
    comparison_class: list[str] = Field(default_factory=list)
