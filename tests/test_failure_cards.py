from __future__ import annotations

from prism_rtl.eda.failure_normalizer import FailureNormalizer
from prism_rtl.ir.evidence import ToolRunEvidenceIR


def test_failure_normalizer_routes_parse_failures_to_rtl_generation() -> None:
    evidence = ToolRunEvidenceIR(
        run_id="run",
        candidate_id="cand",
        tool_flow="fake",
        tool_name="fake",
        gate_level="parse",
        command=["fake"],
        cwd=".",
        timeout_seconds=1,
        return_code=1,
        verdict="fail",
        status="fake-only",
        log_digest="abc",
        failure_summary="syntax error",
    )

    failure = FailureNormalizer().normalize(evidence)

    assert failure.blamed_stage == "rtl_generation"
    assert failure.repair_actions
