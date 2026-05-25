from __future__ import annotations

from typing import Literal

from prism_rtl.ir.base import PrismBaseModel


class LeakageMetadataIR(PrismBaseModel):
    case_id: str
    exposure_risk: Literal["unknown", "low", "medium", "high"] = "unknown"
    known_public_rtl: bool = False
    notes: str = ""
