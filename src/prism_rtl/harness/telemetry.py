from __future__ import annotations

import json
from collections.abc import Mapping
from os import PathLike
from pathlib import Path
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
        self.events: list[dict[str, Any]] = []

    def record(self, event: str, payload: dict[str, Any]) -> None:
        row = {"ts": utc_now().isoformat(), "event": event, "payload": payload}
        self.events.append(row)
        self.workspace.append_jsonl("telemetry.jsonl", row)


def load_telemetry_events(path: str | PathLike[str]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    telemetry_path = Path(path)
    if not telemetry_path.exists():
        return events
    for line in telemetry_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if isinstance(row, Mapping):
            events.append(dict(row))
    return events
