from __future__ import annotations

from datetime import UTC, datetime, timedelta

from prism_rtl.harness.dispatch_gate import DispatchGate


def test_dispatch_gate_deduplicates_active_and_completed_keys() -> None:
    gate = DispatchGate("run")
    key = gate.key(role="planner", intent="candidate", input_hashes={"task": "abc"})

    assert gate.reserve(key) is True
    assert gate.reserve(key) is False
    gate.complete(key)
    assert gate.reserve(key) is False


def test_dispatch_gate_model_keys_include_provider_model_profile_and_schema() -> None:
    gate = DispatchGate("run")

    key = gate.model_call_key(
        role="program_analyzer",
        intent="initial-analysis",
        provider="openai",
        model="gpt-test",
        prompt_profile_version="openai-program-analyzer-v1",
        schema_name="ProgramAnalysisIR",
        input_hashes={"task": "abc"},
    )
    other_model_key = gate.model_call_key(
        role="program_analyzer",
        intent="initial-analysis",
        provider="anthropic",
        model="claude-test",
        prompt_profile_version="claude-program-analyzer-v1",
        schema_name="ProgramAnalysisIR",
        input_hashes={"task": "abc"},
    )

    assert key != other_model_key
    assert gate.reserve(key) is True
    assert gate.reserve(key) is False
    gate.complete(key)
    assert gate.reserve(key) is False


def test_dispatch_gate_tool_runs_block_only_active_and_hold_windows() -> None:
    now = datetime(2026, 5, 25, tzinfo=UTC)
    gate = DispatchGate("run", clock=lambda: now)
    key = gate.tool_run_key(
        candidate_id="cand0",
        tool_flow="open",
        input_artifact_hash="rtl-hash",
        tool_config_hash="config-hash",
    )

    assert gate.reserve_active(key) is True
    assert gate.reserve_active(key) is False
    gate.complete(key, hold_seconds=5)
    assert gate.reserve_active(key) is False

    now = now + timedelta(seconds=6)
    assert gate.reserve_active(key) is True


def test_dispatch_gate_repair_and_write_keys_include_candidate_scope() -> None:
    gate = DispatchGate("run")

    repair_key = gate.repair_key(
        candidate_id="cand0",
        failure_signature="compile:error:line-7",
        blamed_anchor="rtl:top",
    )
    other_candidate_repair_key = gate.repair_key(
        candidate_id="cand1",
        failure_signature="compile:error:line-7",
        blamed_anchor="rtl:top",
    )
    write_key = gate.write_proposal_key(candidate_id="cand0", semantic_anchor="rtl:top")

    assert repair_key != other_candidate_repair_key
    assert repair_key != write_key
    assert gate.reserve_active(repair_key) is True
    assert gate.reserve_active(repair_key) is False
    gate.release(repair_key)
    assert gate.reserve_active(repair_key) is True
