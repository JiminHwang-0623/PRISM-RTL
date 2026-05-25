from __future__ import annotations

from prism_rtl.eda.evidence_ledger import EvidenceLedger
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
