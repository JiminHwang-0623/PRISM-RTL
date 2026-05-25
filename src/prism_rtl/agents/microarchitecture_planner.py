from __future__ import annotations

from prism_rtl.ir.microarchitecture import (
    MemoryBankIR,
    MicroarchitecturePlanIR,
    PipelineStageIR,
    ResourceBindingIR,
    ScheduleEdgeIR,
)
from prism_rtl.ir.program import ProgramAnalysisIR
from prism_rtl.ir.task import ProgramTaskIR


class DeterministicMicroarchitecturePlanner:
    def plan(
        self, task: ProgramTaskIR, analysis: ProgramAnalysisIR
    ) -> list[MicroarchitecturePlanIR]:
        if "fir" in task.task_id:
            return [_fir_pipeline(task), _fir_serial(task)]
        if "gcd" in task.task_id:
            return [_gcd_iterative(task), _gcd_subtractive(task)]
        return [_generic_pipeline(task, analysis), _generic_serial(task, analysis)]


def _fir_pipeline(task: ProgramTaskIR) -> MicroarchitecturePlanIR:
    return MicroarchitecturePlanIR(
        candidate_id=f"{task.task_id}-pipe",
        task_id=task.task_id,
        summary="Four-lane pipelined MAC tree with balanced reduction.",
        pipeline_stages=[
            PipelineStageIR(stage_id="load", operations=["register samples"], latency_cycles=1),
            PipelineStageIR(
                stage_id="mul",
                operations=["4 parallel coefficient multiplies per cycle"],
                latency_cycles=1,
            ),
            PipelineStageIR(
                stage_id="reduce", operations=["adder tree accumulation"], latency_cycles=1
            ),
            PipelineStageIR(stage_id="emit", operations=["valid result"], latency_cycles=1),
        ],
        schedule=[
            ScheduleEdgeIR(producer="load", consumer="mul", latency_cycles=1),
            ScheduleEdgeIR(producer="mul", consumer="reduce", latency_cycles=1),
            ScheduleEdgeIR(producer="reduce", consumer="emit", latency_cycles=1),
        ],
        resource_bindings=[
            ResourceBindingIR(
                resource_id="mul16", kind="multiplier", count=4, bound_operations=["tap multiply"]
            ),
            ResourceBindingIR(
                resource_id="add40", kind="adder", count=4, bound_operations=["partial sum"]
            ),
        ],
        memory_banks=[
            MemoryBankIR(memory_id="sample_window", banks=4, read_ports=4, write_ports=1)
        ],
        buffering=["16-sample input window"],
        interface_adapter=task.hardware_contract.interface_protocol,
        control_fsm=["idle", "load", "compute", "done"],
        expected_latency_cycles=4,
        expected_initiation_interval=1,
        rationale="Matches the FIR contract by spatializing multiply work across four lanes.",
    )


def _fir_serial(task: ProgramTaskIR) -> MicroarchitecturePlanIR:
    return MicroarchitecturePlanIR(
        candidate_id=f"{task.task_id}-serial",
        task_id=task.task_id,
        summary="Single multiplier serial MAC baseline.",
        pipeline_stages=[
            PipelineStageIR(
                stage_id="iterate",
                operations=["one tap multiply accumulate per cycle"],
                latency_cycles=16,
            ),
            PipelineStageIR(stage_id="emit", operations=["valid result"], latency_cycles=1),
        ],
        resource_bindings=[
            ResourceBindingIR(
                resource_id="mul16", kind="multiplier", count=1, bound_operations=["tap multiply"]
            )
        ],
        interface_adapter=task.hardware_contract.interface_protocol,
        control_fsm=["idle", "iterate", "done"],
        expected_latency_cycles=17,
        expected_initiation_interval=17,
        rationale="Small-area fallback that is expected to miss the II target.",
    )


def _gcd_iterative(task: ProgramTaskIR) -> MicroarchitecturePlanIR:
    return MicroarchitecturePlanIR(
        candidate_id=f"{task.task_id}-iterative",
        task_id=task.task_id,
        summary="Modulo-based iterative FSM.",
        pipeline_stages=[
            PipelineStageIR(stage_id="compare", operations=["test b == 0"], latency_cycles=1),
            PipelineStageIR(stage_id="modulo", operations=["a % b datapath"], latency_cycles=1),
            PipelineStageIR(
                stage_id="update", operations=["a,b register update"], latency_cycles=1
            ),
        ],
        resource_bindings=[
            ResourceBindingIR(
                resource_id="mod32", kind="modulo", count=1, bound_operations=["a % b"]
            )
        ],
        interface_adapter=task.hardware_contract.interface_protocol,
        control_fsm=["idle", "compare", "modulo", "update", "done"],
        expected_latency_cycles=32,
        expected_initiation_interval=33,
        rationale="Keeps loop-carried state explicit and routes latency risk to the control FSM.",
    )


def _gcd_subtractive(task: ProgramTaskIR) -> MicroarchitecturePlanIR:
    return MicroarchitecturePlanIR(
        candidate_id=f"{task.task_id}-subtractive",
        task_id=task.task_id,
        summary="Divider-free subtractive GCD fallback.",
        pipeline_stages=[
            PipelineStageIR(stage_id="compare", operations=["compare a and b"], latency_cycles=1),
            PipelineStageIR(
                stage_id="subtract", operations=["larger := larger - smaller"], latency_cycles=1
            ),
        ],
        resource_bindings=[
            ResourceBindingIR(
                resource_id="sub32", kind="subtractor", count=1, bound_operations=["subtract"]
            )
        ],
        interface_adapter=task.hardware_contract.interface_protocol,
        control_fsm=["idle", "compare", "subtract", "done"],
        expected_latency_cycles=128,
        expected_initiation_interval=129,
        rationale="Avoids modulo hardware at the cost of variable latency.",
    )


def _generic_pipeline(task: ProgramTaskIR, analysis: ProgramAnalysisIR) -> MicroarchitecturePlanIR:
    return MicroarchitecturePlanIR(
        candidate_id=f"{task.task_id}-pipeline",
        task_id=task.task_id,
        summary="Generic two-stage datapath pipeline.",
        pipeline_stages=[
            PipelineStageIR(
                stage_id="stage0",
                operations=analysis.dataflow[:1] or ["load operands"],
                latency_cycles=1,
            ),
            PipelineStageIR(stage_id="stage1", operations=["produce outputs"], latency_cycles=1),
        ],
        expected_latency_cycles=2,
        expected_initiation_interval=1,
    )


def _generic_serial(task: ProgramTaskIR, analysis: ProgramAnalysisIR) -> MicroarchitecturePlanIR:
    return MicroarchitecturePlanIR(
        candidate_id=f"{task.task_id}-serial",
        task_id=task.task_id,
        summary="Generic serial FSM baseline.",
        pipeline_stages=[
            PipelineStageIR(
                stage_id="execute", operations=analysis.dataflow or ["execute"], latency_cycles=4
            )
        ],
        expected_latency_cycles=4,
        expected_initiation_interval=4,
    )
