from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel, sha256_text, utc_now
from prism_rtl.ir.transaction import WorkOrderIR

SubagentStatus = Literal["running", "completed", "failed", "cancelled"]
SubagentExecutor = Callable[[WorkOrderIR], dict[str, Any]]


class SubagentSessionIR(PrismBaseModel):
    session_id: str
    run_id: str
    work_order: WorkOrderIR
    status: SubagentStatus
    summary: str
    result: dict[str, Any] | None = None
    artifact_ids: list[str] = Field(default_factory=list)
    error: str | None = None
    started_at: str
    completed_at: str | None = None


class SubagentDispatchRegistry:
    def __init__(self, executor: SubagentExecutor | None = None) -> None:
        self._executor = executor or default_subagent_executor
        self._sessions: dict[str, SubagentSessionIR] = {}
        self._work_order_index: dict[str, str] = {}

    def dispatch(self, work_order: WorkOrderIR) -> SubagentSessionIR:
        if work_order.work_order_id in self._work_order_index:
            session_id = self._work_order_index[work_order.work_order_id]
            session = self._sessions[session_id]
            if session.status != "cancelled":
                raise ValueError(f"work order already dispatched: {work_order.work_order_id}")
        session_id = _session_id(work_order, len(self._sessions) + 1)
        session = SubagentSessionIR(
            session_id=session_id,
            run_id=work_order.run_id,
            work_order=work_order,
            status="running",
            summary=f"Dispatched {work_order.agent_role} work order {work_order.work_order_id}",
            started_at=utc_now().isoformat(),
        )
        self._sessions[session_id] = session
        self._work_order_index[work_order.work_order_id] = session_id
        return self._complete(session_id)

    def status(self, session_id: str) -> SubagentSessionIR:
        return self._require_session(session_id)

    def wait(self, session_id: str, *, timeout_seconds: int | None = None) -> SubagentSessionIR:
        _ = timeout_seconds
        return self._require_session(session_id)

    def _complete(self, session_id: str) -> SubagentSessionIR:
        session = self._require_session(session_id)
        try:
            result = self._executor(session.work_order)
        except Exception as exc:
            session = session.model_copy(
                update={
                    "status": "failed",
                    "summary": str(exc),
                    "error": exc.__class__.__name__,
                    "completed_at": utc_now().isoformat(),
                }
            )
        else:
            session = session.model_copy(
                update={
                    "status": "completed",
                    "summary": str(result.get("summary", session.summary)),
                    "result": result,
                    "artifact_ids": _artifact_ids(result),
                    "completed_at": utc_now().isoformat(),
                }
            )
        self._sessions[session_id] = session
        return session

    def _require_session(self, session_id: str) -> SubagentSessionIR:
        try:
            return self._sessions[session_id]
        except KeyError as exc:
            raise KeyError(f"unknown subagent session_id: {session_id}") from exc


def default_subagent_executor(work_order: WorkOrderIR) -> dict[str, Any]:
    return {
        "work_order_id": work_order.work_order_id,
        "agent_role": work_order.agent_role,
        "expected_output_schema": work_order.expected_output_schema,
        "summary": (
            f"{work_order.agent_role} accepted bounded work order "
            f"{work_order.work_order_id} for {work_order.expected_output_schema}"
        ),
        "accepted_scope": {
            "read_set": [anchor.anchor for anchor in work_order.read_set],
            "allowed_write_set": [anchor.anchor for anchor in work_order.allowed_write_set],
            "allowed_tools": work_order.allowed_tools,
            "expected_artifacts": work_order.expected_artifacts,
            "validators": work_order.validators,
            "timeout_seconds": work_order.timeout_seconds,
            "retry_policy": work_order.retry_policy,
            "merge_policy": work_order.merge_policy,
        },
        "artifact_ids": [],
    }


def _session_id(work_order: WorkOrderIR, index: int) -> str:
    digest = sha256_text(
        f"{work_order.run_id}:{work_order.work_order_id}:{work_order.agent_role}:{index}"
    )
    return f"subagent-{digest[:12]}"


def _artifact_ids(result: dict[str, Any]) -> list[str]:
    raw = result.get("artifact_ids", [])
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw]
