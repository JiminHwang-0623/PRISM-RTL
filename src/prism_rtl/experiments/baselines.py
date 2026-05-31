from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, TypedDict

from pydantic import Field

from prism_rtl.agents.rtl_generator import render_contract_stub_rtl
from prism_rtl.agents.verification_planner import DeterministicVerificationPlanner
from prism_rtl.config import RunConfig
from prism_rtl.eda.tool_runner import adapter_for
from prism_rtl.experiments.metrics import evidence_confidence_from_statuses
from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.artifacts import ArtifactReferenceIR, RTLArtifactIR
from prism_rtl.ir.base import PrismBaseModel, sha256_file
from prism_rtl.ir.evidence import ToolRunEvidenceIR
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanIR, PipelineStageIR
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.llm.model_outputs import (
    DirectRTLFileIR,
    DirectRTLModelOutputIR,
)
from prism_rtl.llm.router import ProviderRouter
from prism_rtl.llm.types import ModelCallResultIR

GATE_ORDER = [
    "none",
    "parse",
    "compile",
    "elaborate",
    "sim_gold",
    "assert",
    "synth",
    "equiv",
    "timing",
    "ppa_target",
]


class _BaselineTelemetryFields(TypedDict):
    model_call_count: int
    model_providers: list[str]
    models: list[str]
    prompt_profile_versions: list[str]
    schema_names: list[str]
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    cached_tokens: int | None
    cache_creation_input_tokens: int | None
    cache_read_input_tokens: int | None
    reasoning_tokens: int | None
    request_ids_observed: int


class BaselineResultIR(PrismBaseModel):
    case_id: str
    baseline: Literal[
        "direct_prompt",
        "natural_language_spec",
        "program_to_hls",
        "prism_without_plan",
    ]
    status: Literal["success", "failure", "weak_success", "not_attempted"]
    max_gate: str = "none"
    evidence_confidence: Literal["none", "fake-only", "weak", "paper-claimable"] = "none"
    run_id: str | None = None
    report_path: str | None = None
    model_call_count: int = Field(default=0, ge=0)
    model_providers: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    prompt_profile_versions: list[str] = Field(default_factory=list)
    schema_names: list[str] = Field(default_factory=list)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    cached_tokens: int | None = Field(default=None, ge=0)
    cache_creation_input_tokens: int | None = Field(default=None, ge=0)
    cache_read_input_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    request_ids_observed: int = Field(default=0, ge=0)
    notes: str = ""


def run_direct_baseline(
    task: ProgramTaskIR,
    config: RunConfig,
    *,
    baseline: Literal["direct_prompt", "prism_without_plan"] = "direct_prompt",
) -> BaselineResultIR:
    if config.dry_run:
        return BaselineResultIR(
            case_id=task.task_id,
            baseline=baseline,
            status="weak_success",
            max_gate="sim_gold",
            evidence_confidence="fake-only",
            notes=_dry_run_notes(baseline),
        )
    workspace = RunWorkspace.create(config.run_root_path / _baseline_run_subdir(baseline))
    report_path = workspace.path / "report.md"
    provider_router = ProviderRouter(config)
    try:
        model_call = provider_router.call_structured(
            role=_baseline_role(baseline),
            user_payload=_task_payload(task, baseline=baseline),
            schema=DirectRTLModelOutputIR,
            fake_value=_fake_direct_output(task, baseline=baseline),
        )
    except Exception as exc:
        result = BaselineResultIR(
            case_id=task.task_id,
            baseline=baseline,
            status="failure",
            run_id=workspace.run_id,
            report_path=report_path.as_posix(),
            notes=(
                "Direct raw RTL baseline model call failed before tool execution: "
                f"{type(exc).__name__}: {exc}"
            ),
        )
        workspace.write_json("baseline_result.json", result)
        workspace.write_text(
            "report.md",
            _render_baseline_report(task=task, result=result, evidence=[], model_call=None),
        )
        return result

    workspace.append_jsonl(
        "telemetry.jsonl", {"event": "model_call", "payload": model_call.telemetry_payload()}
    )
    model_output = model_call.parsed
    workspace.write_json("model_output.json", model_output)
    plan = _direct_plan(
        task,
        _safe_identifier(model_output.candidate_id, _baseline_candidate_fallback(baseline)),
        baseline=baseline,
    )
    rtl = _write_direct_rtl(workspace, task, plan.candidate_id, model_output)
    verification = DeterministicVerificationPlanner().plan(task, plan, rtl, workspace)
    evidence = adapter_for(config).run(
        run_id=workspace.run_id,
        candidate_id=plan.candidate_id,
        rtl=rtl,
        verification=verification,
        config=config,
    )
    for item in evidence:
        workspace.append_jsonl(
            "telemetry.jsonl",
            {"event": "tool_evidence", "payload": item.model_dump(mode="json")},
        )
    workspace.write_json("verification_plan.json", verification)
    workspace.write_json(
        "tool_evidence.json", {"evidence": [item.model_dump(mode="json") for item in evidence]}
    )
    confidence = _evidence_confidence(evidence)
    result = BaselineResultIR(
        case_id=task.task_id,
        baseline=baseline,
        status=_baseline_status(evidence, confidence),
        max_gate=_max_gate(evidence),
        evidence_confidence=confidence,
        run_id=workspace.run_id,
        report_path=report_path.as_posix(),
        **_model_telemetry_fields(model_call),
        notes=_baseline_notes(task, model_output, evidence, baseline=baseline),
    )
    workspace.write_json("baseline_result.json", result)
    workspace.write_text(
        "report.md",
        _render_baseline_report(
            task=task,
            result=result,
            evidence=evidence,
            model_call=model_call,
        ),
    )
    return result


def _baseline_run_subdir(baseline: Literal["direct_prompt", "prism_without_plan"]) -> str:
    if baseline == "prism_without_plan":
        return "ablations/prism_without_plan"
    return "baselines"


def _baseline_role(baseline: Literal["direct_prompt", "prism_without_plan"]) -> str:
    if baseline == "prism_without_plan":
        return "prism_without_plan_ablation"
    return "direct_rtl_baseline"


def _baseline_instruction(baseline: Literal["direct_prompt", "prism_without_plan"]) -> str:
    shared = (
        "Match the hardware contract exactly: top module name, clock/reset names, "
        "handshake protocol, ports, signedness, latency constraints, and golden-vector "
        "behavior. Return complete RTL files only; no prose outside the structured fields."
    )
    if baseline == "prism_without_plan":
        return (
            "Run the PRISM-without-intermediate-plan ablation. Use the task manifest, "
            "source program, and compact hardware contract, but do not create or consume "
            "a stage-aware MicroarchitecturePlanIR before RTL emission. " + shared
        )
    return (
        "Generate a direct raw SystemVerilog implementation in a single model call. "
        "Do not use PRISM program-analysis output, stage-aware microarchitecture "
        "planning, or repair context. " + shared
    )


def _dry_run_notes(baseline: Literal["direct_prompt", "prism_without_plan"]) -> str:
    if baseline == "prism_without_plan":
        return (
            "Dry-run PRISM-without-plan ablation records benchmark plumbing only; "
            "run with a real provider and verifier before making claims."
        )
    return (
        "Dry-run direct baseline records benchmark plumbing only; run with a real "
        "provider and verifier before making claims."
    )


def _baseline_candidate_suffix(baseline: Literal["direct_prompt", "prism_without_plan"]) -> str:
    return "without_plan" if baseline == "prism_without_plan" else "direct"


def _baseline_candidate_fallback(baseline: Literal["direct_prompt", "prism_without_plan"]) -> str:
    return "prism_without_plan" if baseline == "prism_without_plan" else "direct_baseline"


def _baseline_plan_summary(baseline: Literal["direct_prompt", "prism_without_plan"]) -> str:
    if baseline == "prism_without_plan":
        return (
            "PRISM ablation generated RTL without the intermediate stage-aware "
            "microarchitecture planning artifact."
        )
    return (
        "Direct raw RTL baseline generated in one model call, without PRISM "
        "stage-aware microarchitecture planning."
    )


def _baseline_plan_rationale(baseline: Literal["direct_prompt", "prism_without_plan"]) -> str:
    if baseline == "prism_without_plan":
        return (
            "Placeholder plan exists only to reuse PRISM's verifier/tool boundary while "
            "measuring the missing intermediate-plan ablation."
        )
    return "Baseline plan exists only to reuse the same verifier/tool boundary."


def _baseline_note_prefix(baseline: Literal["direct_prompt", "prism_without_plan"]) -> str:
    if baseline == "prism_without_plan":
        return (
            "PRISM-without-plan ablation used one structured RTL model call without "
            "the StageAwareMicroarchitecturePlanIR step, while preserving PRISM's "
            "verification and tool-evidence boundary."
        )
    return (
        "Direct raw RTL baseline used one structured model call without PRISM "
        "program-analysis, stage-aware microarchitecture planning, or repair context."
    )


def _task_payload(
    task: ProgramTaskIR,
    *,
    baseline: Literal["direct_prompt", "prism_without_plan"],
) -> dict[str, object]:
    return {
        "task": task.model_dump(mode="json"),
        "sources": _source_snippets(task),
        "instruction": _baseline_instruction(baseline),
    }


def _source_snippets(task: ProgramTaskIR) -> dict[str, str]:
    snippets: dict[str, str] = {}
    for source in task.sources:
        path = Path(task.root) / source
        if path.exists():
            snippets[source] = path.read_text(encoding="utf-8")[:8000]
    return snippets


def _fake_direct_output(
    task: ProgramTaskIR,
    *,
    baseline: Literal["direct_prompt", "prism_without_plan"],
) -> DirectRTLModelOutputIR:
    top = task.hardware_contract.top_module
    content = render_contract_stub_rtl(
        task,
        summary="Deterministic fake-provider baseline output for harness testing.",
    )
    candidate_id = (
        f"{_safe_identifier(task.task_id, 'task')}_{_baseline_candidate_suffix(baseline)}"
    )
    return DirectRTLModelOutputIR(
        candidate_id=candidate_id,
        top_module=top,
        files=[
            DirectRTLFileIR(
                path=f"{top}.sv",
                content=content,
            )
        ],
        notes=["Deterministic fake-provider baseline output for harness testing."],
    )


def _direct_plan(
    task: ProgramTaskIR,
    candidate_id: str,
    *,
    baseline: Literal["direct_prompt", "prism_without_plan"],
) -> MicroarchitecturePlanIR:
    latency = (
        task.hardware_contract.latency.cycles or task.hardware_contract.latency.max_cycles or 1
    )
    return MicroarchitecturePlanIR(
        candidate_id=candidate_id,
        task_id=task.task_id,
        summary=_baseline_plan_summary(baseline),
        pipeline_stages=[
            PipelineStageIR(
                stage_id="direct",
                operations=["single-shot model RTL"],
                latency_cycles=latency,
            )
        ],
        interface_adapter=task.hardware_contract.interface_protocol,
        expected_latency_cycles=task.hardware_contract.latency.max_cycles,
        expected_initiation_interval=task.hardware_contract.throughput.initiation_interval,
        rationale=_baseline_plan_rationale(baseline),
    )


def _write_direct_rtl(
    workspace: RunWorkspace,
    task: ProgramTaskIR,
    candidate_id: str,
    model_output: DirectRTLModelOutputIR,
) -> RTLArtifactIR:
    rtl_dir = workspace.candidate_dir(candidate_id) / "rtl"
    rtl_dir.mkdir(parents=True, exist_ok=True)
    used_names: set[str] = set()
    artifacts: list[ArtifactReferenceIR] = []
    for index, file in enumerate(model_output.files):
        file_name = _safe_rtl_file_name(file.path, index, task.hardware_contract.top_module)
        if file_name in used_names:
            file_name = f"{index}_{file_name}"
        used_names.add(file_name)
        path = rtl_dir / file_name
        content = file.content if file.content.endswith("\n") else file.content + "\n"
        path.write_text(content, encoding="utf-8")
        artifacts.append(
            ArtifactReferenceIR(
                kind="rtl",
                path=path.as_posix(),
                sha256=sha256_file(path),
                producer="direct_baseline",
                stage="direct_rtl_baseline",
            )
        )
    return RTLArtifactIR(
        candidate_id=candidate_id,
        top_module=task.hardware_contract.top_module,
        files=artifacts,
        interfaces=[task.hardware_contract.interface_protocol],
        hierarchy=[task.hardware_contract.top_module],
        synthesis_assumptions=[
            "Direct single-shot RTL baseline; no PRISM stage-aware planning was used."
        ],
    )


def _safe_rtl_file_name(raw_path: str, index: int, top_module: str) -> str:
    name = Path(raw_path).name.strip() or f"{top_module}_{index}.sv"
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
    if name in {"", ".", ".."}:
        name = f"{top_module}_{index}.sv"
    if not name.endswith((".sv", ".v", ".svh", ".vh")):
        stem = Path(name).stem or f"{top_module}_{index}"
        name = f"{stem}.sv"
    return name


def _safe_identifier(raw_value: str, fallback: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]", "_", raw_value.strip())
    return value.strip("._-") or fallback


def _evidence_confidence(
    evidence: list[ToolRunEvidenceIR],
) -> Literal["none", "fake-only", "weak", "paper-claimable"]:
    return evidence_confidence_from_statuses(item.status for item in evidence)


def _baseline_status(
    evidence: list[ToolRunEvidenceIR],
    confidence: Literal["none", "fake-only", "weak", "paper-claimable"],
) -> Literal["success", "failure", "weak_success", "not_attempted"]:
    active_evidence = [item for item in evidence if item.status not in {"skipped", "stale"}]
    if not active_evidence:
        return "not_attempted"
    if any(item.verdict == "fail" for item in active_evidence):
        return "failure"
    if any(item.verdict == "pass" for item in active_evidence):
        return "success" if confidence == "paper-claimable" else "weak_success"
    return "not_attempted"


def _max_gate(evidence: list[ToolRunEvidenceIR]) -> str:
    gates: list[str] = [
        item.gate_level for item in evidence if item.status not in {"skipped", "stale"}
    ]
    return max(
        gates or ["none"],
        key=lambda gate: GATE_ORDER.index(gate) if gate in GATE_ORDER else 0,
    )


def _model_telemetry_fields(
    model_call: ModelCallResultIR[DirectRTLModelOutputIR],
) -> _BaselineTelemetryFields:
    return {
        "model_call_count": 1,
        "model_providers": [model_call.provider],
        "models": [model_call.model],
        "prompt_profile_versions": [model_call.prompt_profile_version],
        "schema_names": [model_call.schema_name],
        "input_tokens": model_call.usage.input_tokens,
        "output_tokens": model_call.usage.output_tokens,
        "total_tokens": model_call.usage.total_tokens,
        "cached_tokens": model_call.usage.cached_tokens,
        "cache_creation_input_tokens": model_call.usage.cache_creation_input_tokens,
        "cache_read_input_tokens": model_call.usage.cache_read_input_tokens,
        "reasoning_tokens": model_call.usage.reasoning_tokens,
        "request_ids_observed": 1 if model_call.request_id else 0,
    }


def _baseline_notes(
    task: ProgramTaskIR,
    model_output: DirectRTLModelOutputIR,
    evidence: list[ToolRunEvidenceIR],
    *,
    baseline: Literal["direct_prompt", "prism_without_plan"],
) -> str:
    notes = [_baseline_note_prefix(baseline)]
    if model_output.top_module != task.hardware_contract.top_module:
        notes.append(
            "Model reported top module "
            f"{model_output.top_module!r}, but the contract expects "
            f"{task.hardware_contract.top_module!r}; verifier evidence is the authority."
        )
    failures = [item.failure_summary for item in evidence if item.failure_summary]
    if failures:
        notes.append("Tool evidence failures: " + " | ".join(failures)[:1200])
    if evidence and all(item.status == "skipped" for item in evidence):
        notes.append("All baseline tool checks were skipped in this environment.")
    return " ".join(notes)


def _render_baseline_report(
    *,
    task: ProgramTaskIR,
    result: BaselineResultIR,
    evidence: list[ToolRunEvidenceIR],
    model_call: ModelCallResultIR[DirectRTLModelOutputIR] | None,
) -> str:
    lines = [
        f"# PRISM-RTL Direct Baseline Report: {task.task_id}",
        "",
        f"- Baseline: `{result.baseline}`",
        f"- Run ID: `{result.run_id or 'n/a'}`",
        f"- Status: `{result.status}`",
        f"- Max gate: `{result.max_gate}`",
        f"- Evidence confidence: `{result.evidence_confidence}`",
        f"- Notes: {result.notes}",
        "",
        "## Model Call",
        "",
    ]
    if model_call is None:
        lines.append("No completed model call was recorded.")
    else:
        total_tokens = (
            model_call.usage.total_tokens if model_call.usage.total_tokens is not None else "n/a"
        )
        lines.extend(
            [
                f"- Provider: `{model_call.provider}`",
                f"- Model: `{model_call.model}`",
                f"- Schema: `{model_call.schema_name}`",
                f"- Prompt profile: `{model_call.prompt_profile_version}`",
                f"- Total tokens: `{total_tokens}`",
                f"- Request ID observed: `{'yes' if model_call.request_id else 'no'}`",
            ]
        )
    lines.extend(
        [
            "",
            "## Tool Evidence",
            "",
            "| Tool flow | Tool | Gate | Verdict | Status | Summary |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    if not evidence:
        lines.append("| `n/a` | `n/a` | `none` | `skip` | `none` | No tool evidence recorded. |")
    for item in evidence:
        summary = (item.failure_summary or "").replace("|", "\\|")
        lines.append(
            f"| `{item.tool_flow}` | `{item.tool_name}` | `{item.gate_level}` | "
            f"`{item.verdict}` | `{item.status}` | {summary or ' '} |"
        )
    lines.extend(
        [
            "",
            "This report is a raw/direct baseline artifact. It is intended for comparison "
            "against PRISM's stage-aware flow, not as PRISM evidence.",
            "",
        ]
    )
    return "\n".join(lines)
