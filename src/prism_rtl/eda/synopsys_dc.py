from prism_rtl.eda.tool_runner import CommercialToolAdapter, commercial_tool_specs


def make_adapter() -> CommercialToolAdapter:
    return CommercialToolAdapter(
        [spec for spec in commercial_tool_specs() if spec.tool_name == "dc_shell"]
    )
