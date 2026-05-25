from __future__ import annotations

from pathlib import Path

from prism_rtl.ir.anchors import ArtifactAnchorIR
from prism_rtl.ir.base import PrismBaseModel, sha256_file


def file_anchor(
    path: Path, *, producer: str, stage: str, semantic_anchor: str | None = None
) -> ArtifactAnchorIR:
    digest = sha256_file(path)
    return ArtifactAnchorIR(
        kind="file",
        anchor=f"{path.as_posix()}@{digest}",
        hash=digest,
        path=path.as_posix(),
        producer=producer,
        stage=stage,
        semantic_anchor=semantic_anchor,
    )


def ir_anchor(
    name: str,
    value: PrismBaseModel,
    *,
    producer: str,
    stage: str,
    semantic_anchor: str | None = None,
) -> ArtifactAnchorIR:
    digest = value.stable_hash()
    return ArtifactAnchorIR(
        kind="ir_field",
        anchor=name,
        hash=digest,
        producer=producer,
        stage=stage,
        semantic_anchor=semantic_anchor,
    )
