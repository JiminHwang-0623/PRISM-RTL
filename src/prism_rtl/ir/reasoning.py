from __future__ import annotations

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class ReasoningArtifactIR(PrismBaseModel):
    artifact_id: str
    producer: str
    stage: str
    path: str
    input_anchors: list[str] = Field(default_factory=list)
    executable_command: list[str] = Field(default_factory=list)
    expected_outputs: list[str] = Field(default_factory=list)
    failure_behavior: str = "record_failure_card"
