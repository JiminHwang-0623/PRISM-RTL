from __future__ import annotations

from typing import Protocol

from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.artifacts import RTLArtifactIR
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanIR
from prism_rtl.ir.program import ProgramAnalysisIR
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.ir.verification import VerificationPlanIR


class ProgramAnalyzerContract(Protocol):
    def analyze(self, task: ProgramTaskIR) -> ProgramAnalysisIR: ...


class MicroarchitecturePlannerContract(Protocol):
    def plan(
        self, task: ProgramTaskIR, analysis: ProgramAnalysisIR
    ) -> list[MicroarchitecturePlanIR]: ...


class RTLGeneratorContract(Protocol):
    def generate(
        self,
        task: ProgramTaskIR,
        plan: MicroarchitecturePlanIR,
        workspace: RunWorkspace,
    ) -> RTLArtifactIR: ...


class VerificationPlannerContract(Protocol):
    def plan(
        self,
        task: ProgramTaskIR,
        microarchitecture: MicroarchitecturePlanIR,
        rtl: RTLArtifactIR,
        workspace: RunWorkspace,
    ) -> VerificationPlanIR: ...
