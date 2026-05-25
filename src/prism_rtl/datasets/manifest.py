from __future__ import annotations

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class BenchmarkSourceIR(PrismBaseModel):
    url: str
    license_note: str
    citation: str
    priority: int = Field(ge=1)
    selected: list[str] = Field(default_factory=list)


class BenchmarkSourcesIR(PrismBaseModel):
    clone_root: str
    sources: dict[str, BenchmarkSourceIR]
