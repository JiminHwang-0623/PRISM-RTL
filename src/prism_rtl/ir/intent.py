from __future__ import annotations

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class HardwareIntentIR(PrismBaseModel):
    """Compact user intent before PRISM resolves a full hardware contract."""

    target_technology: str | None = None
    target_frequency_mhz: float | None = Field(default=None, gt=0)
    latency_goal_cycles: int | None = Field(default=None, ge=0)
    throughput_goal: str | None = None
    interface_preference: str | None = None
    reset_preference: str | None = None
    area_priority: str | None = None
    evidence_targets: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
