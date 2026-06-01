from __future__ import annotations

from prism_rtl.ir.base import PrismStrEnum


class RunStage(PrismStrEnum):
    INPUT_INGESTED = "input_ingested"
    RUNBOARD_INITIALIZED = "runboard_initialized"
    PROVIDER_AND_TOOL_DOCTOR = "provider_and_tool_doctor"
    BENCHMARK_PREPARED = "benchmark_prepared"
    PROGRAM_ANALYZED = "program_analyzed"
    GOLDEN_BEHAVIOR_RESOLVED = "golden_behavior_resolved"
    HARDWARE_CONTRACT_RESOLVED = "hardware_contract_resolved"
    MICROARCHITECTURE_PLANNED = "microarchitecture_planned"
    WORK_ORDERS_DISPATCHED = "work_orders_dispatched"
    RTL_AND_TESTBENCH_GENERATED = "rtl_and_testbench_generated"
    SIMULATION_EVIDENCE_COLLECTED = "simulation_evidence_collected"
    SYNTHESIS_EVIDENCE_COLLECTED = "synthesis_evidence_collected"
    EQUIVALENCE_EVIDENCE_COLLECTED = "equivalence_evidence_collected"
    TIMING_EVIDENCE_COLLECTED = "timing_evidence_collected"
    FAILURE_ROUTED = "failure_routed"
    REPAIR_OR_REPLAN = "repair_or_replan"
    RUNPACKAGE_FINALIZED = "runpackage_finalized"


class AgentMode(PrismStrEnum):
    INQUIRY = "inquiry"
    RESEARCH = "research"
    PLAN = "plan"
    EXECUTE = "execute"
    REVIEW = "review"
    REPAIR = "repair"


class AgentRole(PrismStrEnum):
    TEAM_LEADER = "team_leader"
    PROGRAM_ANALYZER = "program_analyzer"
    CONTRACT_RESOLVER = "contract_resolver"
    MICROARCHITECTURE_PLANNER = "microarchitecture_planner"
    RTL_GENERATOR = "rtl_generator"
    VERIFICATION_PLANNER = "verification_planner"
    EDA_DRIVER = "eda_driver"
    EDA_TRIAGE = "eda_triage"
    FAILURE_ROUTER = "failure_router"
    REPAIR_AGENT = "repair_agent"
    REVIEWER = "reviewer"
    PACKAGE_REVIEWER = "package_reviewer"
    MEMORY_CURATOR = "memory_curator"
