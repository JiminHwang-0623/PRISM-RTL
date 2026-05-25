from __future__ import annotations

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.program import LoopNestIR, MemoryAccessIR, ProgramAnalysisIR


class DirectRTLFileIR(PrismBaseModel):
    path: str
    content: str


class DirectRTLModelOutputIR(PrismBaseModel):
    """Provider-facing single-shot RTL baseline output."""

    candidate_id: str
    top_module: str
    files: list[DirectRTLFileIR] = Field(min_length=1)
    notes: list[str] = Field(default_factory=list)


class SourceHashEntryIR(PrismBaseModel):
    path: str
    sha256: str


class ProgramAnalysisModelOutputIR(PrismBaseModel):
    """Provider-facing ProgramAnalysis shape that avoids arbitrary JSON object maps."""

    task_id: str
    language: str
    source_hashes: list[SourceHashEntryIR] = Field(default_factory=list)
    control_flow: list[str] = Field(default_factory=list)
    dataflow: list[str] = Field(default_factory=list)
    loop_nests: list[LoopNestIR] = Field(default_factory=list)
    dependency_graph: list[str] = Field(default_factory=list)
    memory_accesses: list[MemoryAccessIR] = Field(default_factory=list)
    parallelization_opportunities: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)

    @classmethod
    def from_program_analysis(cls, analysis: ProgramAnalysisIR) -> ProgramAnalysisModelOutputIR:
        return cls(
            schema_version=analysis.schema_version,
            task_id=analysis.task_id,
            language=analysis.language,
            source_hashes=[
                SourceHashEntryIR(path=path, sha256=sha256)
                for path, sha256 in sorted(analysis.source_hashes.items())
            ],
            control_flow=analysis.control_flow,
            dataflow=analysis.dataflow,
            loop_nests=analysis.loop_nests,
            dependency_graph=analysis.dependency_graph,
            memory_accesses=analysis.memory_accesses,
            parallelization_opportunities=analysis.parallelization_opportunities,
            assumptions=analysis.assumptions,
        )

    def to_program_analysis(self) -> ProgramAnalysisIR:
        return ProgramAnalysisIR(
            schema_version=self.schema_version,
            task_id=self.task_id,
            language=self.language,
            source_hashes={entry.path: entry.sha256 for entry in self.source_hashes},
            control_flow=self.control_flow,
            dataflow=self.dataflow,
            loop_nests=self.loop_nests,
            dependency_graph=self.dependency_graph,
            memory_accesses=self.memory_accesses,
            parallelization_opportunities=self.parallelization_opportunities,
            assumptions=self.assumptions,
        )
