from __future__ import annotations

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class PipelineStageIR(PrismBaseModel):
    stage_id: str
    operations: list[str]
    latency_cycles: int = Field(ge=0)
    resources: list[str] = Field(default_factory=list)


class ResourceBindingIR(PrismBaseModel):
    resource_id: str
    kind: str
    count: int = Field(ge=1)
    bound_operations: list[str] = Field(default_factory=list)


class MemoryBankIR(PrismBaseModel):
    memory_id: str
    banks: int = Field(ge=1)
    read_ports: int = Field(ge=0)
    write_ports: int = Field(ge=0)
    access_pattern: str = "sequential"


class ScheduleEdgeIR(PrismBaseModel):
    producer: str
    consumer: str
    latency_cycles: int = Field(ge=0)


class MicroarchitecturePlanIR(PrismBaseModel):
    candidate_id: str
    task_id: str
    summary: str
    pipeline_stages: list[PipelineStageIR]
    schedule: list[ScheduleEdgeIR] = Field(default_factory=list)
    resource_bindings: list[ResourceBindingIR] = Field(default_factory=list)
    memory_banks: list[MemoryBankIR] = Field(default_factory=list)
    buffering: list[str] = Field(default_factory=list)
    interface_adapter: str = "start_done"
    control_fsm: list[str] = Field(default_factory=list)
    expected_latency_cycles: int | None = Field(default=None, ge=0)
    expected_initiation_interval: int | None = Field(default=None, ge=1)
    rationale: str = ""


class MicroarchitecturePlanSetIR(PrismBaseModel):
    task_id: str
    candidates: list[MicroarchitecturePlanIR] = Field(min_length=2)
