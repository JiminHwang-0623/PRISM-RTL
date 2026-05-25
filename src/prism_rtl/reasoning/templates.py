from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.base import sha256_file
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanIR
from prism_rtl.ir.program import ProgramAnalysisIR
from prism_rtl.ir.reasoning import ReasoningArtifactIR
from prism_rtl.ir.task import ProgramTaskIR


def write_reasoning_artifacts(
    *,
    task: ProgramTaskIR,
    analysis: ProgramAnalysisIR,
    plan: MicroarchitecturePlanIR,
    workspace: RunWorkspace,
) -> list[ReasoningArtifactIR]:
    reasoning_dir = workspace.candidate_dir(plan.candidate_id) / "reasoning"
    reasoning_dir.mkdir(parents=True, exist_ok=True)
    artifacts = [
        _write_python(
            reasoning_dir / "dependence_check.py",
            _dependence_check_source(analysis),
            artifact_id=f"{plan.candidate_id}:dependence_check",
            stage="program_analysis",
            expected_outputs=["json"],
        ),
        _write_python(
            reasoning_dir / "schedule_sim.py",
            _schedule_sim_source(plan),
            artifact_id=f"{plan.candidate_id}:schedule_sim",
            stage="microarchitecture_plan",
            expected_outputs=["json"],
        ),
        _write_python(
            reasoning_dir / "banking_check.py",
            _banking_check_source(plan),
            artifact_id=f"{plan.candidate_id}:banking_check",
            stage="microarchitecture_plan",
            expected_outputs=["json"],
        ),
        _write_python(
            reasoning_dir / "golden_vectors.py",
            _golden_vectors_source(task),
            artifact_id=f"{plan.candidate_id}:golden_vectors",
            stage="verification_plan",
            expected_outputs=["json"],
        ),
        _write_python(
            reasoning_dir / "ppa_score.py",
            _ppa_score_source(plan),
            artifact_id=f"{plan.candidate_id}:ppa_score",
            stage="ranking",
            expected_outputs=["json"],
        ),
    ]
    monitor_path = reasoning_dir / "interface_monitor.sv"
    monitor_path.write_text(_interface_monitor_source(task, plan), encoding="utf-8")
    artifacts.append(
        ReasoningArtifactIR(
            artifact_id=f"{plan.candidate_id}:interface_monitor",
            producer="reasoning_templates",
            stage="verification_plan",
            path=monitor_path.as_posix(),
            executable_command=[],
            expected_outputs=["SystemVerilog assertion monitor"],
            failure_behavior="record_failure_card",
        )
    )
    return artifacts


def _write_python(
    path: Path,
    source: str,
    *,
    artifact_id: str,
    stage: str,
    expected_outputs: list[str],
) -> ReasoningArtifactIR:
    path.write_text(source, encoding="utf-8")
    return ReasoningArtifactIR(
        artifact_id=artifact_id,
        producer="reasoning_templates",
        stage=stage,
        path=path.as_posix(),
        input_anchors=[sha256_file(path)],
        executable_command=[sys.executable, path.as_posix()],
        expected_outputs=expected_outputs,
        failure_behavior="fail_candidate_before_eda",
    )


def _dependence_check_source(analysis: ProgramAnalysisIR) -> str:
    payload = _json_payload_expression(analysis.model_dump(mode="json"))
    return f"""#!/usr/bin/env python
import json

ANALYSIS = {payload}

loops = ANALYSIS.get("loop_nests", [])
result = {{
    "ok": True,
    "loop_count": len(loops),
    "parallelizable": [
        loop["loop_id"] for loop in loops if loop.get("parallelizable")
    ],
    "carried_dependencies": {{
        loop["loop_id"]: loop.get("carried_dependencies", []) for loop in loops
    }},
}}
print(json.dumps(result, sort_keys=True))
"""


def _schedule_sim_source(plan: MicroarchitecturePlanIR) -> str:
    payload = _json_payload_expression(plan.model_dump(mode="json"))
    return f"""#!/usr/bin/env python
import json

PLAN = {payload}

stage_latency = sum(stage.get("latency_cycles", 0) for stage in PLAN.get("pipeline_stages", []))
expected = PLAN.get("expected_latency_cycles")
ok = expected is None or stage_latency <= expected
result = {{
    "ok": ok,
    "candidate_id": PLAN["candidate_id"],
    "stage_latency_cycles": stage_latency,
    "expected_latency_cycles": expected,
    "expected_initiation_interval": PLAN.get("expected_initiation_interval"),
    "violations": [] if ok else ["stage latency exceeds expected latency"],
}}
print(json.dumps(result, sort_keys=True))
raise SystemExit(0 if result["ok"] else 1)
"""


def _banking_check_source(plan: MicroarchitecturePlanIR) -> str:
    payload = _json_payload_expression(plan.model_dump(mode="json"))
    return f"""#!/usr/bin/env python
import json

PLAN = {payload}

violations = []
for memory in PLAN.get("memory_banks", []):
    if memory.get("banks", 0) < 1:
        violations.append(f"{{memory['memory_id']}} has no banks")
    if memory.get("read_ports", 0) < 0 or memory.get("write_ports", 0) < 0:
        violations.append(f"{{memory['memory_id']}} has negative port counts")

result = {{
    "ok": not violations,
    "candidate_id": PLAN["candidate_id"],
    "memory_count": len(PLAN.get("memory_banks", [])),
    "violations": violations,
}}
print(json.dumps(result, sort_keys=True))
raise SystemExit(0 if result["ok"] else 1)
"""


def _golden_vectors_source(task: ProgramTaskIR) -> str:
    payload = _json_payload_expression(task.hardware_contract.model_dump(mode="json"))
    return f"""#!/usr/bin/env python
import json

CONTRACT = {payload}

vectors = CONTRACT.get("test_vectors", [])
result = {{
    "ok": isinstance(vectors, list),
    "vector_count": len(vectors),
    "vectors": vectors,
}}
print(json.dumps(result, sort_keys=True))
raise SystemExit(0 if result["ok"] else 1)
"""


def _ppa_score_source(plan: MicroarchitecturePlanIR) -> str:
    payload = _json_payload_expression(plan.model_dump(mode="json"))
    return f"""#!/usr/bin/env python
import json

PLAN = {payload}

resource_count = sum(resource.get("count", 0) for resource in PLAN.get("resource_bindings", []))
latency = PLAN.get("expected_latency_cycles") or 0
ii = PLAN.get("expected_initiation_interval") or 1
score = max(0.0, 1000.0 / (1 + latency + ii + resource_count))
result = {{
    "candidate_id": PLAN["candidate_id"],
    "ok": True,
    "latency_cycles": latency,
    "initiation_interval": ii,
    "resource_count": resource_count,
    "score": score,
}}
print(json.dumps(result, sort_keys=True))
"""


def _interface_monitor_source(task: ProgramTaskIR, plan: MicroarchitecturePlanIR) -> str:
    top = task.hardware_contract.top_module
    protocol = task.hardware_contract.interface_protocol
    candidate = plan.candidate_id
    return f"""module prism_interface_monitor_{top};
    // Candidate: {candidate}
    // Protocol: {protocol}
    // Adapter-specific assertions are expanded by simulator adapters.
endmodule
"""


def _json_payload_expression(value: dict[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return f"json.loads({encoded!r})"
