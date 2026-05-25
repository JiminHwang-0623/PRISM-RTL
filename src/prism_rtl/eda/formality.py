from prism_rtl.eda.tool_runner import DetectOnlyToolAdapter


def make_adapter() -> DetectOnlyToolAdapter:
    return DetectOnlyToolAdapter("commercial", ["fm_shell"])
