from __future__ import annotations

from collections.abc import Callable

import pytest

from prism_rtl.eda import open_tool_specs
from prism_rtl.eda.iverilog import make_adapter as make_iverilog_adapter
from prism_rtl.eda.tool_runner import OpenSourceToolAdapter
from prism_rtl.eda.verilator import make_adapter as make_verilator_adapter
from prism_rtl.eda.vvp import make_adapter as make_vvp_adapter
from prism_rtl.eda.yosys import make_adapter as make_yosys_adapter


def test_open_tool_specs_cover_optional_gate_ladder() -> None:
    specs = open_tool_specs()

    assert [(spec.tool_name, spec.gate_level) for spec in specs] == [
        ("verilator", "compile"),
        ("iverilog", "compile"),
        ("vvp", "sim_gold"),
        ("yosys", "synth"),
    ]
    assert all(spec.tool_flow == "open" for spec in specs)
    assert all(spec.command for spec in specs)


@pytest.mark.parametrize(
    ("factory", "tool_name", "gate_level"),
    [
        (make_verilator_adapter, "verilator", "compile"),
        (make_iverilog_adapter, "iverilog", "compile"),
        (make_vvp_adapter, "vvp", "sim_gold"),
        (make_yosys_adapter, "yosys", "synth"),
    ],
)
def test_open_adapter_modules_expose_single_tool_specs(
    factory: Callable[[], OpenSourceToolAdapter], tool_name: str, gate_level: str
) -> None:
    adapter = factory()

    assert adapter.tool_flow == "open"
    assert len(adapter.specs) == 1
    assert adapter.specs[0].tool_name == tool_name
    assert adapter.specs[0].gate_level == gate_level
    if tool_name == "vvp":
        assert adapter.specs[0].claim_scope == "golden-simulation"
    else:
        assert adapter.specs[0].claim_scope.endswith("-plan")
