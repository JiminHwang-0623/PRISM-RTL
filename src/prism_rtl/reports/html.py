from __future__ import annotations


def render_html(markdown: str) -> str:
    escaped = markdown.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (
        "<!doctype html><meta charset='utf-8'><title>PRISM-RTL Report</title>"
        f"<pre>{escaped}</pre>\n"
    )
