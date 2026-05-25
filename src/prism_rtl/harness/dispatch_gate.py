from __future__ import annotations

from dataclasses import dataclass, field

from prism_rtl.ir.base import stable_json_hash


@dataclass
class DispatchGate:
    run_id: str
    active_keys: set[str] = field(default_factory=set)
    completed_keys: set[str] = field(default_factory=set)

    def key(self, *, role: str, intent: str, input_hashes: dict[str, str]) -> str:
        return stable_json_hash(
            {"run_id": self.run_id, "role": role, "intent": intent, "inputs": input_hashes}
        )

    def reserve(self, key: str) -> bool:
        if key in self.active_keys or key in self.completed_keys:
            return False
        self.active_keys.add(key)
        return True

    def complete(self, key: str) -> None:
        self.active_keys.discard(key)
        self.completed_keys.add(key)
