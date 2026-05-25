from __future__ import annotations

from pathlib import Path

from prism_rtl.ir.base import sha256_file
from prism_rtl.ir.program import LoopNestIR, MemoryAccessIR, ProgramAnalysisIR
from prism_rtl.ir.task import ProgramTaskIR


class DeterministicProgramAnalyzer:
    def analyze(self, task: ProgramTaskIR) -> ProgramAnalysisIR:
        source_hashes: dict[str, str] = {}
        source_text = ""
        for source in task.sources:
            path = Path(task.root) / source
            if path.exists():
                source_hashes[source] = sha256_file(path)
                source_text += path.read_text(encoding="utf-8") + "\n"

        loop_nests = _detect_loops(source_text)
        memory_accesses = _detect_memory_accesses(source_text)
        opportunities = _parallelization_opportunities(task.task_id, loop_nests, source_text)
        return ProgramAnalysisIR(
            task_id=task.task_id,
            language=task.language,
            source_hashes=source_hashes,
            control_flow=_control_flow_summary(source_text),
            dataflow=_dataflow_summary(task, source_text),
            loop_nests=loop_nests,
            dependency_graph=[
                f"{loop.loop_id}:dependencies={len(loop.carried_dependencies)}"
                for loop in loop_nests
            ],
            memory_accesses=memory_accesses,
            parallelization_opportunities=opportunities,
            assumptions=[
                "Deterministic static analyzer; use provider-backed analysis for deeper semantics."
            ],
        )


def _detect_loops(source: str) -> list[LoopNestIR]:
    loops: list[LoopNestIR] = []
    for index, line in enumerate(source.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("for ") or stripped.startswith("while "):
            loops.append(
                LoopNestIR(
                    loop_id=f"L{len(loops)}",
                    source=f"line:{index}:{stripped}",
                    trip_count=16 if "16" in stripped or "zip(" in stripped else None,
                    carried_dependencies=["loop-carried state"]
                    if stripped.startswith("while ")
                    else [],
                    parallelizable=not stripped.startswith("while "),
                )
            )
    return loops


def _detect_memory_accesses(source: str) -> list[MemoryAccessIR]:
    accesses: list[MemoryAccessIR] = []
    if "[" in source and "]" in source:
        accesses.append(MemoryAccessIR(name="array_access", access_kind="read", pattern="indexed"))
    if "zip(" in source:
        accesses.append(
            MemoryAccessIR(name="paired_streams", access_kind="read", pattern="lockstep")
        )
    return accesses


def _parallelization_opportunities(task_id: str, loops: list[LoopNestIR], source: str) -> list[str]:
    if "fir" in task_id:
        return ["pipeline multiply-accumulate tree", "bind multipliers to meet II target"]
    if "matrix" in task_id:
        return ["unroll inner dot product", "partition matrix rows"]
    if any(loop.carried_dependencies for loop in loops) or "while" in source:
        return ["schedule iterative FSM", "avoid divider by modulo datapath refinement"]
    return ["pipeline straight-line datapath"]


def _control_flow_summary(source: str) -> list[str]:
    summary: list[str] = []
    if "while" in source:
        summary.append("loop-until-condition")
    if "for" in source:
        summary.append("bounded-loop")
    if "if " in source:
        summary.append("conditional-guard")
    return summary or ["straight-line"]


def _dataflow_summary(task: ProgramTaskIR, source: str) -> list[str]:
    if "fir" in task.task_id:
        return ["samples and fixed coefficients feed a reduction tree"]
    if "gcd" in task.task_id:
        return ["state update a,b := b,a%b until b is zero"]
    if "sum(" in source:
        return ["reduction"]
    return ["scalar datapath"]
