from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal, cast

from prism_rtl.harness.run_state import RunState
from prism_rtl.harness.telemetry import TelemetrySink
from prism_rtl.ir.anchors import ArtifactAnchorIR
from prism_rtl.ir.base import stable_json_hash
from prism_rtl.ir.transaction import AgentRole, WorkOrderIR

MergePolicy = Literal["proposal_only", "apply_patch", "readonly"]


ROLE_TOOL_POLICY: dict[str, list[str]] = {
    "program_analyzer": ["read_file", "rg_search", "tool_search"],
    "contract_resolver": ["read_file", "rg_search", "tool_search"],
    "microarchitecture_planner": ["read_file", "rg_search", "tool_search"],
    "rtl_generator": ["read_file", "write_file", "edit_file", "artifact_register"],
    "verification_planner": ["read_file", "write_file", "edit_file", "artifact_register"],
    "eda_driver": [
        "read_file",
        "list_dir",
        "run_shell",
        "task_start",
        "task_status",
        "task_output",
        "task_cancel",
        "artifact_register",
    ],
    "eda_triage": ["read_file", "rg_search", "artifact_register"],
    "repair_agent": ["read_file", "edit_file", "apply_patch", "artifact_register"],
    "reviewer": ["read_file", "rg_search", "artifact_register"],
    "package_reviewer": ["read_file", "list_dir", "rg_search", "artifact_register"],
}


def issue_team_leader_work_order(
    *,
    run_state: RunState,
    telemetry: TelemetrySink,
    role: str,
    intent: str,
    expected_output_schema: str,
    inputs: dict[str, Any] | None = None,
    read_set: Sequence[ArtifactAnchorIR] = (),
    allowed_write_set: Sequence[ArtifactAnchorIR] = (),
    allowed_tools: Sequence[str] | None = None,
    expected_artifacts: Sequence[str] = (),
    timeout_seconds: int = 300,
    retry_policy: dict[str, int | float | str] | None = None,
    merge_policy: MergePolicy = "proposal_only",
) -> WorkOrderIR:
    work_order = WorkOrderIR(
        work_order_id=_work_order_id(
            run_id=run_state.state.run_id,
            role=role,
            intent=intent,
            expected_output_schema=expected_output_schema,
            inputs=inputs or {},
        ),
        run_id=run_state.state.run_id,
        agent_role=cast(AgentRole, role),
        inputs={
            "task_id": run_state.task.task_id,
            "intent": intent,
            **(inputs or {}),
        },
        read_set=list(read_set),
        allowed_write_set=list(allowed_write_set),
        expected_output_schema=expected_output_schema,
        allowed_tools=sorted(
            list(allowed_tools) if allowed_tools is not None else _tools_for(role)
        ),
        expected_artifacts=sorted(expected_artifacts),
        timeout_seconds=timeout_seconds,
        retry_policy=retry_policy or {"max_attempts": 1},
        merge_policy=merge_policy,
    )
    _record_issued(run_state, telemetry, work_order)
    return work_order


def complete_team_leader_work_order(
    *,
    run_state: RunState,
    telemetry: TelemetrySink,
    work_order: WorkOrderIR,
    completion_event: str,
    output_refs: Sequence[str] = (),
) -> None:
    state = run_state.state
    state.active_work_orders = [
        work_order_id
        for work_order_id in state.active_work_orders
        if work_order_id != work_order.work_order_id
    ]
    if work_order.work_order_id not in state.completed_work_orders:
        state.completed_work_orders.append(work_order.work_order_id)
    run_state.touch()
    telemetry.record(
        "team_leader_work_order_completed",
        {
            "work_order_id": work_order.work_order_id,
            "role": work_order.agent_role,
            "intent": work_order.inputs.get("intent"),
            "completion_event": completion_event,
            "output_refs": list(output_refs),
            "active_work_orders": list(state.active_work_orders),
            "completed_work_orders": list(state.completed_work_orders),
        },
    )


def _record_issued(
    run_state: RunState,
    telemetry: TelemetrySink,
    work_order: WorkOrderIR,
) -> None:
    state = run_state.state
    existing_ids = {item.work_order_id for item in state.work_orders}
    if work_order.work_order_id not in existing_ids:
        state.work_orders.append(work_order)
    if work_order.work_order_id not in state.active_work_orders:
        state.active_work_orders.append(work_order.work_order_id)
    run_state.touch()
    telemetry.record(
        "team_leader_work_order_issued",
        {
            "work_order_id": work_order.work_order_id,
            "role": work_order.agent_role,
            "intent": work_order.inputs.get("intent"),
            "expected_output_schema": work_order.expected_output_schema,
            "allowed_tools": work_order.allowed_tools,
            "expected_artifacts": work_order.expected_artifacts,
            "read_set": [anchor.anchor for anchor in work_order.read_set],
            "allowed_write_set": [anchor.anchor for anchor in work_order.allowed_write_set],
            "merge_policy": work_order.merge_policy,
        },
    )


def _tools_for(role: str) -> list[str]:
    return ROLE_TOOL_POLICY.get(role, ["read_file", "rg_search", "tool_search"])


def _work_order_id(
    *,
    run_id: str,
    role: str,
    intent: str,
    expected_output_schema: str,
    inputs: dict[str, Any],
) -> str:
    digest = stable_json_hash(
        {
            "run_id": run_id,
            "role": role,
            "intent": intent,
            "expected_output_schema": expected_output_schema,
            "inputs": inputs,
        }
    )[:12]
    return f"wo-{role.replace('_', '-')}-{digest}"
