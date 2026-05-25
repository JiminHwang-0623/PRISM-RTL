from prism_rtl.eda.tool_runner import OpenSourceToolAdapter, open_tool_specs


def make_adapter() -> OpenSourceToolAdapter:
    return OpenSourceToolAdapter(
        [spec for spec in open_tool_specs() if spec.tool_name == "verilator"]
    )
