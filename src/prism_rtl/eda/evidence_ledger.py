from __future__ import annotations

from prism_rtl.ir.evidence import ToolRunEvidenceIR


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
