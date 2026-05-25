from __future__ import annotations

import json
import subprocess
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from prism_rtl.agents.memory_curator import MemoryCurator
from prism_rtl.agents.microarchitecture_planner import DeterministicMicroarchitecturePlanner
from prism_rtl.agents.program_analyzer import DeterministicProgramAnalyzer
from prism_rtl.agents.repair_agent import DeterministicRepairAgent
from prism_rtl.agents.rtl_generator import DeterministicRTLGenerator
from prism_rtl.agents.verification_planner import DeterministicVerificationPlanner
from prism_rtl.config import RunConfig
from prism_rtl.eda.failure_normalizer import FailureNormalizer
from prism_rtl.eda.tool_runner import adapter_for
from prism_rtl.harness.anchors import file_anchor, ir_anchor
from prism_rtl.harness.dispatch_gate import DispatchGate
from prism_rtl.harness.run_state import RunState
from prism_rtl.harness.telemetry import TelemetrySink
from prism_rtl.harness.transaction import TransactionManager
from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.anchors import ArtifactAnchorIR
from prism_rtl.ir.episode import CandidateEpisodeIR, CandidateReviewIR
from prism_rtl.ir.evidence import FailureCardIR, ToolRunEvidenceIR
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanSetIR
from prism_rtl.ir.reasoning import ReasoningArtifactIR
from prism_rtl.ir.repair import RepairAttemptIR
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.ir.transaction import PatchBundleIR, ProposalEnvelopeIR, ProposalIntentIR
from prism_rtl.llm.router import ProviderRouter
from prism_rtl.memory.models import MemoryPromotionRunIR, MemorySnapshotIR
from prism_rtl.memory.sqlite_store import MemoryStore
from prism_rtl.memory.write_gate import MemoryWriteGate
from prism_rtl.reasoning.templates import write_reasoning_artifacts
from prism_rtl.reports.markdown import render_run_report


@dataclass
class RunResult:
    run_id: str
    run_dir: str
    report_path: str
    state_hash: str
    verdict: str
    memory_db_path: str | None = None
    memory_version: int | None = None
    memory_snapshot_path: str | None = None
    memory_promotions_path: str | None = None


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
        workspace = RunWorkspace.create(self.config.run_root_path)
        run_state = RunState.start(workspace.run_id, task, self.config)
        telemetry = TelemetrySink(workspace)
        tx = TransactionManager(run_state)
        dispatch_gate = DispatchGate(workspace.run_id)
        provider_router = ProviderRouter(self.config)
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
        analysis_call = provider_router.call_structured(
            role="program_analyzer",
            user_payload=_task_payload(
                task,
                {
                    "instruction": (
                        "Produce ProgramAnalysisIR for the reference program and "
                        "hardware contract. Keep assumptions explicit and preserve "
                        "source_hashes exactly."
                    ),
                    "fallback_analysis": deterministic_analysis.model_dump(mode="json"),
                },
            ),
            schema=type(deterministic_analysis),
            fake_value=deterministic_analysis,
        )
        telemetry.record("model_call", analysis_call.telemetry_payload())
        analysis = analysis_call.parsed
        analysis_anchor = ir_anchor(
            "program_analysis",
            analysis,
            producer=f"{analysis_call.provider}:program_analyzer",
            stage="program_analysis",
            semantic_anchor="ProgramAnalysisIR",
        )
        tx.commit(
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
            )
        )
        telemetry.record("program_analysis_committed", {"state_hash": run_state.state.state_hash})

        deterministic_plans = self.planner.plan(task, analysis)
        plan_set = MicroarchitecturePlanSetIR(
            task_id=task.task_id,
            candidates=deterministic_plans,
        )
        plan_call = provider_router.call_structured(
            role="microarchitecture_planner",
            user_payload=_task_payload(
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
            ),
            schema=MicroarchitecturePlanSetIR,
            fake_value=plan_set,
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
        tx.commit(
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
            )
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
            tx.commit(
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
                )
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
            tx.commit(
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
                )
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
            tx.commit(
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
                )
            )

            evidence: list[ToolRunEvidenceIR] = []
            failures: list[FailureCardIR] = []
            repair_attempts: list[RepairAttemptIR] = []
            latest_evidence: list[ToolRunEvidenceIR] = []
            repair_read_anchors: list[ArtifactAnchorIR] = []

            for attempt_index in range(self.config.max_repairs + 1):
                latest_evidence = tool_adapter.run(
                    run_id=workspace.run_id,
                    candidate_id=plan.candidate_id,
                    rtl=rtl,
                    verification=verification,
                    config=self.config,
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
                tx.commit(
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
                    )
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
                tx.commit(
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
                    )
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
                    repair_key = dispatch_gate.key(
                        role="repair_agent",
                        intent=f"{failure.recurrence_signature}:{attempt_index + 1}",
                        input_hashes={
                            "failure": failure.stable_hash(),
                            "attempt": str(attempt_index + 1),
                        },
                    )
                    if not dispatch_gate.reserve(repair_key):
                        telemetry.record(
                            "repair_duplicate_skipped",
                            {
                                "candidate_id": plan.candidate_id,
                                "failure_id": failure.failure_id,
                            },
                        )
                        continue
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
                    tx.commit(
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
                        )
                    )
                    repair_attempts.append(repair_attempt)
                    repair_read_anchors.append(repair_anchor)
                    telemetry.record(
                        "repair_attempt_committed",
                        repair_attempt.model_dump(mode="json"),
                    )
                    dispatch_gate.complete(repair_key)

            dispatch_gate.complete(key)

            verdict = (
                "pass"
                if latest_evidence
                and all(item.verdict in {"pass", "skip"} for item in latest_evidence)
                else "fail"
            )
            confidence = (
                "paper-claimable"
                if evidence and all(item.status == "paper-claimable" for item in evidence)
                else "fake-only"
                if any(item.status == "fake-only" for item in evidence)
                else "weak"
            )
            review_verdict = cast(Literal["pass", "fail", "skip"], verdict)
            evidence_confidence = cast(
                Literal["fake-only", "weak", "paper-claimable"],
                confidence,
            )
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
                    evidence_confidence=evidence_confidence,
                    notes=[
                        "Evidence is fake-only; use commercial/open adapters for hardware claims."
                    ]
                    if confidence == "fake-only"
                    else [],
                ),
            )
            episodes.append(episode)
            workspace.write_json(f"candidates/{plan.candidate_id}/episode.json", episode)
            telemetry.record(
                "candidate_completed", {"candidate_id": plan.candidate_id, "verdict": verdict}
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
        workspace.write_json("state.json", run_state.state)
        report = render_run_report(task, run_state.state, episodes)
        report_path = workspace.write_text("report.md", report)
        telemetry.record(
            "run_completed",
            {"state_hash": run_state.state.state_hash, "report": report_path.as_posix()},
        )
        final_verdict = (
            "pass"
            if episodes and any(ep.review and ep.review.verdict == "pass" for ep in episodes)
            else "fail"
        )
        return RunResult(
            run_id=workspace.run_id,
            run_dir=workspace.path.as_posix(),
            report_path=report_path.as_posix(),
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
