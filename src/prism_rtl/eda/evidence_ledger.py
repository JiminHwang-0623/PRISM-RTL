from __future__ import annotations

from collections.abc import Iterable

from prism_rtl.ir.evidence import ToolRunEvidenceIR

REQUIRED_ENVIRONMENT_FINGERPRINT_KEYS = (
    "tool_flow",
    "tool_name",
    "tool_available",
    "tool_path_kind",
    "tool_path_sha256",
    "python_version",
    "platform_system",
    "platform_machine",
)


class EvidenceLedger:
    def __init__(self) -> None:
        self._records: list[ToolRunEvidenceIR] = []

    def add_many(self, evidence: list[ToolRunEvidenceIR]) -> None:
        self._records.extend(evidence)

    def current(self) -> list[ToolRunEvidenceIR]:
        return [
            record
            for record in self._records
            if record.status in {"current", "fake-only", "paper-claimable"}
        ]

    def all(self) -> list[ToolRunEvidenceIR]:
        return list(self._records)


def evidence_replay_metadata_blockers(
    evidence: Iterable[ToolRunEvidenceIR],
    *,
    expected_contract_hash: str | None = None,
    require_state_contract: bool = False,
) -> list[str]:
    evidence_items = list(evidence)
    blockers: list[str] = []
    if require_state_contract and not expected_contract_hash and evidence_items:
        blockers.append("run replay metadata missing state.json contract_hash")

    for index, item in enumerate(evidence_items):
        source = f"evidence[{index}]:{item.candidate_id}:{item.gate_level}"
        if expected_contract_hash and item.contract_hash != expected_contract_hash:
            blockers.append(f"contract hash mismatch: {source}")
        if not item.contract_hash:
            blockers.append(f"evidence replay metadata missing contract_hash: {source}")
        if not item.tool_config_hash:
            blockers.append(f"evidence replay metadata missing tool_config_hash: {source}")

        fingerprint = item.environment_fingerprint
        if not fingerprint:
            blockers.append(f"evidence replay metadata missing environment_fingerprint: {source}")
            continue
        if "tool_path" in fingerprint:
            blockers.append(f"evidence replay metadata includes raw tool path: {source}")

        for key in REQUIRED_ENVIRONMENT_FINGERPRINT_KEYS:
            if key not in fingerprint or (key != "tool_path_sha256" and not fingerprint.get(key)):
                blockers.append(
                    f"evidence replay metadata missing environment_fingerprint.{key}: {source}"
                )
        if fingerprint.get("tool_flow") != item.tool_flow:
            blockers.append(f"evidence replay metadata tool_flow mismatch: {source}")
        if fingerprint.get("tool_name") != item.tool_name:
            blockers.append(f"evidence replay metadata tool_name mismatch: {source}")
        if fingerprint.get("tool_available") not in {"true", "false"}:
            blockers.append(f"evidence replay metadata invalid tool_available: {source}")
        if fingerprint.get("tool_available") == "true" and not fingerprint.get("tool_path_sha256"):
            blockers.append(
                f"evidence replay metadata missing environment_fingerprint.tool_path_sha256: "
                f"{source}"
            )
    return blockers
