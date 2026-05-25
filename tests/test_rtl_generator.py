from __future__ import annotations

from pathlib import Path

from prism_rtl.agents.rtl_generator import DeterministicRTLGenerator
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanIR, PipelineStageIR
from prism_rtl.ir.task import ProgramTaskIR


def test_generic_rtl_preserves_external_task_hardware_contract_ports(
    tmp_path: Path,
) -> None:
    task = load_task("benchmarks/tasks/machsuite/aes/aes/task.yaml")
    plan = MicroarchitecturePlanIR(
        candidate_id="machsuite-aes-generic",
        task_id=task.task_id,
        summary="Generic fallback for contract-shape testing.",
        pipeline_stages=[
            PipelineStageIR(stage_id="execute", operations=["stub datapath"], latency_cycles=1)
        ],
    )
    workspace = RunWorkspace.create(tmp_path, "run")

    rtl = DeterministicRTLGenerator().generate(task, plan, workspace)

    top_path = Path(rtl.files[0].path)
    top = top_path.read_text(encoding="utf-8")
    assert "input logic clk" in top
    assert "input logic rst_n" in top
    assert "input logic start" in top
    assert "input logic [255:0] key" in top
    assert "input logic [127:0] block_in" in top
    assert "output logic done" in top
    assert "output logic [127:0] block_out" in top
    assert "always_ff @(posedge clk or negedge rst_n)" in top
    assert "done <= start;" in top
    assert "block_out <= '0;" in top


def test_generic_rtl_preserves_valid_ready_signed_ports(tmp_path: Path) -> None:
    task = ProgramTaskIR.model_validate(
        {
            "task_id": "signed_generic",
            "name": "Signed generic valid-ready task",
            "language": "python",
            "root": str(tmp_path),
            "sources": [],
            "reference": {"path": "reference.py", "runner": "python reference.py"},
            "hardware_contract": {
                "top_module": "prism_signed_generic",
                "interface_protocol": "valid_ready",
                "input_ports": [
                    {"name": "sample", "width": 16, "direction": "input", "signed": True}
                ],
                "output_ports": [
                    {"name": "result", "width": 40, "direction": "output", "signed": True}
                ],
                "latency": {"kind": "fixed", "cycles": 1},
                "throughput": {"initiation_interval": 1},
            },
        }
    )
    plan = MicroarchitecturePlanIR(
        candidate_id="signed-generic",
        task_id=task.task_id,
        summary="Signed valid-ready fallback for contract-shape testing.",
        pipeline_stages=[
            PipelineStageIR(stage_id="execute", operations=["stub datapath"], latency_cycles=1)
        ],
    )
    workspace = RunWorkspace.create(tmp_path, "run")

    rtl = DeterministicRTLGenerator().generate(task, plan, workspace)

    top = Path(rtl.files[0].path).read_text(encoding="utf-8")
    assert "input logic valid_i" in top
    assert "input logic signed [15:0] sample" in top
    assert "output logic ready_o" in top
    assert "output logic valid_o" in top
    assert "output logic signed [39:0] result" in top
    assert "valid_o <= valid_i;" in top
    assert "if (valid_i) begin" in top
