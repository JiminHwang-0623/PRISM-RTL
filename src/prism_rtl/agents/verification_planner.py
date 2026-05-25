from __future__ import annotations

import json

from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.artifacts import ArtifactReferenceIR, RTLArtifactIR
from prism_rtl.ir.base import sha256_file
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanIR
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.ir.verification import GoldenVectorIR, VerificationPlanIR


class DeterministicVerificationPlanner:
    def plan(
        self,
        task: ProgramTaskIR,
        microarchitecture: MicroarchitecturePlanIR,
        rtl: RTLArtifactIR,
        workspace: RunWorkspace,
    ) -> VerificationPlanIR:
        candidate_dir = workspace.candidate_dir(microarchitecture.candidate_id)
        verify_dir = candidate_dir / "verify"
        verify_dir.mkdir(parents=True, exist_ok=True)
        vectors = [
            _vector_from_task(index, vector)
            for index, vector in enumerate(task.hardware_contract.test_vectors)
        ]
        vectors_path = verify_dir / "golden_vectors.json"
        vectors_path.write_text(
            json.dumps([vector.model_dump(mode="json") for vector in vectors], indent=2) + "\n",
            encoding="utf-8",
        )
        tb_path = verify_dir / f"tb_{task.hardware_contract.top_module}.sv"
        tb_path.write_text(_testbench(task, microarchitecture), encoding="utf-8")
        return VerificationPlanIR(
            candidate_id=microarchitecture.candidate_id,
            golden_vectors=vectors,
            scoreboard_mode="latency_window",
            testbenches=[
                ArtifactReferenceIR(
                    kind="golden_vector",
                    path=vectors_path.as_posix(),
                    sha256=sha256_file(vectors_path),
                    producer="verification_planner",
                    stage="verification_plan",
                ),
                ArtifactReferenceIR(
                    kind="testbench",
                    path=tb_path.as_posix(),
                    sha256=sha256_file(tb_path),
                    producer="verification_planner",
                    stage="verification_plan",
                ),
            ],
            coverage_goals=["reset", "single transaction", "golden vector match"],
            gate_order=["parse", "compile", "elaborate", "sim_gold"],
        )


def _vector_from_task(index: int, vector: dict[str, object]) -> GoldenVectorIR:
    expected: dict[str, object] = {}
    inputs: dict[str, object] = {}
    for key, value in vector.items():
        if key in {"result", "out", "outputs"}:
            expected[key] = value
        else:
            inputs[key] = value
    if "result" not in expected and "outputs" not in expected:
        expected["result"] = vector.get("result")
    return GoldenVectorIR(vector_id=f"v{index}", inputs=inputs, expected_outputs=expected)


def _testbench(task: ProgramTaskIR, plan: MicroarchitecturePlanIR) -> str:
    top = task.hardware_contract.top_module
    return f"""module tb_{top};
    // PRISM-RTL MVP testbench scaffold for candidate {plan.candidate_id}.
    // Full simulator-specific drivers are provided by tool adapters.
endmodule
"""
