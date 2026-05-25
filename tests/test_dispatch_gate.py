from __future__ import annotations

from prism_rtl.harness.dispatch_gate import DispatchGate


def test_dispatch_gate_deduplicates_active_and_completed_keys() -> None:
    gate = DispatchGate("run")
    key = gate.key(role="planner", intent="candidate", input_hashes={"task": "abc"})

    assert gate.reserve(key) is True
    assert gate.reserve(key) is False
    gate.complete(key)
    assert gate.reserve(key) is False
