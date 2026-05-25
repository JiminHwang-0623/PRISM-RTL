from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class PortIR(PrismBaseModel):
    name: str
    width: int = Field(gt=0)
    direction: Literal["input", "output", "inout"]
    signed: bool = False


class LatencyPolicyIR(PrismBaseModel):
    kind: Literal["fixed", "variable", "target"]
    cycles: int | None = Field(default=None, ge=0)
    max_cycles: int | None = Field(default=None, ge=0)


class ThroughputPolicyIR(PrismBaseModel):
    initiation_interval: int | None = Field(default=None, ge=1)
    target_samples_per_cycle: float | None = Field(default=None, gt=0)


class HardwareContractIR(PrismBaseModel):
    top_module: str
    clock: str = "clk"
    reset: str = "rst_n"
    reset_active_low: bool = True
    interface_protocol: str = "start_done"
    input_ports: list[PortIR] = Field(default_factory=list)
    output_ports: list[PortIR] = Field(default_factory=list)
    latency: LatencyPolicyIR
    throughput: ThroughputPolicyIR = Field(default_factory=ThroughputPolicyIR)
    resource_constraints: dict[str, int | float | str] = Field(default_factory=dict)
    test_vectors: list[dict[str, Any]] = Field(default_factory=list)


class ReferenceProgramIR(PrismBaseModel):
    path: str
    hash: str | None = None
    runner: str
    determinism: Literal["deterministic", "seeded", "external"] = "deterministic"
    input_serialization: str = "yaml"
    output_serialization: str = "text"


class ProgramTaskIR(PrismBaseModel):
    task_id: str
    name: str
    language: Literal["python", "c", "cpp"]
    root: str = "."
    sources: list[str]
    reference: ReferenceProgramIR
    hardware_contract: HardwareContractIR
    metadata: dict[str, str] = Field(default_factory=dict)

    def resolve(self, path: str) -> Path:
        return Path(self.root) / path
