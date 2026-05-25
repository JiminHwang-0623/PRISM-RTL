from __future__ import annotations

from collections.abc import Callable

import pytest

from prism_rtl.eda import commercial_tool_specs
from prism_rtl.eda.formality import make_adapter as make_formality_adapter
from prism_rtl.eda.primetime import make_adapter as make_primetime_adapter
from prism_rtl.eda.synopsys_dc import make_adapter as make_dc_adapter
from prism_rtl.eda.synopsys_vcs import make_adapter as make_vcs_adapter
from prism_rtl.eda.tool_runner import CommercialToolAdapter, DetectOnlyToolAdapter, ToolAdapter


def test_commercial_tool_specs_cover_synopsys_gate_ladder() -> None:
    specs = commercial_tool_specs()

    assert [(spec.tool_name, spec.gate_level) for spec in specs] == [
        ("vcs", "compile"),
        ("dc_shell", "synth"),
        ("fm_shell", "equiv"),
        ("pt_shell", "timing"),
    ]
    assert all(spec.tool_flow == "commercial" for spec in specs)
    assert all(spec.command for spec in specs)


@pytest.mark.parametrize(
    ("factory", "tool_name", "gate_level"),
    [
        (make_vcs_adapter, "vcs", "compile"),
        (make_dc_adapter, "dc_shell", "synth"),
        (make_formality_adapter, "fm_shell", "equiv"),
        (make_primetime_adapter, "pt_shell", "timing"),
    ],
)
def test_synopsys_adapter_modules_expose_single_tool_specs(
    factory: Callable[[], ToolAdapter], tool_name: str, gate_level: str
) -> None:
    adapter = factory()

    assert adapter.tool_flow == "commercial"
    if tool_name in {"vcs", "dc_shell"}:
        assert isinstance(adapter, CommercialToolAdapter)
    else:
        assert isinstance(adapter, DetectOnlyToolAdapter)
    assert len(adapter.specs) == 1
    assert adapter.specs[0].tool_name == tool_name
    assert adapter.specs[0].gate_level == gate_level
    assert adapter.specs[0].claim_scope.endswith("-plan")
