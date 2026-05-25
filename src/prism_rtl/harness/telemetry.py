from __future__ import annotations

from typing import Any

from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.base import utc_now

SECRET_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "LICENSE")


def redact_env(env: dict[str, str]) -> dict[str, str]:
    redacted: dict[str, str] = {}
    for key, value in env.items():
        if any(marker in key.upper() for marker in SECRET_MARKERS):
            redacted[key] = "<redacted>"
        else:
            redacted[key] = value
    return redacted


class TelemetrySink:
    def __init__(self, workspace: RunWorkspace) -> None:
        self.workspace = workspace

    def record(self, event: str, payload: dict[str, Any]) -> None:
        self.workspace.append_jsonl(
            "telemetry.jsonl",
            {"ts": utc_now().isoformat(), "event": event, "payload": payload},
        )
