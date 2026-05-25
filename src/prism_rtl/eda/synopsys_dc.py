from prism_rtl.eda.tool_runner import DetectOnlyToolAdapter, commercial_tool_specs


def make_adapter() -> DetectOnlyToolAdapter:
    return DetectOnlyToolAdapter(
        "commercial", [spec for spec in commercial_tool_specs() if spec.tool_name == "dc_shell"]
    )
