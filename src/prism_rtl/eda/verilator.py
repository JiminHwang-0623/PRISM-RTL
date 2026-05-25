from prism_rtl.eda.tool_runner import DetectOnlyToolAdapter, open_tool_specs


def make_adapter() -> DetectOnlyToolAdapter:
    return DetectOnlyToolAdapter(
        "open", [spec for spec in open_tool_specs() if spec.tool_name == "verilator"]
    )
