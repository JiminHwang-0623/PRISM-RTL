from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import cast

from prism_rtl import __version__
from prism_rtl.audit import RunAuditIR, audit_run_directory
from prism_rtl.config import (
    GENERIC_AGENT_BASELINE_INPUT_CHOICES,
    PRISM_ABLATION_INPUT_CHOICES,
    PROVIDER_INPUT_CHOICES,
    RunConfig,
    ToolFlowName,
)
from prism_rtl.datasets.fetcher import fetch_benchmark_sources
from prism_rtl.datasets.importer import import_benchmark_manifest
from prism_rtl.datasets.splits import split_benchmark_manifest
from prism_rtl.doctor import repository_doctor_report
from prism_rtl.eda import (
    run_dc_minimal_probe,
    run_formality_minimal_probe,
    run_primetime_minimal_probe,
    run_vcs_minimal_probe,
    tool_specs_for_flow,
)
from prism_rtl.evolution import (
    evaluate_harness_evolution_proposal,
    propose_harness_evolution,
)
from prism_rtl.experiments.comparison import compare_first_experiment_runs
from prism_rtl.experiments.manifest_runner import run_benchmark_manifest
from prism_rtl.experiments.preflight import first_experiment_preflight
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.team_leader import TeamLeader
from prism_rtl.ir.base import PrismBaseModel, sha256_text
from prism_rtl.llm.provider_doctor import provider_doctor_report
from prism_rtl.llm.router import ProviderRouter
from prism_rtl.memory.sqlite_store import MemoryStore


class DryCallResponseIR(PrismBaseModel):
    ok: bool
    message: str


OPEN_TOOL_VERSION_PROBES = {
    "verilator": ["--version"],
    "iverilog": ["-V"],
    "vvp": ["-V"],
    "yosys": ["-V"],
}
TOOL_PROBE_TIMEOUT_SECONDS = 5
TOOL_PROBE_EXCERPT_CHARS = 400


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "handler"):
        parser.print_help()
        return 0
    handler = cast(Callable[[argparse.Namespace], int], args.handler)
    return handler(args)


def _help_handler(parser: argparse.ArgumentParser) -> Callable[[argparse.Namespace], int]:
    def handler(args: argparse.Namespace) -> int:
        _ = args
        parser.print_help()
        return 0

    return handler


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prism", description="PRISM-RTL program-to-RTL harness")
    parser.add_argument("--version", action="version", version=f"prism {__version__}")
    sub = parser.add_subparsers(dest="command")

    inspect_p = sub.add_parser("inspect", help="Load and validate a task manifest")
    inspect_p.add_argument("task")
    inspect_p.set_defaults(handler=_cmd_inspect)

    run_p = sub.add_parser("run", help="Run the PRISM-RTL harness on a task")
    run_p.add_argument("task")
    _add_run_options(run_p)
    run_p.set_defaults(handler=_cmd_run)

    audit_p = sub.add_parser("audit", help="Validate a PRISM run directory and artifact hashes")
    audit_p.add_argument("run_dir")
    audit_p.add_argument(
        "--require-paper-claimable",
        action="store_true",
        help="Return nonzero for benchmark audits whose claim_readiness is not paper-claimable",
    )
    audit_p.set_defaults(handler=_cmd_audit)

    doctor_p = sub.add_parser("doctor", help="Check clone-ready public repository readiness")
    doctor_p.add_argument("--run-smoke", action="store_true")
    doctor_p.add_argument("--run-root", default="runs")
    doctor_p.add_argument("--output", help="Write the JSON doctor report to this file")
    doctor_p.set_defaults(handler=_cmd_doctor)

    models_p = sub.add_parser("models", help="List provider configuration hints")
    models_p.set_defaults(handler=_cmd_models)

    providers_p = sub.add_parser(
        "providers", help="Provider utilities", description="Provider utilities"
    )
    providers_p.set_defaults(handler=_help_handler(providers_p))
    providers_sub = providers_p.add_subparsers(dest="providers_command")
    providers_doctor_p = providers_sub.add_parser(
        "doctor", help="Check provider configuration readiness"
    )
    providers_doctor_p.add_argument("--provider", choices=PROVIDER_INPUT_CHOICES)
    providers_doctor_p.set_defaults(handler=_cmd_providers_doctor)

    dry_p = sub.add_parser("dry-call", help="Exercise the provider contract with a tiny schema")
    dry_p.add_argument("--provider", choices=PROVIDER_INPUT_CHOICES, default="fake")
    dry_p.add_argument("--model")
    dry_p.add_argument("--base-url")
    dry_p.add_argument(
        "--role-provider",
        action="append",
        help="Override a role provider, for example program_analyzer=claude",
    )
    dry_p.add_argument(
        "--role-model",
        action="append",
        help="Override a role model, for example program_analyzer=claude-opus-4-6",
    )
    dry_p.set_defaults(handler=_cmd_dry_call)

    tools_p = sub.add_parser("tools", help="Tool-flow utilities", description="Tool-flow utilities")
    tools_p.set_defaults(handler=_help_handler(tools_p))
    tools_sub = tools_p.add_subparsers(dest="tools_command")
    doctor_p = tools_sub.add_parser("doctor", help="Check EDA tool availability")
    doctor_p.add_argument("--commercial", action="store_true")
    doctor_p.add_argument("--open", action="store_true")
    doctor_p.add_argument("--synthesis-target-library")
    doctor_p.add_argument("--synthesis-link-library")
    doctor_p.add_argument("--synthesis-clock-period-ns", type=float)
    doctor_p.add_argument("--memory-compiler-command")
    doctor_p.set_defaults(handler=_cmd_tools_doctor)

    probe_p = tools_sub.add_parser(
        "probe",
        help="Prepare or run opt-in EDA smoke probes under /tmp",
    )
    probe_p.add_argument(
        "--tool",
        choices=["vcs", "dc_shell", "fm_shell", "pt_shell"],
        default="vcs",
    )
    probe_p.add_argument("--work-root", default="/tmp/prism-rtl-probes")
    probe_p.add_argument("--timeout-seconds", type=int, default=30)
    probe_p.add_argument("--synthesis-target-library")
    probe_p.add_argument("--synthesis-link-library")
    probe_p.add_argument("--synthesis-clock-period-ns", type=float)
    probe_p.add_argument(
        "--execute",
        action="store_true",
        help="Actually invoke the selected EDA executable; default only prepares probe files",
    )
    probe_p.set_defaults(handler=_cmd_tools_probe)

    bench_p = sub.add_parser("bench", help="Benchmark utilities", description="Benchmark utilities")
    bench_p.set_defaults(handler=_help_handler(bench_p))
    bench_sub = bench_p.add_subparsers(dest="bench_command")
    fetch_p = bench_sub.add_parser("fetch", help="Print or fetch external benchmark sources")
    fetch_p.add_argument("sources")
    fetch_p.add_argument("--dest", default="benchmarks/external")
    fetch_p.add_argument("--lock", default="benchmarks/lock.yaml")
    fetch_p.add_argument("--dry-run", action="store_true")
    fetch_p.add_argument("--update", action="store_true")
    fetch_p.add_argument("--write-lock", action="store_true")
    fetch_p.set_defaults(handler=_cmd_bench_fetch)

    import_p = bench_sub.add_parser(
        "import", help="Stage benchmark task/source metadata without vendoring sources"
    )
    import_p.add_argument("manifest")
    import_p.add_argument("--sources", default="benchmarks/sources.yaml")
    import_p.add_argument("--lock", default="benchmarks/lock.yaml")
    import_p.add_argument("--run-root", default="runs")
    import_p.set_defaults(handler=_cmd_bench_import)

    split_p = bench_sub.add_parser(
        "split", help="Write a deterministic train/validation/holdout split manifest"
    )
    split_p.add_argument("manifest")
    split_p.add_argument("--sources", default="benchmarks/sources.yaml")
    split_p.add_argument("--lock", default="benchmarks/lock.yaml")
    split_p.add_argument("--run-root", default="runs")
    split_p.add_argument("--seed", default="prism-rtl-split-v1")
    split_p.add_argument("--train-ratio", type=float, default=0.6)
    split_p.add_argument("--validation-ratio", type=float, default=0.2)
    split_p.add_argument("--holdout-ratio", type=float, default=0.2)
    split_p.set_defaults(handler=_cmd_bench_split)

    bench_run_p = bench_sub.add_parser("run", help="Run a benchmark manifest")
    bench_run_p.add_argument("manifest")
    bench_run_p.add_argument("--limit", type=int)
    bench_run_p.add_argument("--split-manifest")
    bench_run_p.add_argument("--split", choices=["train", "validation", "holdout"])
    _add_run_options(bench_run_p, include_task=False)
    bench_run_p.set_defaults(handler=_cmd_bench_run)

    preflight_p = bench_sub.add_parser(
        "preflight",
        help="Check first-experiment readiness without launching model or EDA runs",
    )
    preflight_p.add_argument("manifest")
    preflight_p.add_argument("--split-manifest")
    preflight_p.add_argument("--split", choices=["train", "validation", "holdout"])
    preflight_p.add_argument(
        "--run-rehearsal",
        action="store_true",
        help=(
            "Run and audit a fake smoke benchmark RunPackage as a no-API, no-EDA harness rehearsal."
        ),
    )
    preflight_p.add_argument(
        "--rehearsal-root",
        default="/tmp/prism-first-experiment-preflight",
        help="Output root for --run-rehearsal artifacts.",
    )
    _add_run_options(preflight_p, include_task=False)
    preflight_p.set_defaults(handler=_cmd_bench_preflight)

    compare_p = bench_sub.add_parser(
        "compare",
        help="Combine benchmark runs into the first-experiment comparison report",
    )
    compare_p.add_argument("run_dirs", nargs="+")
    compare_p.add_argument(
        "--output-dir",
        help="Optional directory for first_experiment_comparison.json, report.md, and report.html",
    )
    compare_p.set_defaults(handler=_cmd_bench_compare)

    report_p = bench_sub.add_parser("report", help="Summarize a benchmark/run directory")
    report_p.add_argument("run_dir")
    report_p.set_defaults(handler=_cmd_bench_report)

    memory_p = sub.add_parser("memory", help="Memory utilities", description="Memory utilities")
    memory_p.set_defaults(handler=_help_handler(memory_p))
    memory_sub = memory_p.add_subparsers(dest="memory_command")
    memory_list_p = memory_sub.add_parser("list", help="List local memory versions")
    memory_list_p.add_argument("--memory-db")
    memory_list_p.set_defaults(handler=_cmd_memory_list)

    evolve_p = sub.add_parser(
        "evolve",
        help="Governed harness-evolution utilities",
        description="Governed harness-evolution utilities",
    )
    evolve_p.set_defaults(handler=_help_handler(evolve_p))
    evolve_sub = evolve_p.add_subparsers(dest="evolve_command")
    evolve_propose_p = evolve_sub.add_parser(
        "propose", help="Cluster run telemetry into harness mutation proposals"
    )
    evolve_propose_p.add_argument("runs_dir")
    evolve_propose_p.add_argument("--output-dir", default="proposals")
    evolve_propose_p.set_defaults(handler=_cmd_evolve_propose)

    evolve_eval_p = evolve_sub.add_parser(
        "eval", help="Validate a harness mutation proposal and run its regressions"
    )
    evolve_eval_p.add_argument("proposal")
    evolve_eval_p.add_argument("--output")
    evolve_eval_p.add_argument("--skip-regression", action="store_true")
    evolve_eval_p.set_defaults(handler=_cmd_evolve_eval)

    return parser


def _add_run_options(parser: argparse.ArgumentParser, *, include_task: bool = True) -> None:
    _ = include_task
    parser.add_argument("--provider", choices=PROVIDER_INPUT_CHOICES, default=None)
    parser.add_argument("--model")
    parser.add_argument("--base-url")
    parser.add_argument(
        "--role-provider",
        action="append",
        help="Override a role provider, for example program_analyzer=claude",
    )
    parser.add_argument(
        "--role-model",
        action="append",
        help="Override a role model, for example program_analyzer=claude-opus-4-6",
    )
    parser.add_argument("--tool-flow", choices=["fake", "commercial", "open"], default="fake")
    parser.add_argument("--run-root")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-candidates", type=int, default=2)
    parser.add_argument("--max-repairs", type=int, default=1)
    parser.add_argument("--mode", choices=["inference", "train"], default="inference")
    parser.add_argument("--memory-db")
    parser.add_argument("--memory-version", type=int)
    parser.add_argument("--timeout-seconds", type=int, default=60)
    parser.add_argument("--synthesis-target-library")
    parser.add_argument("--synthesis-link-library")
    parser.add_argument("--synthesis-clock-period-ns", type=float)
    parser.add_argument("--memory-compiler-command")
    parser.add_argument(
        "--price-table",
        help=(
            "Optional JSON rates per provider/model for estimated API cost. "
            "Use PRISM_PRICE_TABLE to configure this through the environment."
        ),
    )
    parser.add_argument(
        "--agent-baseline",
        action="append",
        choices=(*GENERIC_AGENT_BASELINE_INPUT_CHOICES, "none"),
        help=(
            "Generic coding-agent baseline to include for benchmark runs. "
            "May be repeated; use none to disable configured generic baselines."
        ),
    )
    parser.add_argument(
        "--codex-baseline-command",
        help=(
            "Command template for the Codex generic-agent baseline. Placeholders: "
            "{task_path}, {run_dir}, {prompt_path}, {output_dir}, {top_module}."
        ),
    )
    parser.add_argument(
        "--claude-code-baseline-command",
        help=(
            "Command template for the Claude Code generic-agent baseline. "
            "Placeholders: {task_path}, {run_dir}, {prompt_path}, {output_dir}, {top_module}."
        ),
    )
    parser.add_argument(
        "--ablation",
        action="append",
        choices=(*PRISM_ABLATION_INPUT_CHOICES, "none"),
        help=(
            "PRISM ablation baseline to include for benchmark runs. May be repeated; "
            "use none to disable configured PRISM ablations."
        ),
    )
    parser.add_argument("--allow-skip-missing-tools", action="store_true", default=True)


def _config_from_args(args: argparse.Namespace) -> RunConfig:
    return RunConfig.from_env(
        provider=args.provider,
        model=args.model,
        base_url=args.base_url,
        role_provider_overrides=_parse_key_value_options(args.role_provider, "--role-provider"),
        role_model_overrides=_parse_key_value_options(args.role_model, "--role-model"),
        tool_flow=args.tool_flow,
        run_root=args.run_root,
        dry_run=args.dry_run,
        max_candidates=args.max_candidates,
        max_repairs=args.max_repairs,
        mode=args.mode,
        memory_db=args.memory_db,
        memory_version=args.memory_version,
        timeout_seconds=args.timeout_seconds,
        allow_skip_missing_tools=args.allow_skip_missing_tools,
        synthesis_target_library=args.synthesis_target_library,
        synthesis_link_library=args.synthesis_link_library,
        synthesis_clock_period_ns=args.synthesis_clock_period_ns,
        memory_compiler_command=args.memory_compiler_command,
        price_table_path=args.price_table,
        generic_agent_baselines=args.agent_baseline,
        codex_baseline_command=args.codex_baseline_command,
        claude_code_baseline_command=args.claude_code_baseline_command,
        prism_ablations=args.ablation,
    )


def _cmd_inspect(args: argparse.Namespace) -> int:
    task = load_task(args.task)
    print(json.dumps(task.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    task = load_task(args.task)
    config = _config_from_args(args)
    result = TeamLeader(config).run(task)
    print(json.dumps(result.__dict__, indent=2, sort_keys=True))
    return 0 if result.verdict == "pass" else 1


def _cmd_audit(args: argparse.Namespace) -> int:
    result = audit_run_directory(args.run_dir)
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    if args.require_paper_claimable:
        return 0 if _audit_paper_claimable(result) else 1
    return 0 if result.ok else 1


def _audit_paper_claimable(result: RunAuditIR) -> bool:
    return bool(result.ok and result.claim_readiness and result.claim_readiness.paper_claimable)


def _cmd_doctor(args: argparse.Namespace) -> int:
    result = repository_doctor_report(run_smoke=args.run_smoke, run_root=args.run_root)
    payload = json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(f"{payload}\n", encoding="utf-8")
    print(payload)
    smoke_passed = all(check.status == "pass" for check in result.smoke_checks)
    return 0 if result.clone_smoke_ready and smoke_passed else 1


def _cmd_models(args: argparse.Namespace) -> int:
    _ = args
    print(
        json.dumps(
            {
                "providers": {
                    "openai": {
                        "aliases": ["chatgpt"],
                        "env_key": "OPENAI_API_KEY",
                        "model_env": "PRISM_OPENAI_MODEL",
                    },
                    "anthropic": {
                        "aliases": ["claude"],
                        "env_key": "ANTHROPIC_API_KEY",
                        "model_env": "PRISM_ANTHROPIC_MODEL",
                    },
                    "local": {
                        "aliases": ["local-llm", "local_llm", "openai-compatible"],
                        "base_url_env": "PRISM_LOCAL_BASE_URL",
                        "api_key_env": "PRISM_LOCAL_API_KEY",
                        "model_env": "PRISM_LOCAL_MODEL",
                        "first_experiment_track": False,
                    },
                    "fake": {"model": "deterministic"},
                },
                "first_experiment_tracks": [
                    "codex",
                    "claude-code",
                    "prism-openai",
                    "prism-anthropic",
                ],
                "generic_agent_baselines": {
                    "default": ["codex", "claude-code"],
                    "selection_env": "PRISM_GENERIC_AGENT_BASELINES",
                    "codex_command_env": "PRISM_CODEX_BASELINE_COMMAND",
                    "claude_code_command_env": "PRISM_CLAUDE_CODE_BASELINE_COMMAND",
                    "cli_selection": "--agent-baseline",
                    "codex_cli": "--codex-baseline-command",
                    "claude_code_cli": "--claude-code-baseline-command",
                },
                "usage_tracking": {
                    "price_table_env": "PRISM_PRICE_TABLE",
                    "price_table_cli": "--price-table",
                    "run_artifact": "usage_summary.json",
                },
                "prism_ablations": {
                    "default": ["prism-without-plan", "prism-without-repair"],
                    "selection_env": "PRISM_ABLATIONS",
                    "cli_selection": "--ablation",
                    "disable": "--ablation none",
                },
                "role_overrides": {
                    "provider_env": "PRISM_ROLE_PROVIDERS",
                    "model_env": "PRISM_ROLE_MODELS",
                    "cli_provider": "--role-provider role=provider",
                    "cli_model": "--role-model role=model",
                },
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _cmd_providers_doctor(args: argparse.Namespace) -> int:
    provider = cast(str | None, args.provider)
    result = provider_doctor_report(provider=provider)
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def _cmd_dry_call(args: argparse.Namespace) -> int:
    config = RunConfig.from_env(
        provider=args.provider,
        model=args.model,
        base_url=args.base_url,
        role_provider_overrides=_parse_key_value_options(args.role_provider, "--role-provider"),
        role_model_overrides=_parse_key_value_options(args.role_model, "--role-model"),
        dry_run=args.provider == "fake",
    )
    fake = DryCallResponseIR(ok=True, message="provider contract is wired")
    result = ProviderRouter(config).call_structured(
        role="dry_call",
        user_payload={"task": "Return a tiny health check JSON object."},
        schema=DryCallResponseIR,
        fake_value=fake,
    )
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def _parse_key_value_options(values: list[str] | None, option_name: str) -> dict[str, str] | None:
    if not values:
        return None
    parsed: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise ValueError(f"{option_name} expects role=value, got {value!r}")
        key, raw = value.split("=", 1)
        key = key.strip()
        raw = raw.strip()
        if not key or not raw:
            raise ValueError(f"{option_name} expects non-empty role and value")
        parsed[key] = raw
    return parsed


def _cmd_tools_doctor(args: argparse.Namespace) -> int:
    if args.commercial:
        tool_flow: ToolFlowName = "commercial"
    elif args.open:
        tool_flow = "open"
    else:
        tool_flow = "fake"
    config = RunConfig.from_env(
        tool_flow=tool_flow,
        synthesis_target_library=args.synthesis_target_library,
        synthesis_link_library=args.synthesis_link_library,
        synthesis_clock_period_ns=args.synthesis_clock_period_ns,
        memory_compiler_command=args.memory_compiler_command,
    )
    rows = []
    for spec in tool_specs_for_flow(tool_flow):
        path = "built-in" if spec.tool_name == "prism-fake-tool" else shutil.which(spec.tool_name)
        probe = _tool_version_probe(spec.tool_name, path) if tool_flow == "open" else None
        row = {
            "tool": spec.tool_name,
            "tool_flow": spec.tool_flow,
            "gate_level": spec.gate_level,
            "available": bool(path),
            "tool_path_kind": _tool_path_kind(path),
            "tool_path_sha256": _tool_path_sha256(path),
            "claim_scope": spec.claim_scope,
        }
        if tool_flow == "commercial":
            row.update(_commercial_doctor_readiness(spec.tool_name, bool(path), config))
        elif probe is not None:
            row["readiness"] = "ready" if probe["ok"] else "unusable_tool"
            row["probe"] = probe
        else:
            row["readiness"] = "ready" if path else "missing_tool"
        rows.append(row)
    payload: dict[str, object] = {"tools": rows}
    if tool_flow == "commercial":
        payload["config"] = _commercial_doctor_config(config)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def _cmd_tools_probe(args: argparse.Namespace) -> int:
    if args.tool == "vcs":
        result = run_vcs_minimal_probe(
            work_root=args.work_root,
            execute=args.execute,
            timeout_seconds=args.timeout_seconds,
        )
    elif args.tool == "dc_shell":
        config = RunConfig.from_env(
            tool_flow="commercial",
            synthesis_target_library=args.synthesis_target_library,
            synthesis_link_library=args.synthesis_link_library,
            synthesis_clock_period_ns=args.synthesis_clock_period_ns,
        )
        result = run_dc_minimal_probe(
            work_root=args.work_root,
            execute=args.execute,
            timeout_seconds=args.timeout_seconds,
            target_library=config.synthesis_target_library,
            link_library=config.synthesis_link_library,
            clock_period_ns=config.synthesis_clock_period_ns,
        )
    elif args.tool == "fm_shell":
        result = run_formality_minimal_probe(
            work_root=args.work_root,
            execute=args.execute,
            timeout_seconds=args.timeout_seconds,
        )
    elif args.tool == "pt_shell":
        config = RunConfig.from_env(
            tool_flow="commercial",
            synthesis_target_library=args.synthesis_target_library,
            synthesis_link_library=args.synthesis_link_library,
            synthesis_clock_period_ns=args.synthesis_clock_period_ns,
        )
        result = run_primetime_minimal_probe(
            work_root=args.work_root,
            execute=args.execute,
            timeout_seconds=args.timeout_seconds,
            target_library=config.synthesis_target_library,
            link_library=config.synthesis_link_library,
            clock_period_ns=config.synthesis_clock_period_ns,
        )
    else:  # pragma: no cover - argparse constrains this today.
        raise ValueError(f"Unsupported EDA probe tool: {args.tool}")
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0 if result.status in {"pass", "planned"} else 1


def _tool_version_probe(tool_name: str, path: str | None) -> dict[str, object] | None:
    if path is None:
        return None
    args = OPEN_TOOL_VERSION_PROBES.get(tool_name)
    if args is None:
        return None
    command = [path, *args]
    redacted_command = [tool_name, *args]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=TOOL_PROBE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "command": redacted_command,
            "tool_path_sha256": _tool_path_sha256(path),
            "ok": False,
            "return_code": None,
            "stdout_excerpt": _probe_excerpt(exc.stdout, tool_path=path),
            "stderr_excerpt": _probe_excerpt(exc.stderr, tool_path=path),
            "error": f"timed out after {TOOL_PROBE_TIMEOUT_SECONDS}s",
        }
    except OSError as exc:
        return {
            "command": redacted_command,
            "tool_path_sha256": _tool_path_sha256(path),
            "ok": False,
            "return_code": None,
            "stdout_excerpt": "",
            "stderr_excerpt": "",
            "error": _redact_tool_path(f"{type(exc).__name__}: {exc}", tool_path=path),
        }
    return {
        "command": redacted_command,
        "tool_path_sha256": _tool_path_sha256(path),
        "ok": completed.returncode == 0,
        "return_code": completed.returncode,
        "stdout_excerpt": _probe_excerpt(completed.stdout, tool_path=path),
        "stderr_excerpt": _probe_excerpt(completed.stderr, tool_path=path),
    }


def _tool_path_kind(path: str | None) -> str:
    if path is None:
        return "missing"
    if path == "built-in":
        return "built-in"
    return "path"


def _tool_path_sha256(path: str | None) -> str:
    if path is None:
        return ""
    if path == "built-in":
        return sha256_text("built-in")
    canonical = Path(path).expanduser().resolve(strict=False).as_posix()
    return sha256_text(canonical)


def _probe_excerpt(value: str | bytes | None, *, tool_path: str | None) -> str:
    return _excerpt(_redact_tool_path(_decode_text(value), tool_path=tool_path))


def _redact_tool_path(text: str, *, tool_path: str | None) -> str:
    if not tool_path or tool_path == "built-in":
        return text
    redacted = text.replace(tool_path, "<tool-path>")
    canonical = Path(tool_path).expanduser().resolve(strict=False).as_posix()
    return redacted.replace(canonical, "<tool-path>")


def _decode_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value


def _excerpt(value: str | bytes | None) -> str:
    text = _decode_text(value)
    return text.strip()[:TOOL_PROBE_EXCERPT_CHARS]


def _commercial_doctor_config(config: RunConfig) -> dict[str, bool]:
    return {
        "synthesis_target_library_configured": bool(config.synthesis_target_library),
        "synthesis_link_library_configured": bool(config.synthesis_link_library),
        "synthesis_clock_period_ns_configured": config.synthesis_clock_period_ns is not None,
        "memory_compiler_command_configured": bool(config.memory_compiler_command),
    }


def _commercial_doctor_readiness(
    tool_name: str, available: bool, config: RunConfig
) -> dict[str, object]:
    missing_config: list[str] = []
    prerequisites: list[str] = []
    if not available:
        readiness = "missing_tool"
    elif tool_name == "dc_shell":
        if not config.synthesis_target_library:
            missing_config.append("PRISM_SYNTH_TARGET_LIBRARY")
        readiness = "missing_config" if missing_config else "ready"
    elif tool_name == "fm_shell":
        prerequisites.append("dc_shell synthesized netlist")
        readiness = "requires_run_artifact"
    elif tool_name == "pt_shell":
        prerequisites.append("dc_shell synthesized netlist")
        if not config.synthesis_target_library:
            missing_config.append("PRISM_SYNTH_TARGET_LIBRARY")
        readiness = "missing_config" if missing_config else "requires_run_artifact"
    else:
        readiness = "ready"
    return {
        "readiness": readiness,
        "missing_config": missing_config,
        "prerequisites": prerequisites,
    }


def _cmd_bench_fetch(args: argparse.Namespace) -> int:
    result = fetch_benchmark_sources(
        args.sources,
        dest=args.dest,
        lock_path=args.lock,
        dry_run=args.dry_run,
        update=args.update,
        write_lock=args.write_lock,
    )
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 1 if result.summary.failed_sources else 0


def _cmd_bench_import(args: argparse.Namespace) -> int:
    result = import_benchmark_manifest(
        args.manifest,
        sources_path=args.sources,
        lock_path=args.lock,
        run_root=args.run_root,
    )
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def _cmd_bench_split(args: argparse.Namespace) -> int:
    result = split_benchmark_manifest(
        args.manifest,
        sources_path=args.sources,
        lock_path=args.lock,
        run_root=args.run_root,
        seed=args.seed,
        train_ratio=args.train_ratio,
        validation_ratio=args.validation_ratio,
        holdout_ratio=args.holdout_ratio,
    )
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def _cmd_bench_run(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = run_benchmark_manifest(
        args.manifest,
        config,
        limit=args.limit,
        split_manifest_path=args.split_manifest,
        split=args.split,
    )
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def _cmd_bench_preflight(args: argparse.Namespace) -> int:
    config = _config_from_args(args)
    result = first_experiment_preflight(
        args.manifest,
        config,
        split_manifest_path=args.split_manifest,
        split=args.split,
        run_rehearsal=args.run_rehearsal,
        rehearsal_root=args.rehearsal_root,
    )
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0 if result.ready else 1


def _cmd_bench_compare(args: argparse.Namespace) -> int:
    result = compare_first_experiment_runs(args.run_dirs, output_dir=args.output_dir)
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0 if result.ready_for_first_experiment_claim else 1


def _cmd_bench_report(args: argparse.Namespace) -> int:
    report = Path(args.run_dir) / "report.md"
    if report.exists():
        print(report.read_text(encoding="utf-8"))
        return 0
    print(json.dumps({"run_dir": args.run_dir, "report": None}, indent=2, sort_keys=True))
    return 1


def _cmd_memory_list(args: argparse.Namespace) -> int:
    config = RunConfig.from_env(memory_db=args.memory_db)
    store = MemoryStore(config.memory_db_path)
    base = store.ensure_base_version()
    versions = store.list_versions()
    print(
        json.dumps(
            {
                "memory_db_path": config.memory_db_path.as_posix(),
                "base_version_id": base.id,
                "versions": [version.model_dump(mode="json") for version in versions],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _cmd_evolve_propose(args: argparse.Namespace) -> int:
    result = propose_harness_evolution(args.runs_dir, output_dir=args.output_dir)
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0


def _cmd_evolve_eval(args: argparse.Namespace) -> int:
    result = evaluate_harness_evolution_proposal(
        args.proposal,
        output_path=args.output,
        run_regression=not args.skip_regression,
    )
    print(json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
