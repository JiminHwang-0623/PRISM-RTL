from __future__ import annotations

from prism_rtl.eda.evidence_ledger import EvidenceLedger, evidence_replay_metadata_blockers
from prism_rtl.ir.base import sha256_text
from prism_rtl.ir.evidence import ToolRunEvidenceIR


def test_evidence_ledger_filters_current_records() -> None:
    ledger = EvidenceLedger()
    current = ToolRunEvidenceIR(
        run_id="run",
        candidate_id="cand",
        tool_flow="fake",
        tool_name="fake",
        gate_level="parse",
        command=["fake"],
        cwd=".",
        timeout_seconds=1,
        verdict="pass",
        status="fake-only",
        log_digest="abc",
    )
    stale = current.model_copy(update={"status": "stale", "log_digest": "def"})

    ledger.add_many([current, stale])

    assert ledger.current() == [current]
    assert len(ledger.all()) == 2


def test_evidence_replay_metadata_blockers_reject_missing_replay_fields() -> None:
    evidence = ToolRunEvidenceIR(
        run_id="run",
        candidate_id="cand",
        tool_flow="fake",
        tool_name="fake",
        gate_level="parse",
        command=["fake"],
        cwd=".",
        timeout_seconds=1,
        verdict="pass",
        status="fake-only",
        log_digest="abc",
    )

    blockers = evidence_replay_metadata_blockers(
        [evidence],
        expected_contract_hash="contract",
        require_state_contract=True,
    )

    assert any("contract hash mismatch" in blocker for blocker in blockers)
    assert any("missing contract_hash" in blocker for blocker in blockers)
    assert any("missing tool_config_hash" in blocker for blocker in blockers)
    assert any("missing environment_fingerprint" in blocker for blocker in blockers)


def test_evidence_replay_metadata_blockers_accept_redacted_fingerprint() -> None:
    evidence = ToolRunEvidenceIR(
        run_id="run",
        candidate_id="cand",
        tool_flow="fake",
        tool_name="fake",
        gate_level="parse",
        command=["fake"],
        cwd=".",
        timeout_seconds=1,
        verdict="pass",
        status="fake-only",
        contract_hash="contract",
        tool_config_hash="config",
        environment_fingerprint={
            "tool_flow": "fake",
            "tool_name": "fake",
            "tool_available": "true",
            "tool_path_kind": "built-in",
            "tool_path_sha256": sha256_text("built-in"),
            "python_version": "3.11.0",
            "platform_system": "Linux",
            "platform_machine": "x86_64",
        },
        log_digest="abc",
    )

    assert evidence_replay_metadata_blockers([evidence], expected_contract_hash="contract") == []
