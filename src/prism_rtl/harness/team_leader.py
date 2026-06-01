from __future__ import annotations

import json
import subprocess
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeVar, cast

from prism_rtl.agents.memory_curator import MemoryCurator
from prism_rtl.agents.microarchitecture_planner import DeterministicMicroarchitecturePlanner
from prism_rtl.agents.program_analyzer import DeterministicProgramAnalyzer
from prism_rtl.agents.repair_agent import DeterministicRepairAgent
from prism_rtl.agents.rtl_generator import DeterministicRTLGenerator
from prism_rtl.agents.verification_planner import DeterministicVerificationPlanner
from prism_rtl.config import RunConfig, load_price_table
from prism_rtl.eda.evidence_ledger import evidence_replay_metadata_blockers
from prism_rtl.eda.failure_normalizer import FailureNormalizer
from prism_rtl.eda.tool_runner import adapter_for
from prism_rtl.eda.tool_runner import tool_config_hash as compute_tool_config_hash
from prism_rtl.experiments.metrics import evidence_confidence_from_statuses
from prism_rtl.experiments.telemetry import summarize_run_usage
from prism_rtl.harness.anchors import file_anchor, ir_anchor
from prism_rtl.harness.dispatch_gate import DispatchGate
from prism_rtl.harness.routing import TeamLeaderRoutingPolicy
from prism_rtl.harness.run_state import RunState
from prism_rtl.harness.telemetry import TelemetrySink
from prism_rtl.harness.transaction import TransactionManager, TransactionRejected
from prism_rtl.harness.work_order_context import (
    WorkOrderAgentContextManifestIR,
    build_work_order_agent_context,
)
from prism_rtl.harness.work_orders import (
    complete_team_leader_work_order,
    issue_team_leader_work_order,
)
from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.anchors import ArtifactAnchorIR
from prism_rtl.ir.artifacts import RTLArtifactIR
from prism_rtl.ir.base import PrismBaseModel, stable_json_hash
from prism_rtl.ir.episode import CandidateEpisodeIR, CandidateReviewIR
from prism_rtl.ir.evidence import FailureCardIR, ToolRunEvidenceIR
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanSetIR
from prism_rtl.ir.reasoning import ReasoningArtifactIR
from prism_rtl.ir.repair import RepairAttemptIR
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.ir.transaction import PatchBundleIR, ProposalEnvelopeIR, ProposalIntentIR
from prism_rtl.ir.verification import VerificationPlanIR
from prism_rtl.llm.model_outputs import ProgramAnalysisModelOutputIR
from prism_rtl.llm.prompt_profiles import profile_for
from prism_rtl.llm.router import ProviderRouter
from prism_rtl.llm.types import ModelCallResultIR
from prism_rtl.memory.models import MemoryPromotionRunIR, MemorySnapshotIR
from prism_rtl.memory.sqlite_store import MemoryStore
from prism_rtl.memory.write_gate import MemoryWriteGate
from prism_rtl.package.manifest import build_run_package_manifest
from prism_rtl.reasoning.templates import write_reasoning_artifacts
from prism_rtl.reports.html import render_html
from prism_rtl.reports.markdown import render_run_report
from prism_rtl.tools import build_default_registry

T = TypeVar("T", bound=PrismBaseModel)


@dataclass
class RunResult:
    run_id: str
    run_dir: str
    report_path: str
    report_html_path: str
    state_hash: str
    verdict: str
    memory_db_path: str | None = None
    memory_version: int | None = None
    memory_snapshot_path: str | None = None
    memory_promotions_path: str | None = None
    usage_summary_path: str | None = None
    run_package_manifest_path: str | None = None
    runtime_seconds: float = 0.0
    runtime_display: str = "0s"
    model_call_count: int = 0
    estimated_api_cost_usd: str | None = None


class TeamLeader:
    def __init__(self, config: RunConfig) -> None:
        self.config = config
        self.analyzer = DeterministicProgramAnalyzer()
        self.planner = DeterministicMicroarchitecturePlanner()
        self.rtl_generator = DeterministicRTLGenerator()
        self.verification_planner = DeterministicVerificationPlanner()
        self.repair_agent = DeterministicRepairAgent()
        self.failure_normalizer = FailureNormalizer()
        self.memory_curator = MemoryCurator()
        self.memory_gate = MemoryWriteGate()

    def run(self, task: ProgramTaskIR) -> RunResult:
        run_started = time.perf_counter()
        workspace = RunWorkspace.create(self.config.run_root_path)
        run_state = RunState.start(workspace.run_id, task, self.config)
        telemetry = TelemetrySink(workspace)
        tx = TransactionManager(run_state)
        dispatch_gate = DispatchGate(workspace.run_id)
        provider_router = ProviderRouter(self.config)
        routing_policy = TeamLeaderRoutingPolicy()
        work_order_context_manifests: dict[str, WorkOrderAgentContextManifestIR] = {}
        memory_snapshot: MemorySnapshotIR | None = None
        memory_snapshot_path: Path | None = None
        memory_promotions_path: Path | None = None
        memory_store = MemoryStore(self.config.memory_db_path)
        if self.config.memory_version is not None:
            memory_snapshot = memory_store.load_version(self.config.memory_version)
            memory_snapshot_path = workspace.write_json("memory_snapshot.json", memory_snapshot)
        telemetry.record(
            "run_started",
            {
                "task_id": task.task_id,
                "provider": self.config.provider,
                "model": self.config.model,
                "role_provider_overrides": self.config.role_provider_overrides,
                "role_model_override_roles": sorted(self.config.role_model_overrides),
                "tool_flow": self.config.tool_flow,
                "dry_run": self.config.dry_run,
                "mode": self.config.mode,
                "memory_db_path": self.config.memory_db_path.as_posix(),
                "memory_version": self.config.memory_version,
            },
        )
        if memory_snapshot is not None:
            telemetry.record(
                "memory_version_loaded",
                {
                    "version_id": memory_snapshot.version.id,
                    "items": len(memory_snapshot.items),
                    "path": memory_snapshot_path.as_posix() if memory_snapshot_path else None,
                },
            )

        deterministic_analysis = self.analyzer.analyze(task)
        analysis_payload = _task_payload(
            task,
            {
                "instruction": (
                    "Produce ProgramAnalysisIR for the reference program and "
                    "hardware contract. Keep assumptions explicit and preserve "
                    "source_hashes exactly."
                ),
                "fallback_analysis": deterministic_analysis.model_dump(mode="json"),
            },
        )
        model_analysis = ProgramAnalysisModelOutputIR.from_program_analysis(deterministic_analysis)
        analysis_call = _call_structured_with_gate(
            provider_router,
            routing_policy,
            run_state,
            dispatch_gate,
            telemetry,
            role="program_analyzer",
            intent=f"{task.task_id}:program_analysis",
            user_payload=analysis_payload,
            schema=ProgramAnalysisModelOutputIR,
            fake_value=model_analysis,
            work_order_context_manifests=work_order_context_manifests,
        )
        telemetry.record("model_call", analysis_call.telemetry_payload())
        analysis = analysis_call.parsed.to_program_analysis()
        analysis_anchor = ir_anchor(
            "program_analysis",
            analysis,
            producer=f"{analysis_call.provider}:program_analyzer",
            stage="program_analysis",
            semantic_anchor="ProgramAnalysisIR",
        )
        _commit_with_write_gate(
            tx,
            dispatch_gate,
            telemetry,
            ProposalEnvelopeIR(
                proposal_id=uuid.uuid4().hex,
                run_id=workspace.run_id,
                agent_role="program_analyzer",
                base_state_hash=run_state.state.state_hash,
                read_set=[],
                write_set=[analysis_anchor],
                intent=ProposalIntentIR(
                    stage="program_analysis", summary="Accept validated ProgramAnalysisIR."
                ),
                program_analysis=analysis,
            ),
        )
        telemetry.record("program_analysis_committed", {"state_hash": run_state.state.state_hash})

        deterministic_plans = self.planner.plan(task, analysis)
        plan_set = MicroarchitecturePlanSetIR(
            task_id=task.task_id,
            candidates=deterministic_plans,
        )
        plan_payload = _task_payload(
            task,
            {
                "instruction": (
                    "Produce at least two MicroarchitecturePlanIR candidates. "
                    "Make spatialization, scheduling, resource binding, memory "
                    "banking, expected latency, and expected initiation interval explicit."
                ),
                "program_analysis": analysis.model_dump(mode="json"),
                "fallback_candidates": plan_set.model_dump(mode="json"),
            },
        )
        plan_call = _call_structured_with_gate(
            provider_router,
            routing_policy,
            run_state,
            dispatch_gate,
            telemetry,
            role="microarchitecture_planner",
            intent=f"{task.task_id}:microarchitecture_plan",
            user_payload=plan_payload,
            schema=MicroarchitecturePlanSetIR,
            fake_value=plan_set,
            work_order_context_manifests=work_order_context_manifests,
        )
        telemetry.record("model_call", plan_call.telemetry_payload())
        plans = plan_call.parsed.candidates
        plan_anchors = [
            ir_anchor(
                f"candidate:{plan.candidate_id}",
                plan,
                producer=f"{plan_call.provider}:microarchitecture_planner",
                stage="microarchitecture_plan",
                semantic_anchor=f"stage:{plan.candidate_id}",
            )
            for plan in plans
        ]
        _commit_with_write_gate(
            tx,
            dispatch_gate,
            telemetry,
            ProposalEnvelopeIR(
                proposal_id=uuid.uuid4().hex,
                run_id=workspace.run_id,
                agent_role="microarchitecture_planner",
                base_state_hash=run_state.state.state_hash,
                read_set=[analysis_anchor],
                write_set=plan_anchors,
                intent=ProposalIntentIR(
                    stage="microarchitecture_plan",
                    summary="Accept validated microarchitecture candidates.",
                ),
                microarchitecture_plans=plans,
            ),
        )
        telemetry.record(
            "microarchitecture_plans_committed",
            {"candidates": [plan.candidate_id for plan in plans]},
        )

        tool_adapter = adapter_for(self.config)
        episodes: list[CandidateEpisodeIR] = []
        for plan, plan_anchor in zip(
            plans[: self.config.max_candidates],
            plan_anchors[: self.config.max_candidates],
            strict=True,
        ):
            key = dispatch_gate.key(
                role="candidate_rollout",
                intent=plan.candidate_id,
                input_hashes={"plan": plan_anchor.hash, "analysis": analysis_anchor.hash},
            )
            if not dispatch_gate.reserve(key):
                telemetry.record("dispatch_duplicate_skipped", {"candidate_id": plan.candidate_id})
                continue

            reasoning_work_order = issue_team_leader_work_order(
                run_state=run_state,
                telemetry=telemetry,
                role="reviewer",
                intent=f"{plan.candidate_id}:reasoning_artifacts",
                expected_output_schema="ReasoningArtifactIR[]",
                inputs={
                    "candidate_id": plan.candidate_id,
                    "stage": "reasoning",
                    "plan_id": plan.candidate_id,
                },
                read_set=[analysis_anchor, plan_anchor],
                allowed_tools=["read_file", "rg_search", "artifact_register"],
                expected_artifacts=["dependence_check", "schedule_check", "memory_binding_check"],
                merge_policy="readonly",
            )
            reasoning_artifacts = write_reasoning_artifacts(
                task=task,
                analysis=analysis,
                plan=plan,
                workspace=workspace,
            )
            reasoning_anchors = [
                file_anchor(
                    path=Path(artifact.path),
                    producer="reasoning_templates",
                    stage=artifact.stage,
                    semantic_anchor=f"reasoning:{artifact.artifact_id}",
                )
                for artifact in reasoning_artifacts
            ]
            _run_reasoning_checks(reasoning_artifacts, telemetry)
            _commit_with_write_gate(
                tx,
                dispatch_gate,
                telemetry,
                ProposalEnvelopeIR(
                    proposal_id=uuid.uuid4().hex,
                    run_id=workspace.run_id,
                    candidate_id=plan.candidate_id,
                    agent_role="reviewer",
                    base_state_hash=run_state.state.state_hash,
                    read_set=[analysis_anchor, plan_anchor],
                    write_set=reasoning_anchors,
                    intent=ProposalIntentIR(
                        stage="reasoning",
                        summary="Accept executable reasoning artifact checks.",
                    ),
                    patch_bundle=PatchBundleIR(
                        generated_artifacts=[
                            artifact.model_dump(mode="json") for artifact in reasoning_artifacts
                        ]
                    ),
                ),
            )
            complete_team_leader_work_order(
                run_state=run_state,
                telemetry=telemetry,
                work_order=reasoning_work_order,
                completion_event="reasoning_artifacts_committed",
                output_refs=[artifact.artifact_id for artifact in reasoning_artifacts],
            )

            rtl_work_order = issue_team_leader_work_order(
                run_state=run_state,
                telemetry=telemetry,
                role="rtl_generator",
                intent=f"{plan.candidate_id}:rtl_generation",
                expected_output_schema="RTLArtifactIR",
                inputs={
                    "candidate_id": plan.candidate_id,
                    "stage": "rtl_generation",
                    "top_module": task.hardware_contract.top_module,
                },
                read_set=[analysis_anchor, plan_anchor, *reasoning_anchors],
                allowed_tools=["read_file", "write_file", "edit_file", "artifact_register"],
                expected_artifacts=["rtl"],
                merge_policy="proposal_only",
            )
            rtl = self.rtl_generator.generate(task, plan, workspace)
            rtl_anchors = [
                file_anchor(
                    path=Path(artifact.path),
                    producer="rtl_generator",
                    stage="rtl_generation",
                    semantic_anchor=f"rtl:{rtl.top_module}",
                )
                for artifact in rtl.files
            ]
            _commit_with_write_gate(
                tx,
                dispatch_gate,
                telemetry,
                ProposalEnvelopeIR(
                    proposal_id=uuid.uuid4().hex,
                    run_id=workspace.run_id,
                    candidate_id=plan.candidate_id,
                    agent_role="rtl_generator",
                    base_state_hash=run_state.state.state_hash,
                    read_set=[analysis_anchor, plan_anchor, *reasoning_anchors],
                    write_set=rtl_anchors,
                    intent=ProposalIntentIR(
                        stage="rtl_generation", summary="Accept isolated generated RTL artifacts."
                    ),
                    patch_bundle=PatchBundleIR(generated_artifacts=[rtl.model_dump(mode="json")]),
                ),
            )
            complete_team_leader_work_order(
                run_state=run_state,
                telemetry=telemetry,
                work_order=rtl_work_order,
                completion_event="rtl_generation_committed",
                output_refs=[artifact.path for artifact in rtl.files],
            )

            verification_work_order = issue_team_leader_work_order(
                run_state=run_state,
                telemetry=telemetry,
                role="verification_planner",
                intent=f"{plan.candidate_id}:verification_plan",
                expected_output_schema="VerificationPlanIR",
                inputs={
                    "candidate_id": plan.candidate_id,
                    "stage": "verification_plan",
                    "contract_hash": task.hardware_contract.stable_hash(),
                },
                read_set=[analysis_anchor, plan_anchor, *rtl_anchors],
                allowed_tools=["read_file", "write_file", "edit_file", "artifact_register"],
                expected_artifacts=["testbench", "assertions", "tool_scripts"],
                merge_policy="proposal_only",
            )
            verification = self.verification_planner.plan(task, plan, rtl, workspace)
            verification_anchors = [
                file_anchor(
                    path=Path(artifact.path),
                    producer="verification_planner",
                    stage="verification_plan",
                    semantic_anchor=f"testbench:{plan.candidate_id}",
                )
                for artifact in verification.testbenches
            ]
            _commit_with_write_gate(
                tx,
                dispatch_gate,
                telemetry,
                ProposalEnvelopeIR(
                    proposal_id=uuid.uuid4().hex,
                    run_id=workspace.run_id,
                    candidate_id=plan.candidate_id,
                    agent_role="verification_planner",
                    base_state_hash=run_state.state.state_hash,
                    read_set=rtl_anchors,
                    write_set=verification_anchors,
                    intent=ProposalIntentIR(
                        stage="verification_plan",
                        summary="Accept latency-aware verification artifacts.",
                    ),
                    patch_bundle=PatchBundleIR(
                        generated_artifacts=[verification.model_dump(mode="json")]
                    ),
                ),
            )
            complete_team_leader_work_order(
                run_state=run_state,
                telemetry=telemetry,
                work_order=verification_work_order,
                completion_event="verification_plan_committed",
                output_refs=[artifact.path for artifact in verification.testbenches],
            )

            evidence: list[ToolRunEvidenceIR] = []
            failures: list[FailureCardIR] = []
            repair_attempts: list[RepairAttemptIR] = []
            latest_evidence: list[ToolRunEvidenceIR] = []
            repair_read_anchors: list[ArtifactAnchorIR] = []

            for attempt_index in range(self.config.max_repairs + 1):
                tool_input_hash = _tool_input_hash(rtl, verification)
                tool_config_hash = compute_tool_config_hash(self.config)
                tool_key = dispatch_gate.tool_run_key(
                    candidate_id=plan.candidate_id,
                    tool_flow=self.config.tool_flow,
                    input_artifact_hash=tool_input_hash,
                    tool_config_hash=tool_config_hash,
                )
                if not dispatch_gate.reserve_active(tool_key):
                    telemetry.record(
                        "dispatch_duplicate_skipped",
                        {
                            "kind": "tool_run",
                            "candidate_id": plan.candidate_id,
                            "tool_flow": self.config.tool_flow,
                        },
                    )
                    raise RuntimeError(
                        f"Duplicate active tool run for candidate {plan.candidate_id}"
                    )
                telemetry.record(
                    "dispatch_reserved",
                    {
                        "kind": "tool_run",
                        "candidate_id": plan.candidate_id,
                        "tool_flow": self.config.tool_flow,
                        "input_artifact_hash": tool_input_hash,
                        "tool_config_hash": tool_config_hash,
                    },
                )
                eda_work_order = issue_team_leader_work_order(
                    run_state=run_state,
                    telemetry=telemetry,
                    role="eda_driver",
                    intent=f"{plan.candidate_id}:tool_flow:{attempt_index}",
                    expected_output_schema="ToolRunEvidenceIR[]",
                    inputs={
                        "candidate_id": plan.candidate_id,
                        "stage": "tool_flow",
                        "attempt_index": attempt_index,
                        "tool_flow": self.config.tool_flow,
                        "tool_input_hash": tool_input_hash,
                        "tool_config_hash": tool_config_hash,
                    },
                    read_set=[*rtl_anchors, *verification_anchors, *repair_read_anchors],
                    allowed_tools=[
                        "read_file",
                        "list_dir",
                        "run_shell",
                        "task_start",
                        "task_status",
                        "task_output",
                        "task_cancel",
                        "artifact_register",
                    ],
                    expected_artifacts=["eda_trajectory", "tool_logs", "normalized_evidence"],
                    timeout_seconds=900,
                    retry_policy={"max_attempts": 1, "timeout_seconds": 900},
                    merge_policy="proposal_only",
                )
                try:
                    latest_evidence = tool_adapter.run(
                        run_id=workspace.run_id,
                        candidate_id=plan.candidate_id,
                        rtl=rtl,
                        verification=verification,
                        config=self.config,
                    )
                    _ensure_replayable_tool_evidence(
                        latest_evidence,
                        expected_contract_hash=verification.contract_hash,
                    )
                except Exception:
                    dispatch_gate.release(tool_key)
                    raise
                dispatch_gate.complete(tool_key)
                telemetry.record(
                    "dispatch_completed",
                    {
                        "kind": "tool_run",
                        "candidate_id": plan.candidate_id,
                        "tool_flow": self.config.tool_flow,
                    },
                )
                evidence.extend(latest_evidence)
                evidence_anchors = [
                    ir_anchor(
                        (
                            f"evidence:{item.candidate_id}:attempt:{attempt_index}:"
                            f"{item.gate_level}:{item.log_digest}"
                        ),
                        item,
                        producer="eda_driver",
                        stage="tool_flow",
                        semantic_anchor=f"tool_run:{item.log_digest}:attempt:{attempt_index}",
                    )
                    for item in latest_evidence
                ]
                _commit_with_write_gate(
                    tx,
                    dispatch_gate,
                    telemetry,
                    ProposalEnvelopeIR(
                        proposal_id=uuid.uuid4().hex,
                        run_id=workspace.run_id,
                        candidate_id=plan.candidate_id,
                        agent_role="eda_driver",
                        base_state_hash=run_state.state.state_hash,
                        read_set=[*rtl_anchors, *verification_anchors, *repair_read_anchors],
                        write_set=evidence_anchors,
                        intent=ProposalIntentIR(
                            stage="tool_flow", summary="Record normalized tool evidence."
                        ),
                        evidence=latest_evidence,
                    ),
                )
                complete_team_leader_work_order(
                    run_state=run_state,
                    telemetry=telemetry,
                    work_order=eda_work_order,
                    completion_event="tool_evidence_committed",
                    output_refs=[item.log_digest for item in latest_evidence],
                )

                attempt_failures = [
                    self.failure_normalizer.normalize(item)
                    for item in latest_evidence
                    if item.verdict == "fail"
                ]
                if not attempt_failures:
                    break

                failures.extend(attempt_failures)
                failure_anchors = [
                    ir_anchor(
                        f"failure:{failure.candidate_id}:attempt:{attempt_index}:{failure.failure_id}",
                        failure,
                        producer="failure_router",
                        stage="repair",
                        semantic_anchor=(
                            f"failure:{failure.candidate_id}:{failure.recurrence_signature}"
                        ),
                    )
                    for failure in attempt_failures
                ]
                _commit_with_write_gate(
                    tx,
                    dispatch_gate,
                    telemetry,
                    ProposalEnvelopeIR(
                        proposal_id=uuid.uuid4().hex,
                        run_id=workspace.run_id,
                        candidate_id=plan.candidate_id,
                        agent_role="failure_router",
                        base_state_hash=run_state.state.state_hash,
                        read_set=evidence_anchors,
                        write_set=failure_anchors,
                        intent=ProposalIntentIR(
                            stage="repair",
                            summary="Record stage-aware failure routing for failed evidence.",
                        ),
                        failures=attempt_failures,
                    ),
                )
                telemetry.record(
                    "failure_routed",
                    {
                        "candidate_id": plan.candidate_id,
                        "attempt_index": attempt_index,
                        "failures": [
                            failure.model_dump(mode="json") for failure in attempt_failures
                        ],
                    },
                )

                if attempt_index >= self.config.max_repairs:
                    break

                for failure, failure_anchor in zip(attempt_failures, failure_anchors, strict=True):
                    repair_key = dispatch_gate.repair_key(
                        candidate_id=plan.candidate_id,
                        failure_signature=failure.recurrence_signature,
                        blamed_anchor=_primary_blamed_anchor(failure),
                    )
                    if not dispatch_gate.reserve_active(repair_key):
                        telemetry.record(
                            "repair_duplicate_skipped",
                            {
                                "candidate_id": plan.candidate_id,
                                "failure_id": failure.failure_id,
                                "blamed_anchor": _primary_blamed_anchor(failure),
                            },
                        )
                        continue
                    repair_work_order = issue_team_leader_work_order(
                        run_state=run_state,
                        telemetry=telemetry,
                        role="repair_agent",
                        intent=f"{plan.candidate_id}:repair:{failure.failure_id}",
                        expected_output_schema="RepairAttemptIR",
                        inputs={
                            "candidate_id": plan.candidate_id,
                            "stage": "repair",
                            "failure_id": failure.failure_id,
                            "recurrence_signature": failure.recurrence_signature,
                            "attempt_index": attempt_index + 1,
                            "blamed_anchor": _primary_blamed_anchor(failure),
                        },
                        read_set=[failure_anchor],
                        allowed_tools=[
                            "read_file",
                            "edit_file",
                            "apply_patch",
                            "artifact_register",
                        ],
                        expected_artifacts=["repair_proposal"],
                        merge_policy="proposal_only",
                    )
                    repair_attempt = self.repair_agent.propose_repair(
                        failure, attempt_index=attempt_index + 1
                    )
                    repair_anchor = ir_anchor(
                        f"repair:{repair_attempt.candidate_id}:{repair_attempt.attempt_id}",
                        repair_attempt,
                        producer="repair_agent",
                        stage="repair",
                        semantic_anchor=(
                            f"repair:{repair_attempt.candidate_id}:{failure.recurrence_signature}"
                        ),
                    )
                    _commit_with_write_gate(
                        tx,
                        dispatch_gate,
                        telemetry,
                        ProposalEnvelopeIR(
                            proposal_id=uuid.uuid4().hex,
                            run_id=workspace.run_id,
                            candidate_id=plan.candidate_id,
                            agent_role="repair_agent",
                            base_state_hash=run_state.state.state_hash,
                            read_set=[failure_anchor],
                            write_set=[repair_anchor],
                            intent=ProposalIntentIR(
                                stage="repair",
                                summary="Accept bounded repair attempt proposal.",
                            ),
                            patch_bundle=PatchBundleIR(
                                generated_artifacts=[repair_attempt.model_dump(mode="json")]
                            ),
                            repair_attempts=[repair_attempt],
                        ),
                    )
                    repair_attempts.append(repair_attempt)
                    repair_read_anchors.append(repair_anchor)
                    telemetry.record(
                        "repair_attempt_committed",
                        repair_attempt.model_dump(mode="json"),
                    )
                    complete_team_leader_work_order(
                        run_state=run_state,
                        telemetry=telemetry,
                        work_order=repair_work_order,
                        completion_event="repair_attempt_committed",
                        output_refs=[repair_attempt.attempt_id],
                    )
                    dispatch_gate.complete(repair_key)

            dispatch_gate.complete(key)

            verdict = _candidate_verdict(latest_evidence)
            confidence = evidence_confidence_from_statuses(item.status for item in evidence)
            review_verdict = cast(Literal["pass", "fail", "skip"], verdict)
            episode = CandidateEpisodeIR(
                run_id=workspace.run_id,
                candidate_id=plan.candidate_id,
                analysis=analysis,
                plan=plan,
                rtl=rtl,
                verification_plan=verification,
                evidence=evidence,
                failures=failures,
                repair_attempts=repair_attempts,
                review=CandidateReviewIR(
                    candidate_id=plan.candidate_id,
                    verdict=review_verdict,
                    evidence_confidence=confidence,
                    notes=_review_notes(confidence, latest_evidence),
                ),
            )
            episodes.append(episode)
            workspace.write_json(f"candidates/{plan.candidate_id}/episode.json", episode)
            telemetry.record(
                "candidate_completed", {"candidate_id": plan.candidate_id, "verdict": verdict}
            )

        package_work_order = issue_team_leader_work_order(
            run_state=run_state,
            telemetry=telemetry,
            role="package_reviewer",
            intent=f"{task.task_id}:runpackage_finalize",
            expected_output_schema="RunPackageManifestIR",
            inputs={
                "stage": "runpackage_finalized",
                "candidate_count": len(episodes),
                "tool_flow": self.config.tool_flow,
            },
            allowed_tools=["read_file", "list_dir", "rg_search", "artifact_register"],
            expected_artifacts=[
                "episode.json",
                "artifacts.json",
                "state.json",
                "usage_summary.json",
                "run_package_manifest.json",
            ],
            merge_policy="readonly",
        )
        workspace.write_json(
            "episode.json",
            {"run_id": workspace.run_id, "candidates": [e.stable_dict() for e in episodes]},
        )
        if self.config.mode == "train":
            memory_promotions_path = _write_memory_promotions(
                workspace=workspace,
                store=memory_store,
                run_id=workspace.run_id,
                episodes=episodes,
                curator=self.memory_curator,
                gate=self.memory_gate,
                configured_parent_version=self.config.memory_version,
            )
            telemetry.record(
                "memory_promotions_evaluated",
                {"path": memory_promotions_path.as_posix()},
            )
        workspace.write_json(
            "artifacts.json", {"run_id": workspace.run_id, "artifacts": run_state.state.artifacts}
        )
        complete_team_leader_work_order(
            run_state=run_state,
            telemetry=telemetry,
            work_order=package_work_order,
            completion_event="runpackage_inputs_prepared",
            output_refs=["episode.json", "artifacts.json", "state.json"],
        )
        tool_specs = build_default_registry().specs()
        final_work_order_context_manifests = [
            work_order_context_manifests.get(work_order.work_order_id)
            or build_work_order_agent_context(
                work_order=work_order,
                run_state=run_state,
                config=self.config,
                tool_specs=tool_specs,
            )[1]
            for work_order in run_state.state.work_orders
        ]
        workspace.write_json(
            "work_order_agent_contexts.json",
            {
                "run_id": workspace.run_id,
                "contexts": [
                    manifest.model_dump(mode="json")
                    for manifest in final_work_order_context_manifests
                ],
            },
        )
        telemetry.record(
            "work_order_agent_contexts",
            {
                "contexts": len(final_work_order_context_manifests),
                "ready": sum(
                    1
                    for manifest in final_work_order_context_manifests
                    if manifest.layout_audit.readiness == "ready"
                ),
                "warning": sum(
                    1
                    for manifest in final_work_order_context_manifests
                    if manifest.layout_audit.readiness == "warning"
                ),
                "blocked": sum(
                    1
                    for manifest in final_work_order_context_manifests
                    if manifest.layout_audit.readiness == "blocked"
                ),
            },
        )
        workspace.write_json(
            "work_orders.json",
            {
                "run_id": workspace.run_id,
                "work_orders": [
                    work_order.model_dump(mode="json") for work_order in run_state.state.work_orders
                ],
                "active_work_orders": run_state.state.active_work_orders,
                "completed_work_orders": run_state.state.completed_work_orders,
            },
        )
        workspace.write_json("state.json", run_state.state)
        report = render_run_report(task, run_state.state, episodes)
        report_path = workspace.write_text("report.md", report)
        report_html_path = workspace.write_text(
            "report.html",
            render_html(report, title=f"PRISM-RTL Run Report: {task.task_id}"),
        )
        final_verdict = (
            "pass"
            if episodes and any(ep.review and ep.review.verdict == "pass" for ep in episodes)
            else "fail"
        )
        usage_summary = summarize_run_usage(
            run_id=workspace.run_id,
            runtime_seconds=time.perf_counter() - run_started,
            telemetry_events=telemetry.events,
            price_table=load_price_table(self.config.price_table_path),
        )
        usage_summary_path = workspace.write_json("usage_summary.json", usage_summary)
        telemetry.record(
            "usage_summary",
            {
                "runtime_seconds": usage_summary.runtime_seconds,
                "runtime_display": usage_summary.runtime_display,
                "model_call_count": usage_summary.model_call_count,
                "estimated_api_cost_usd": usage_summary.estimated_api_cost_usd,
                "cost_source": usage_summary.cost_source,
            },
        )
        run_package_manifest_path = workspace.path / "run_package_manifest.json"
        telemetry.record(
            "run_package_manifest",
            {
                "path": run_package_manifest_path.as_posix(),
            },
        )
        telemetry.record(
            "run_completed",
            {
                "state_hash": run_state.state.state_hash,
                "report": report_path.as_posix(),
                "report_html": report_html_path.as_posix(),
                "usage_summary": usage_summary_path.as_posix(),
                "run_package_manifest": run_package_manifest_path.as_posix(),
                "runtime_display": usage_summary.runtime_display,
                "estimated_api_cost_usd": usage_summary.estimated_api_cost_usd,
            },
        )
        run_package_manifest = build_run_package_manifest(
            run_id=workspace.run_id,
            run_root=workspace.path,
            runboard_hash=run_state.state.state_hash,
            episodes=episodes,
        )
        workspace.write_json("run_package_manifest.json", run_package_manifest)
        return RunResult(
            run_id=workspace.run_id,
            run_dir=workspace.path.as_posix(),
            report_path=report_path.as_posix(),
            report_html_path=report_html_path.as_posix(),
            state_hash=run_state.state.state_hash,
            verdict=final_verdict,
            memory_db_path=self.config.memory_db_path.as_posix(),
            memory_version=self.config.memory_version,
            memory_snapshot_path=memory_snapshot_path.as_posix()
            if memory_snapshot_path is not None
            else None,
            memory_promotions_path=memory_promotions_path.as_posix()
            if memory_promotions_path is not None
            else None,
            usage_summary_path=usage_summary_path.as_posix(),
            run_package_manifest_path=run_package_manifest_path.as_posix(),
            runtime_seconds=usage_summary.runtime_seconds,
            runtime_display=usage_summary.runtime_display,
            model_call_count=usage_summary.model_call_count,
            estimated_api_cost_usd=usage_summary.estimated_api_cost_usd,
        )


def _write_memory_promotions(
    *,
    workspace: RunWorkspace,
    store: MemoryStore,
    run_id: str,
    episodes: list[CandidateEpisodeIR],
    curator: MemoryCurator,
    gate: MemoryWriteGate,
    configured_parent_version: int | None,
) -> Path:
    base_version = store.ensure_base_version()
    parent_version_id = configured_parent_version or store.latest_version().id
    if configured_parent_version is not None:
        store.load_version(configured_parent_version)

    proposals = curator.propose(episodes)
    decisions = [gate.decide(proposal, episodes) for proposal in proposals]
    store.record_decisions(run_id, decisions)
    promoted = store.promote(
        run_id=run_id,
        parent_version_id=parent_version_id,
        proposals=proposals,
        decisions=decisions,
        label=f"train:{run_id}",
    )
    notes: list[str] = []
    if not proposals:
        notes.append("No clean candidate episodes produced memory proposals.")
    elif promoted is None:
        notes.append("MemoryWriteGate rejected all proposals; no new frozen version was created.")
    return workspace.write_json(
        "memory_promotions.json",
        MemoryPromotionRunIR(
            run_id=run_id,
            mode="train",
            memory_db_path=store.path.as_posix(),
            parent_version_id=parent_version_id or base_version.id,
            promoted_version_id=promoted.id if promoted is not None else None,
            proposals=proposals,
            decisions=decisions,
            notes=notes,
        ),
    )


def _call_structured_with_gate(
    provider_router: ProviderRouter,
    routing_policy: TeamLeaderRoutingPolicy,
    run_state: RunState,
    dispatch_gate: DispatchGate,
    telemetry: TelemetrySink,
    work_order_context_manifests: dict[str, WorkOrderAgentContextManifestIR],
    *,
    role: str,
    intent: str,
    user_payload: dict[str, object],
    schema: type[T],
    fake_value: T | None = None,
) -> ModelCallResultIR[T]:
    decision = routing_policy.decide(run_state, role=role, intent=intent)
    run_state.state.routing_decisions.append(decision)
    run_state.touch()
    telemetry.record("role_routing_decision", decision.model_dump(mode="json"))
    selection = provider_router.selection_for_role(role, decision)
    profile = profile_for(selection.provider, role)
    input_hash = stable_json_hash(user_payload)
    key = dispatch_gate.model_call_key(
        role=role,
        intent=intent,
        provider=selection.provider,
        model=selection.model,
        prompt_profile_version=profile.version,
        schema_name=schema.__name__,
        input_hashes={"payload": input_hash},
    )
    if not dispatch_gate.reserve(key):
        telemetry.record(
            "dispatch_duplicate_skipped",
            {
                "kind": "model_call",
                "role": role,
                "intent": intent,
                "schema_name": schema.__name__,
                "prompt_profile_version": profile.version,
                "provider": selection.provider,
                "model": selection.model,
                "routing_decision_id": decision.decision_id,
            },
        )
        raise RuntimeError(f"Duplicate model call dispatch for {role}:{intent}")
    telemetry.record(
        "dispatch_reserved",
        {
            "kind": "model_call",
            "role": role,
            "intent": intent,
            "schema_name": schema.__name__,
            "prompt_profile_version": profile.version,
            "provider": selection.provider,
            "model": selection.model,
            "routing_decision_id": decision.decision_id,
            "input_hash": input_hash,
        },
    )
    work_order = issue_team_leader_work_order(
        run_state=run_state,
        telemetry=telemetry,
        role=role,
        intent=intent,
        expected_output_schema=schema.__name__,
        inputs={
            "dispatch_kind": "model_call",
            "schema_name": schema.__name__,
            "provider": selection.provider,
            "model": selection.model,
            "routing_decision_id": decision.decision_id,
            "prompt_profile_version": profile.version,
            "input_hash": input_hash,
        },
        expected_artifacts=[schema.__name__],
        merge_policy="proposal_only",
    )
    agent_call, context_manifest = build_work_order_agent_context(
        work_order=work_order,
        run_state=run_state,
        config=run_state.config,
        tool_specs=build_default_registry().specs(),
    )
    work_order_context_manifests[work_order.work_order_id] = context_manifest
    telemetry.record(
        "model_call_agent_context",
        {
            "work_order_id": context_manifest.work_order_id,
            "call_id": context_manifest.call_id,
            "provider": context_manifest.provider,
            "model": context_manifest.model,
            "agent_role": context_manifest.agent_role,
            "mode": context_manifest.mode,
            "visible_tools": context_manifest.visible_tools,
            "context_slice_ids": context_manifest.context_slice_ids,
            "prompt_cache_key": context_manifest.prompt_cache_key,
            "layout_readiness": context_manifest.layout_audit.readiness,
            "stable_prefix_hash": context_manifest.stable_prefix_hash,
            "dynamic_suffix_hash": context_manifest.dynamic_suffix_hash,
        },
    )
    try:
        result = provider_router.call_structured(
            role=role,
            user_payload=user_payload,
            schema=schema,
            fake_value=fake_value,
            routing_decision=decision,
            agent_call=agent_call,
        )
    except Exception:
        dispatch_gate.release(key)
        raise
    dispatch_gate.complete(key)
    telemetry.record(
        "dispatch_completed",
        {
            "kind": "model_call",
            "role": role,
            "intent": intent,
            "schema_name": schema.__name__,
            "routing_decision_id": decision.decision_id,
        },
    )
    complete_team_leader_work_order(
        run_state=run_state,
        telemetry=telemetry,
        work_order=work_order,
        completion_event="model_call_completed",
        output_refs=[schema.__name__],
    )
    return result


def _commit_with_write_gate(
    tx: TransactionManager,
    dispatch_gate: DispatchGate,
    telemetry: TelemetrySink,
    proposal: ProposalEnvelopeIR,
) -> str:
    reserved: list[str] = []
    reserved_set: set[str] = set()
    for anchor in proposal.write_set:
        key = dispatch_gate.write_proposal_key(
            candidate_id=proposal.candidate_id,
            semantic_anchor=anchor.semantic_anchor or anchor.anchor,
        )
        if key in reserved_set:
            continue
        if not dispatch_gate.reserve_active(key):
            for reserved_key in reserved:
                dispatch_gate.release(reserved_key)
            conflict = tx.record_conflict(
                proposal,
                "duplicate_dispatch",
                (
                    "Duplicate active write proposal for semantic anchor "
                    f"{anchor.semantic_anchor or anchor.anchor}."
                ),
                anchors=[anchor.anchor],
            )
            telemetry.record(
                "dispatch_duplicate_skipped",
                {
                    "kind": "write_proposal",
                    "candidate_id": proposal.candidate_id,
                    "semantic_anchor": anchor.semantic_anchor or anchor.anchor,
                    "proposal_id": proposal.proposal_id,
                    "conflict_id": conflict.conflict_id,
                },
            )
            raise TransactionRejected(conflict)
        reserved.append(key)
        reserved_set.add(key)
    try:
        state_hash = tx.commit(proposal)
    except Exception:
        for key in reserved:
            dispatch_gate.release(key)
        raise
    for key in reserved:
        dispatch_gate.complete(key)
    return state_hash


def _tool_input_hash(rtl: RTLArtifactIR, verification: VerificationPlanIR) -> str:
    artifacts = [
        artifact.model_dump(mode="json")
        for artifact in [*rtl.files, *verification.testbenches, *verification.assertions]
    ]
    return stable_json_hash(
        {
            "candidate_id": rtl.candidate_id,
            "artifacts": sorted(artifacts, key=lambda item: str(item["path"])),
            "golden_vectors": [
                vector.model_dump(mode="json") for vector in verification.golden_vectors
            ],
            "contract_hash": verification.contract_hash,
            "scoreboard_mode": verification.scoreboard_mode,
            "gate_order": verification.gate_order,
        }
    )


def _ensure_replayable_tool_evidence(
    evidence: Sequence[ToolRunEvidenceIR],
    *,
    expected_contract_hash: str,
) -> None:
    blockers = evidence_replay_metadata_blockers(
        evidence,
        expected_contract_hash=expected_contract_hash,
    )
    if blockers:
        preview = "; ".join(blockers[:3])
        suffix = f" (+{len(blockers) - 3} more)" if len(blockers) > 3 else ""
        raise RuntimeError(f"Tool adapter returned non-replayable evidence: {preview}{suffix}")


def _candidate_verdict(evidence: Sequence[ToolRunEvidenceIR]) -> str:
    if not evidence:
        return "fail"
    if any(item.verdict == "fail" for item in evidence):
        return "fail"
    if any(item.verdict == "pass" and item.status not in {"skipped", "stale"} for item in evidence):
        return "pass"
    return "fail"


def _review_notes(confidence: str, evidence: Sequence[ToolRunEvidenceIR]) -> list[str]:
    notes: list[str] = []
    if confidence == "fake-only":
        notes.append("Evidence is fake-only; use commercial/open adapters for hardware claims.")
    if evidence and not any(
        item.verdict == "pass" and item.status not in {"skipped", "stale"} for item in evidence
    ):
        notes.append("No passing tool evidence was recorded.")
    return notes


def _primary_blamed_anchor(failure: FailureCardIR) -> str:
    if failure.blamed_anchors:
        return failure.blamed_anchors[0]
    return failure.blamed_stage


def _task_payload(task: ProgramTaskIR, payload: dict[str, object]) -> dict[str, object]:
    return {
        "task": task.model_dump(mode="json"),
        "sources": _source_snippets(task),
        **payload,
    }


def _source_snippets(task: ProgramTaskIR) -> dict[str, str]:
    snippets: dict[str, str] = {}
    for source in task.sources:
        path = Path(task.root) / source
        if path.exists():
            snippets[source] = path.read_text(encoding="utf-8")[:8000]
    return snippets


def _run_reasoning_checks(
    artifacts: Sequence[ReasoningArtifactIR], telemetry: TelemetrySink
) -> None:
    for artifact in artifacts:
        if not artifact.executable_command:
            continue
        completed = subprocess.run(
            artifact.executable_command,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        parsed_stdout = _parse_reasoning_stdout(completed.stdout)
        record_payload: dict[str, object] = {
            "artifact_id": artifact.artifact_id,
            "path": artifact.path,
            "return_code": completed.returncode,
            "stdout": completed.stdout.strip()[:1000],
            "stderr": completed.stderr.strip()[:1000],
        }
        if isinstance(parsed_stdout, dict) and "ok" in parsed_stdout:
            record_payload["ok"] = parsed_stdout["ok"]
        telemetry.record(
            "reasoning_artifact_check",
            record_payload,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"Reasoning artifact {artifact.artifact_id} failed with "
                f"return code {completed.returncode}"
            )
        if _expects_json(artifact) and not isinstance(parsed_stdout, dict):
            raise RuntimeError(
                f"Reasoning artifact {artifact.artifact_id} did not emit a JSON object"
            )
        if isinstance(parsed_stdout, dict) and parsed_stdout.get("ok") is False:
            raise RuntimeError(f"Reasoning artifact {artifact.artifact_id} reported ok=false")


def _parse_reasoning_stdout(stdout: str) -> object | None:
    stripped = stdout.strip()
    if not stripped:
        return None
    try:
        parsed: object = json.loads(stripped.splitlines()[-1])
        return parsed
    except json.JSONDecodeError:
        return None


def _expects_json(artifact: ReasoningArtifactIR) -> bool:
    return any(output.lower() == "json" for output in artifact.expected_outputs)
