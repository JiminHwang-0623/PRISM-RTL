from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from pydantic import Field

from prism_rtl.config import RunConfig
from prism_rtl.harness.run_state import RunState
from prism_rtl.ir.agent_call import AgentCallIR, PromptBlockIR
from prism_rtl.ir.base import PrismBaseModel, stable_json_hash
from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.stages import AgentMode, AgentRole
from prism_rtl.ir.tool import ToolSpecIR
from prism_rtl.ir.transaction import WorkOrderIR
from prism_rtl.prompts.layout_audit import PromptLayoutAuditIR, audit_agent_call_prompt_layout
from prism_rtl.runtime.context import ContextBuilder


class WorkOrderAgentContextManifestIR(PrismBaseModel):
    work_order_id: str
    call_id: str
    run_id: str
    agent_role: str
    mode: str
    provider: str
    model: str
    output_schema: str
    allowed_tools: list[str] = Field(default_factory=list)
    visible_tools: list[str] = Field(default_factory=list)
    omitted_allowed_tools: list[str] = Field(default_factory=list)
    context_slice_ids: list[str] = Field(default_factory=list)
    prompt_cache_key: str | None = None
    stable_prefix_hash: str
    dynamic_suffix_hash: str
    cache_plan: dict[str, Any] | None = None
    provider_request_metadata: dict[str, str] = Field(default_factory=dict)
    layout_audit: PromptLayoutAuditIR


def build_work_order_agent_context(
    *,
    work_order: WorkOrderIR,
    run_state: RunState,
    config: RunConfig,
    tool_specs: Sequence[ToolSpecIR],
    previous_response_id: str | None = None,
) -> tuple[AgentCallIR, WorkOrderAgentContextManifestIR]:
    selection = config.selection_for_role(work_order.agent_role)
    visible_tools, omitted_allowed_tools = _visible_tools(work_order, tool_specs)
    role = _agent_role(work_order.agent_role)
    mode = _mode_for(work_order)
    runboard = _runboard_view(run_state)
    call = ContextBuilder().build_agent_call(
        call_id=_call_id(work_order),
        runboard=runboard,
        role=role,
        mode=mode,
        provider=selection.provider,
        model=selection.model,
        output_schema=work_order.expected_output_schema,
        stable_blocks=_stable_blocks(work_order),
        dynamic_blocks=_dynamic_blocks(work_order, run_state),
        tools=visible_tools,
        previous_response_id=previous_response_id,
    )
    call.metadata.update(
        {
            "work_order_id": work_order.work_order_id,
            "work_order_intent": work_order.inputs.get("intent"),
        }
    )
    audit = audit_agent_call_prompt_layout(call)
    manifest = WorkOrderAgentContextManifestIR(
        work_order_id=work_order.work_order_id,
        call_id=call.call_id,
        run_id=work_order.run_id,
        agent_role=work_order.agent_role,
        mode=str(call.mode),
        provider=call.provider,
        model=call.model,
        output_schema=call.output_schema,
        allowed_tools=work_order.allowed_tools,
        visible_tools=call.tool_names,
        omitted_allowed_tools=omitted_allowed_tools,
        context_slice_ids=call.context_slice_ids,
        prompt_cache_key=call.prompt_cache_key,
        stable_prefix_hash=call.stable_prefix_hash,
        dynamic_suffix_hash=call.dynamic_suffix_hash,
        cache_plan=call.cache_plan.model_dump(mode="json") if call.cache_plan is not None else None,
        provider_request_metadata=call.provider_request_metadata(),
        layout_audit=audit,
    )
    return call, manifest


def _visible_tools(
    work_order: WorkOrderIR,
    tool_specs: Sequence[ToolSpecIR],
) -> tuple[list[ToolSpecIR], list[str]]:
    allowed = set(work_order.allowed_tools)
    if not allowed:
        return [], []
    visible = [
        tool for tool in tool_specs if tool.name in allowed or allowed.intersection(tool.aliases)
    ]
    visible_names = {tool.name for tool in visible}
    omitted = sorted(name for name in allowed if name not in visible_names)
    return visible, omitted


def _stable_blocks(work_order: WorkOrderIR) -> list[PromptBlockIR]:
    return [
        PromptBlockIR(
            block_id="prism-rtl-identity",
            kind="identity",
            content=(
                "PRISM-RTL is a stage-aware program-to-RTL harness. The harness owns "
                "tool execution, file mutation, permissions, validation, and RunBoard commits."
            ),
            stable=True,
        ),
        PromptBlockIR(
            block_id=f"role-contract:{work_order.agent_role}",
            kind="role_contract",
            content=(
                f"Execute only the bounded WorkOrderIR for role `{work_order.agent_role}`. "
                "Use only visible tools, preserve artifact IDs and hashes, and return the "
                f"expected schema `{work_order.expected_output_schema}`."
            ),
            stable=True,
        ),
    ]


def _dynamic_blocks(work_order: WorkOrderIR, run_state: RunState) -> list[PromptBlockIR]:
    return [
        PromptBlockIR(
            block_id=f"work-order:{work_order.work_order_id}",
            kind="work_order",
            content=work_order.model_dump_json(exclude_none=True),
            stable=False,
            cacheable=False,
            provenance="runtime",
        ),
        PromptBlockIR(
            block_id=f"runboard-slice:{work_order.work_order_id}",
            kind="runboard_slice",
            content=_runboard_slice_payload(work_order, run_state),
            stable=False,
            cacheable=False,
            provenance="runtime",
        ),
    ]


def _runboard_view(run_state: RunState) -> RunBoardIR:
    state = run_state.state
    return RunBoardIR(
        run_id=state.run_id,
        input_hashes={
            "task": state.task_hash,
            "contract": state.contract_hash,
        },
        active_work_orders=list(state.active_work_orders),
        completed_work_orders=list(state.completed_work_orders),
        artifact_ids=[
            str(artifact.get("artifact_id", artifact.get("path", "")))
            for artifact in state.artifacts
            if isinstance(artifact, dict)
        ],
        evidence_ids=[
            f"{item.candidate_id}:{item.gate_level}:{index}"
            for index, item in enumerate(state.evidence)
        ],
        failure_ids=[
            str(failure.get("failure_id", ""))
            for failure in state.failures
            if isinstance(failure, dict)
        ],
        repair_ids=[
            str(repair.get("attempt_id", ""))
            for repair in state.repairs
            if isinstance(repair, dict)
        ],
    )


def _runboard_slice_payload(work_order: WorkOrderIR, run_state: RunState) -> str:
    state = run_state.state
    payload = {
        "run_id": state.run_id,
        "task_id": state.task_id,
        "state_hash": state.state_hash,
        "work_order_id": work_order.work_order_id,
        "accepted_analysis": state.accepted_analysis is not None,
        "candidate_plan_count": len(state.candidate_plans),
        "artifact_count": len(state.artifacts),
        "evidence_count": len(state.evidence),
        "failure_count": len(state.failures),
        "repair_count": len(state.repairs),
        "active_work_orders": state.active_work_orders,
        "completed_work_orders": state.completed_work_orders,
    }
    return json.dumps(
        {
            "summary_hash": stable_json_hash(payload),
            **payload,
        },
        indent=2,
        sort_keys=True,
    )


def _agent_role(role: str) -> AgentRole:
    try:
        return AgentRole(role)
    except ValueError:
        return AgentRole.TEAM_LEADER


def _mode_for(work_order: WorkOrderIR) -> AgentMode:
    role = work_order.agent_role
    if role == "repair_agent":
        return AgentMode.REPAIR
    if role in {"rtl_generator", "verification_planner", "eda_driver"}:
        return AgentMode.EXECUTE
    if role in {"reviewer", "package_reviewer", "eda_triage", "failure_router"}:
        return AgentMode.REVIEW
    if role in {"program_analyzer", "contract_resolver"}:
        return AgentMode.RESEARCH
    return AgentMode.PLAN


def _call_id(work_order: WorkOrderIR) -> str:
    return (
        "call-"
        + stable_json_hash(
            {
                "run_id": work_order.run_id,
                "work_order_id": work_order.work_order_id,
                "role": work_order.agent_role,
            }
        )[:16]
    )
