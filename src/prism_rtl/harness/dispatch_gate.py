from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from prism_rtl.ir.base import stable_json_hash, utc_now


@dataclass
class DispatchGate:
    run_id: str
    active_keys: set[str] = field(default_factory=set)
    completed_keys: set[str] = field(default_factory=set)
    hold_until: dict[str, datetime] = field(default_factory=dict)
    clock: Callable[[], datetime] = utc_now

    def key(self, *, role: str, intent: str, input_hashes: dict[str, str]) -> str:
        return stable_json_hash(
            {"run_id": self.run_id, "role": role, "intent": intent, "inputs": input_hashes}
        )

    def model_call_key(
        self,
        *,
        role: str,
        intent: str,
        provider: str,
        model: str,
        prompt_profile_version: str,
        schema_name: str,
        input_hashes: dict[str, str],
    ) -> str:
        return stable_json_hash(
            {
                "run_id": self.run_id,
                "kind": "model_call",
                "role": role,
                "intent": intent,
                "provider": provider,
                "model": model,
                "prompt_profile_version": prompt_profile_version,
                "schema_name": schema_name,
                "inputs": input_hashes,
            }
        )

    def tool_run_key(
        self,
        *,
        candidate_id: str,
        tool_flow: str,
        input_artifact_hash: str,
        tool_config_hash: str,
    ) -> str:
        return stable_json_hash(
            {
                "run_id": self.run_id,
                "kind": "tool_run",
                "candidate_id": candidate_id,
                "tool_flow": tool_flow,
                "input_artifact_hash": input_artifact_hash,
                "tool_config_hash": tool_config_hash,
            }
        )

    def repair_key(
        self,
        *,
        candidate_id: str,
        failure_signature: str,
        blamed_anchor: str,
    ) -> str:
        return stable_json_hash(
            {
                "run_id": self.run_id,
                "kind": "repair",
                "candidate_id": candidate_id,
                "failure_signature": failure_signature,
                "blamed_anchor": blamed_anchor,
            }
        )

    def write_proposal_key(self, *, candidate_id: str | None, semantic_anchor: str) -> str:
        return stable_json_hash(
            {
                "run_id": self.run_id,
                "kind": "write_proposal",
                "candidate_id": candidate_id,
                "semantic_anchor": semantic_anchor,
            }
        )

    def reserve(self, key: str) -> bool:
        return self._reserve(key, include_completed=True)

    def reserve_active(self, key: str) -> bool:
        return self._reserve(key, include_completed=False)

    def complete(self, key: str, *, hold_seconds: int = 0) -> None:
        self.active_keys.discard(key)
        self.completed_keys.add(key)
        if hold_seconds > 0:
            self.hold_until[key] = self.clock() + timedelta(seconds=hold_seconds)

    def release(self, key: str) -> None:
        self.active_keys.discard(key)

    def _reserve(self, key: str, *, include_completed: bool) -> bool:
        self._expire_holds()
        if key in self.active_keys or key in self.hold_until:
            return False
        if include_completed and key in self.completed_keys:
            return False
        self.active_keys.add(key)
        return True

    def _expire_holds(self) -> None:
        now = self.clock()
        expired = [key for key, held_until in self.hold_until.items() if held_until <= now]
        for key in expired:
            del self.hold_until[key]
