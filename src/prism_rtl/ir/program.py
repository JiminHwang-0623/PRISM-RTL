from __future__ import annotations

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class LoopNestIR(PrismBaseModel):
    loop_id: str
    source: str
    trip_count: int | None = Field(default=None, ge=0)
    carried_dependencies: list[str] = Field(default_factory=list)
    parallelizable: bool = False


class MemoryAccessIR(PrismBaseModel):
    name: str
    access_kind: str
    pattern: str
    ports_required: int = Field(default=1, ge=1)


class ProgramAnalysisIR(PrismBaseModel):
    task_id: str
    language: str
    source_hashes: dict[str, str]
    control_flow: list[str] = Field(default_factory=list)
    dataflow: list[str] = Field(default_factory=list)
    loop_nests: list[LoopNestIR] = Field(default_factory=list)
    dependency_graph: list[str] = Field(default_factory=list)
    memory_accesses: list[MemoryAccessIR] = Field(default_factory=list)
    parallelization_opportunities: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
