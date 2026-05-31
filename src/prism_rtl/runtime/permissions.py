from __future__ import annotations

from dataclasses import dataclass, field

from prism_rtl.ir.base import PrismBaseModel, utc_now
from prism_rtl.ir.tool import ToolCallIR, ToolSpecIR


class PermissionDecisionIR(PrismBaseModel):
    tool_call_id: str
    tool_name: str
    allowed: bool
    reason: str
    requires_permission: bool
    destructive: bool
    open_world: bool
    side_effects: list[str]
    requested_reason: str = ""
    created_at: str


@dataclass(frozen=True)
class PermissionPolicy:
    default_allow: bool = True
    allowed_tools: frozenset[str] = field(default_factory=frozenset)
    denied_tools: frozenset[str] = field(default_factory=frozenset)
    allowed_side_effects: frozenset[str] = field(default_factory=frozenset)
    denied_side_effects: frozenset[str] = field(default_factory=frozenset)

    def decide(self, spec: ToolSpecIR, call: ToolCallIR) -> PermissionDecisionIR:
        side_effects = [str(effect) for effect in spec.side_effects]
        allowed, reason = self._allow(spec, side_effects)
        return PermissionDecisionIR(
            tool_call_id=call.tool_call_id,
            tool_name=spec.name,
            allowed=allowed,
            reason=reason,
            requires_permission=spec.requires_permission,
            destructive=spec.destructive,
            open_world=spec.open_world,
            side_effects=side_effects,
            requested_reason=call.reason,
            created_at=utc_now().isoformat(),
        )

    def _allow(self, spec: ToolSpecIR, side_effects: list[str]) -> tuple[bool, str]:
        if spec.name in self.denied_tools:
            return False, "tool explicitly denied"
        if any(effect in self.denied_side_effects for effect in side_effects):
            return False, "side effect explicitly denied"
        if not spec.requires_permission and not spec.destructive and not spec.open_world:
            return True, "tool does not require permission"
        if spec.name in self.allowed_tools:
            return True, "tool explicitly allowed"
        if side_effects and all(effect in self.allowed_side_effects for effect in side_effects):
            return True, "side effects explicitly allowed"
        if self.default_allow:
            return True, "default allow policy"
        return False, "permission required but not granted"
