from __future__ import annotations

from pathlib import Path

from prism_rtl.harness.anchors import file_anchor, ir_anchor
from prism_rtl.ir.program import ProgramAnalysisIR


def test_file_anchor_uses_content_hash(tmp_path: Path) -> None:
    artifact = tmp_path / "module.sv"
    artifact.write_text("module m; endmodule\n", encoding="utf-8")

    first = file_anchor(artifact, producer="test", stage="rtl_generation")
    artifact.write_text("module m2; endmodule\n", encoding="utf-8")
    second = file_anchor(artifact, producer="test", stage="rtl_generation")

    assert first.hash != second.hash
    assert first.anchor.endswith(first.hash)


def test_ir_anchor_is_stable_for_same_payload() -> None:
    analysis = ProgramAnalysisIR(task_id="t", language="python", source_hashes={"a.py": "abc"})

    first = ir_anchor("analysis", analysis, producer="test", stage="program_analysis")
    second = ir_anchor("analysis", analysis, producer="test", stage="program_analysis")

    assert first.hash == second.hash
