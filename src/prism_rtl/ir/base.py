from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PrismBaseModel(BaseModel):
    """Base class for persisted PRISM-RTL IR schemas."""

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        use_enum_values=True,
        str_strip_whitespace=True,
    )

    schema_version: str = Field(default="0.1")

    def stable_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=False)

    def stable_json(self) -> str:
        return json.dumps(self.stable_dict(), sort_keys=True, separators=(",", ":"))

    def stable_hash(self) -> str:
        return sha256_text(self.stable_json())


class PrismStrEnum(StrEnum):
    """String enum with stable serialization."""


def utc_now() -> datetime:
    return datetime.now(UTC)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stable_json_hash(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return sha256_text(text)
