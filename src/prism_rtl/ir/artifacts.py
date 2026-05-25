from __future__ import annotations

from typing import Literal

from pydantic import Field

from prism_rtl.ir.anchors import ArtifactAnchorIR
from prism_rtl.ir.base import PrismBaseModel

ArtifactKind = Literal[
    "reference_program",
    "rtl",
    "testbench",
    "assertion",
    "golden_vector",
    "script",
    "report",
    "tool_log",
]


class ArtifactReferenceIR(PrismBaseModel):
    kind: ArtifactKind
    path: str
    sha256: str
    producer: str
    stage: str
    anchor: ArtifactAnchorIR | None = None


class RTLArtifactIR(PrismBaseModel):
    candidate_id: str
    top_module: str
    files: list[ArtifactReferenceIR]
    interfaces: list[str] = Field(default_factory=list)
    hierarchy: list[str] = Field(default_factory=list)
    synthesis_assumptions: list[str] = Field(default_factory=list)
