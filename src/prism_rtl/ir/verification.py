from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from prism_rtl.ir.artifacts import ArtifactReferenceIR
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.evidence import GateLevel


class GoldenVectorIR(PrismBaseModel):
    vector_id: str
    inputs: dict[str, Any]
    expected_outputs: dict[str, Any]
    latency_cycles: int | None = Field(default=None, ge=0)


class VerificationPlanIR(PrismBaseModel):
    candidate_id: str
    contract_hash: str = ""
    golden_vectors: list[GoldenVectorIR] = Field(default_factory=list)
    scoreboard_mode: Literal["cycle_exact", "latency_window", "transactional"] = "transactional"
    assertions: list[ArtifactReferenceIR] = Field(default_factory=list)
    testbenches: list[ArtifactReferenceIR] = Field(default_factory=list)
    coverage_goals: list[str] = Field(default_factory=list)
    gate_order: list[GateLevel] = Field(default_factory=lambda: _default_gate_order())


def _default_gate_order() -> list[GateLevel]:
    return ["parse", "compile", "elaborate", "sim_gold"]
