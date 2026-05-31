from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from prism_rtl.ir.agent_call import AgentCallIR
from prism_rtl.ir.artifacts import ArtifactReferenceIR
from prism_rtl.ir.base import PrismBaseModel, stable_json_hash, utc_now
from prism_rtl.ir.evidence import FailureCardIR, ToolRunEvidenceIR
from prism_rtl.ir.stages import RunStage
from prism_rtl.ir.tool import ToolExecutionIR, ToolResultIR

WorkItemStatus = Literal["pending", "in_progress", "completed", "blocked", "cancelled"]


class StageTransitionIR(PrismBaseModel):
    from_stage: RunStage | None
    to_stage: RunStage
    reason: str
    created_at: datetime = Field(default_factory=utc_now)


class WorkItemIR(PrismBaseModel):
    item_id: str
    title: str
    status: WorkItemStatus = "pending"
    owner_role: str | None = None
    related_work_order_id: str | None = None
    note: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class RunBoardEventIR(PrismBaseModel):
    event_id: str
    event_type: Literal[
        "stage_transition",
        "agent_call",
        "tool_execution",
        "tool_result",
        "work_item_updated",
        "artifact_registered",
        "evidence_registered",
        "failure_registered",
        "input_registered",
        "repair_registered",
        "transaction_committed",
        "transaction_rejected",
        "transaction_rolled_back",
        "note",
    ]
    summary: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class RunBoardTransactionIR(PrismBaseModel):
    transaction_id: str
    run_id: str
    summary: str
    base_state_hash: str
    status: Literal["committed", "rejected", "rolled_back"]
    event_ids: list[str] = Field(default_factory=list)
    resulting_state_hash: str | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime = Field(default_factory=utc_now)


class RunBoardIR(PrismBaseModel):
    run_id: str
    current_stage: RunStage = RunStage.INPUT_INGESTED
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    input_hashes: dict[str, str] = Field(default_factory=dict)
    resolved_assumptions: list[str] = Field(default_factory=list)
    active_work_orders: list[str] = Field(default_factory=list)
    completed_work_orders: list[str] = Field(default_factory=list)
    work_items: list[WorkItemIR] = Field(default_factory=list)
    prompt_cache_keys: dict[str, str] = Field(default_factory=dict)
    agent_calls: list[AgentCallIR] = Field(default_factory=list)
    tool_executions: list[ToolExecutionIR] = Field(default_factory=list)
    tool_results: list[ToolResultIR] = Field(default_factory=list)
    evidence: list[ToolRunEvidenceIR] = Field(default_factory=list)
    failures: list[FailureCardIR] = Field(default_factory=list)
    artifacts: list[ArtifactReferenceIR] = Field(default_factory=list)
    artifact_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    failure_ids: list[str] = Field(default_factory=list)
    repair_ids: list[str] = Field(default_factory=list)
    transitions: list[StageTransitionIR] = Field(default_factory=list)
    events: list[RunBoardEventIR] = Field(default_factory=list)
    transactions: list[RunBoardTransactionIR] = Field(default_factory=list)
    done_criteria: list[str] = Field(default_factory=list)

    @property
    def state_hash(self) -> str:
        return stable_json_hash(
            self.model_dump(mode="json", exclude={"updated_at", "events", "transactions"})
        )

    def advance(self, to_stage: RunStage, reason: str) -> None:
        transition = StageTransitionIR(
            from_stage=self.current_stage,
            to_stage=to_stage,
            reason=reason,
        )
        self.current_stage = to_stage
        self.transitions.append(transition)
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="stage_transition",
                summary=reason,
                payload=transition.model_dump(mode="json"),
            )
        )
        self.updated_at = utc_now()

    def record_agent_call(self, call: AgentCallIR) -> None:
        self.agent_calls.append(call)
        if call.prompt_cache_key is not None:
            self.prompt_cache_keys[call.call_id] = call.prompt_cache_key
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="agent_call",
                summary=f"{call.role}:{call.mode}",
                payload=call.provider_request_metadata(),
            )
        )
        self.updated_at = utc_now()

    def record_work_item(self, item: WorkItemIR) -> None:
        event_time = utc_now()
        for index, existing in enumerate(self.work_items):
            if existing.item_id != item.item_id:
                continue
            item = item.model_copy(
                update={"created_at": existing.created_at, "updated_at": event_time}
            )
            self.work_items[index] = item
            break
        else:
            item = item.model_copy(update={"updated_at": event_time})
            self.work_items.append(item)
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="work_item_updated",
                summary=f"{item.status}:{item.title}",
                payload=item.model_dump(mode="json"),
                created_at=event_time,
            )
        )
        self.updated_at = event_time

    def record_tool_result(self, result: ToolResultIR) -> None:
        self.tool_results.append(result)
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="tool_result",
                summary=result.summary,
                payload=result.model_dump(mode="json"),
            )
        )
        self.updated_at = utc_now()

    def record_tool_execution(self, execution: ToolExecutionIR) -> None:
        self.tool_executions.append(execution)
        tool_name = execution.resolved_tool_name or execution.requested_tool_name
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="tool_execution",
                summary=f"{tool_name}:{execution.status}",
                payload=execution.model_dump(mode="json"),
            )
        )
        self.updated_at = utc_now()

    def record_evidence(self, evidence: ToolRunEvidenceIR) -> None:
        evidence_id = evidence.log_digest
        self.evidence.append(evidence)
        if evidence_id not in self.evidence_ids:
            self.evidence_ids.append(evidence_id)
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="evidence_registered",
                summary=f"{evidence.tool_name}:{evidence.gate_level}:{evidence.verdict}",
                payload=evidence.model_dump(mode="json"),
            )
        )
        self.updated_at = utc_now()

    def record_failure(self, failure: FailureCardIR) -> None:
        self.failures.append(failure)
        if failure.failure_id not in self.failure_ids:
            self.failure_ids.append(failure.failure_id)
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="failure_registered",
                summary=failure.summary,
                payload=failure.model_dump(mode="json"),
            )
        )
        self.updated_at = utc_now()

    def record_artifact(self, artifact: ArtifactReferenceIR) -> None:
        self.artifacts.append(artifact)
        if artifact.path not in self.artifact_ids:
            self.artifact_ids.append(artifact.path)
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="artifact_registered",
                summary=f"{artifact.kind}:{artifact.path}",
                payload=artifact.model_dump(mode="json"),
            )
        )
        self.updated_at = utc_now()

    def record_input_hash(self, key: str, sha256: str) -> None:
        self.input_hashes[key] = sha256
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="input_registered",
                summary=f"Registered input hash: {key}",
                payload={"key": key, "sha256": sha256},
            )
        )
        self.updated_at = utc_now()

    def record_note(self, summary: str, payload: dict[str, Any] | None = None) -> None:
        self.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.events) + 1:04d}",
                event_type="note",
                summary=summary,
                payload=payload or {},
            )
        )
        self.updated_at = utc_now()
