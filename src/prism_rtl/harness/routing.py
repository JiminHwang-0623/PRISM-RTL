from __future__ import annotations

from prism_rtl.harness.run_state import RunState
from prism_rtl.ir.routing import RoleRoutingDecisionIR


class TeamLeaderRoutingPolicy:
    """Decide which model route should execute a role at the current run state."""

    def decide(self, run_state: RunState, *, role: str, intent: str) -> RoleRoutingDecisionIR:
        selection = run_state.config.selection_for_role(role)
        state_summary = _state_summary(run_state)
        constraints = _constraints(run_state, role)
        reason = _reason_for(role=role, intent=intent, state_summary=state_summary)
        return RoleRoutingDecisionIR.create(
            run_id=run_state.state.run_id,
            role=role,
            intent=intent,
            provider=selection.provider,
            model=selection.model,
            base_url_configured=selection.base_url is not None,
            reason=reason,
            constraints=constraints,
            state_summary=state_summary,
        )


def _state_summary(run_state: RunState) -> dict[str, int | str | bool]:
    state = run_state.state
    return {
        "task_id": state.task_id,
        "tool_flow": run_state.config.tool_flow,
        "dry_run": run_state.config.dry_run,
        "accepted_analysis": state.accepted_analysis is not None,
        "candidate_plan_count": len(state.candidate_plans),
        "evidence_count": len(state.evidence),
        "failure_count": len(state.failures),
        "repair_count": len(state.repairs),
    }


def _constraints(run_state: RunState, role: str) -> list[str]:
    constraints: list[str] = []
    if run_state.config.dry_run:
        constraints.append("dry_run_forces_fake_provider")
    if role in run_state.config.role_provider_overrides:
        constraints.append("user_role_provider_override")
    if role in run_state.config.role_model_overrides:
        constraints.append("user_role_model_override")
    if run_state.config.provider == "local":
        constraints.append("run_default_local_endpoint")
    return constraints


def _reason_for(
    *,
    role: str,
    intent: str,
    state_summary: dict[str, int | str | bool],
) -> str:
    if role == "program_analyzer":
        return "TeamLeader selected source-analysis role before hardware planning."
    if role == "microarchitecture_planner":
        return "TeamLeader selected planning role after ProgramAnalysisIR became available."
    if role in {"eda_triage", "repair_agent"} and int(state_summary["failure_count"]) > 0:
        return "TeamLeader selected failure-focused role after tool evidence produced failures."
    return f"TeamLeader selected {role} for intent {intent} from current run state."
