from __future__ import annotations

from typing import Literal

from prism_rtl.ir.base import PrismBaseModel

AnchorKind = Literal[
    "file",
    "artifact",
    "ir_field",
    "rtl",
    "verification",
    "evidence",
    "benchmark_case",
]


class ArtifactAnchorIR(PrismBaseModel):
    kind: AnchorKind
    anchor: str
    hash: str
    path: str | None = None
    producer: str
    stage: str
    semantic_anchor: str | None = None
