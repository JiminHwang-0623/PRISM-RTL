from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from prism_rtl.ir.agent_call import ProviderName
from prism_rtl.ir.base import PrismBaseModel, stable_json_hash, utc_now

RoutingDecisionSource = Literal["team_leader_policy"]


class RoleRoutingDecisionIR(PrismBaseModel):
    decision_id: str
    run_id: str
    role: str
    intent: str
    provider: ProviderName
    model: str
    base_url_configured: bool = False
    source: RoutingDecisionSource = "team_leader_policy"
    policy_version: str = "team-leader-routing-v1"
    reason: str
    constraints: list[str] = Field(default_factory=list)
    state_summary: dict[str, int | str | bool] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)

    @classmethod
    def create(
        cls,
        *,
        run_id: str,
        role: str,
        intent: str,
        provider: ProviderName,
        model: str,
        base_url_configured: bool,
        reason: str,
        constraints: list[str],
        state_summary: dict[str, int | str | bool],
    ) -> RoleRoutingDecisionIR:
        decision_hash = stable_json_hash(
            {
                "run_id": run_id,
                "role": role,
                "intent": intent,
                "provider": provider,
                "model": model,
                "constraints": constraints,
                "state_summary": state_summary,
            }
        )
        return cls(
            decision_id=f"route-{decision_hash[:12]}",
            run_id=run_id,
            role=role,
            intent=intent,
            provider=provider,
            model=model,
            base_url_configured=base_url_configured,
            reason=reason,
            constraints=constraints,
            state_summary=state_summary,
        )
