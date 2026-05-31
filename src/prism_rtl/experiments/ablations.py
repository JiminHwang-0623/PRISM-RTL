from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Literal, TypedDict

from pydantic import Field

from prism_rtl.config import PrismAblationName, RunConfig
from prism_rtl.experiments.baselines import BaselineResultIR, run_direct_baseline
from prism_rtl.experiments.metrics import evidence_confidence_from_statuses
from prism_rtl.harness.team_leader import TeamLeader
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.ir.task import ProgramTaskIR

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


class _TelemetryFields(TypedDict):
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


class PrismAblationResultIR(PrismBaseModel):
    case_id: str
    ablation: PrismAblationName
    status: Literal["success", "failure", "weak_success", "not_attempted"]
    max_gate: str = "none"
    evidence_confidence: Literal["none", "fake-only", "weak", "paper-claimable"] = "none"
    run_id: str | None = None
    report_path: str | None = None
    report_html_path: str | None = None
    usage_summary_path: str | None = None
    run_package_manifest_path: str | None = None
    runtime_seconds: float = Field(default=0.0, ge=0)
    runtime_display: str = "0s"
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


def run_prism_ablation_baselines(
    task: ProgramTaskIR,
    config: RunConfig,
) -> list[PrismAblationResultIR]:
    return [
        run_prism_ablation_baseline(task, config, ablation) for ablation in config.prism_ablations
    ]


def run_prism_ablation_baseline(
    task: ProgramTaskIR,
    config: RunConfig,
    ablation: PrismAblationName,
) -> PrismAblationResultIR:
    if config.dry_run:
        return _dry_ablation_result(task, ablation)
    if ablation == "prism-without-plan":
        return _without_plan_result(task, config)
    if ablation == "prism-without-repair":
        return _without_repair_result(task, config)
    raise ValueError(f"unsupported PRISM ablation: {ablation}")


def _without_plan_result(task: ProgramTaskIR, config: RunConfig) -> PrismAblationResultIR:
    result = run_direct_baseline(task, config, baseline="prism_without_plan")
    return _from_baseline_result(result)


def _without_repair_result(task: ProgramTaskIR, config: RunConfig) -> PrismAblationResultIR:
    ablation_config = config.model_copy(
        update={
            "run_root": (config.run_root_path / "ablations" / "prism_without_repair").as_posix(),
            "max_repairs": 0,
        }
    )
    result = TeamLeader(ablation_config).run(task)
    run_dir = Path(result.run_dir)
    episode = _load_json(run_dir / "episode.json")
    telemetry_events = _load_jsonl(run_dir / "telemetry.jsonl")
    evidence_items = _evidence_items(episode)
    confidence = _evidence_confidence(evidence_items)
    return PrismAblationResultIR(
        case_id=task.task_id,
        ablation="prism-without-repair",
        status=_status(result.verdict, confidence, evidence_items),
        max_gate=_max_gate(evidence_items),
        evidence_confidence=confidence,
        run_id=result.run_id,
        report_path=result.report_path,
        report_html_path=result.report_html_path,
        usage_summary_path=result.usage_summary_path,
        run_package_manifest_path=result.run_package_manifest_path,
        runtime_seconds=result.runtime_seconds,
        runtime_display=result.runtime_display,
        **_telemetry_fields(telemetry_events),
        notes=(
            "PRISM-without-repair ablation ran the normal stage-aware flow with "
            "max_repairs forced to 0, so failures are routed but not repaired."
        ),
    )


def _dry_ablation_result(
    task: ProgramTaskIR,
    ablation: PrismAblationName,
) -> PrismAblationResultIR:
    return PrismAblationResultIR(
        case_id=task.task_id,
        ablation=ablation,
        status="not_attempted",
        notes=(
            "Dry-run mode records the PRISM ablation slot but does not launch an "
            "additional ablation run."
        ),
    )


def _from_baseline_result(result: BaselineResultIR) -> PrismAblationResultIR:
    return PrismAblationResultIR(
        case_id=result.case_id,
        ablation="prism-without-plan",
        status=result.status,
        max_gate=result.max_gate,
        evidence_confidence=result.evidence_confidence,
        run_id=result.run_id,
        report_path=result.report_path,
        model_call_count=result.model_call_count,
        model_providers=result.model_providers,
        models=result.models,
        prompt_profile_versions=result.prompt_profile_versions,
        schema_names=result.schema_names,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        total_tokens=result.total_tokens,
        cached_tokens=result.cached_tokens,
        cache_creation_input_tokens=result.cache_creation_input_tokens,
        cache_read_input_tokens=result.cache_read_input_tokens,
        reasoning_tokens=result.reasoning_tokens,
        request_ids_observed=result.request_ids_observed,
        notes=result.notes,
    )


def _status(
    verdict: str,
    confidence: Literal["none", "fake-only", "weak", "paper-claimable"],
    evidence_items: list[Mapping[str, object]],
) -> Literal["success", "failure", "weak_success", "not_attempted"]:
    if not evidence_items:
        return "not_attempted"
    if verdict == "pass":
        return "success" if confidence == "paper-claimable" else "weak_success"
    if verdict == "fail":
        return "failure"
    return "not_attempted"


def _evidence_confidence(
    evidence_items: list[Mapping[str, object]],
) -> Literal["none", "fake-only", "weak", "paper-claimable"]:
    return evidence_confidence_from_statuses(str(item.get("status", "")) for item in evidence_items)


def _max_gate(evidence_items: list[Mapping[str, object]]) -> str:
    gates = [
        str(item.get("gate_level", "none"))
        for item in evidence_items
        if item.get("status") not in {"skipped", "stale"}
    ]
    return max(
        gates or ["none"],
        key=lambda gate: GATE_ORDER.index(gate) if gate in GATE_ORDER else 0,
    )


def _evidence_items(episode: object) -> list[Mapping[str, object]]:
    if not isinstance(episode, Mapping):
        return []
    candidates = episode.get("candidates")
    if not isinstance(candidates, list):
        return []
    items: list[Mapping[str, object]] = []
    for candidate in candidates:
        if not isinstance(candidate, Mapping):
            continue
        evidence = candidate.get("evidence")
        if isinstance(evidence, list):
            items.extend(item for item in evidence if isinstance(item, Mapping))
    return items


def _telemetry_fields(events: list[Mapping[str, object]]) -> _TelemetryFields:
    payloads = [
        payload
        for event in events
        if event.get("event") == "model_call"
        and isinstance((payload := event.get("payload")), Mapping)
    ]
    return {
        "model_call_count": len(payloads),
        "model_providers": _unique_strings(payload.get("provider") for payload in payloads),
        "models": _unique_strings(payload.get("model") for payload in payloads),
        "prompt_profile_versions": _unique_strings(
            payload.get("prompt_profile_version") for payload in payloads
        ),
        "schema_names": _unique_strings(payload.get("schema_name") for payload in payloads),
        "input_tokens": _sum_usage(payloads, "input_tokens"),
        "output_tokens": _sum_usage(payloads, "output_tokens"),
        "total_tokens": _sum_usage(payloads, "total_tokens"),
        "cached_tokens": _sum_usage(payloads, "cached_tokens"),
        "cache_creation_input_tokens": _sum_usage(payloads, "cache_creation_input_tokens"),
        "cache_read_input_tokens": _sum_usage(payloads, "cache_read_input_tokens"),
        "reasoning_tokens": _sum_usage(payloads, "reasoning_tokens"),
        "request_ids_observed": sum(1 for payload in payloads if payload.get("request_id")),
    }


def _sum_usage(payloads: list[Mapping[str, object]], key: str) -> int | None:
    values: list[int] = []
    for payload in payloads:
        usage = payload.get("usage")
        if not isinstance(usage, Mapping):
            continue
        value = usage.get(key)
        if isinstance(value, int):
            values.append(value)
    return sum(values) if values else None


def _unique_strings(values: Iterable[object]) -> list[str]:
    return sorted({str(value) for value in values if isinstance(value, str) and value})


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _load_jsonl(path: Path) -> list[Mapping[str, object]]:
    if not path.exists():
        return []
    rows: list[Mapping[str, object]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, Mapping):
            rows.append(payload)
    return rows
