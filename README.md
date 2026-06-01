# PRISM-RTL

PRISM-RTL is a Python framework for program-to-RTL generation and verification. It turns a reference program plus a compact hardware contract into explicit program analysis, stage-aware microarchitecture candidates, SystemVerilog artifacts, verification plans, EDA evidence, and reproducible run reports.

The core idea is deliberately not `natural-language spec -> Verilog`. PRISM-RTL makes the microarchitecture decision visible and testable before RTL is accepted:

```text
reference program + hardware contract
  -> ProgramAnalysisIR
  -> MicroarchitecturePlanIR candidates
  -> RTL + verification artifacts
  -> tool evidence
  -> bounded repair
  -> report
```

## Install

Install `uv` first if it is not already available. The
[official uv installation guide](https://docs.astral.sh/uv/getting-started/installation/)
lists standalone installers and package-manager options for Linux, macOS, and Windows.

```bash
git clone https://github.com/JiminHwang-0623/PRISM-RTL.git
cd PRISM-RTL
uv sync --locked --dev
uv run prism --help
uv run prism --version
uv run prism doctor
uv run pytest
```

Python 3.11 or newer is required. `uv sync --locked --dev` uses `uv.lock`
so local development, smoke checks, and the public CI recipe resolve the same
dependency set.

## Configuration

`.env.example` documents the runtime environment variables PRISM-RTL understands.
Copy it or source selected lines when you need persistent local defaults. The example
keeps `PRISM_DEFAULT_PROVIDER=fake` so a fresh clone stays no-secret by default, and
blank optional values are treated as unset. Leave `PRISM_LOCAL_BASE_URL` and
`PRISM_LOCAL_MODEL` blank until you actually run a local OpenAI-compatible endpoint.

The main knobs are:

- Provider keys and models: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
  `PRISM_OPENAI_MODEL`, `PRISM_ANTHROPIC_MODEL`, `PRISM_LOCAL_BASE_URL`,
  `PRISM_LOCAL_API_KEY`, and `PRISM_LOCAL_MODEL`.
- Run and memory paths: `PRISM_RUN_ROOT`, `PRISM_MEMORY_DB`, and
  `PRISM_MEMORY_VERSION`. If `PRISM_MEMORY_DB` is unset, memory defaults to
  `runs/prism_memory.sqlite`.
- Commercial backend inputs: `PRISM_SYNTH_TARGET_LIBRARY`,
  `PRISM_SYNTH_LINK_LIBRARY`, `PRISM_SYNTH_CLOCK_PERIOD_NS`, and optional
  `PRISM_MEMORY_COMPILER_COMMAND` for SRAM macro generation flows.

## Quickstart

Run the no-license fake tool flow:

```bash
uv run prism run examples/gcd/task.yaml --dry-run
uv run prism run examples/fir_16tap/task.yaml --tool-flow fake
```

Each run writes an ignored directory under `runs/<run_id>/` with:

- `episode.json`
- `artifacts.json`
- `state.json`
- `telemetry.jsonl`
- `report.md`
- `report.html`
- candidate workspaces with executable reasoning checks, RTL, and testbench artifacts

Audit a run or benchmark directory before sharing or citing it:

```bash
uv run prism audit runs/<run_id>
uv run prism audit runs/<benchmark_run_id>
uv run prism audit runs/<benchmark_run_id> --require-paper-claimable
```

The audit validates required files, persisted schema payloads, artifact hashes, and
tool-evidence input/output hashes. It also parses `telemetry.jsonl` and rejects archived
traces that expose raw prompts, API keys, or likely secret values. For benchmark
directories, it also recomputes claim readiness and checks linked direct-baseline/PRISM
reports, including that each linked report belongs to the `run_id` recorded in the
success-matrix row. Benchmark audit JSON exposes the recomputed claim readiness as
`claim_readiness`, so reviewers can see whether the archived matrix is actually
paper-claimable and which blockers remain. For direct baselines, it also checks that linked
`baseline_result.json` status, gate, notes, and redacted model telemetry match the matrix
row, then validates linked `tool_evidence.json` input/output hashes, telemetry, and
replay metadata before trusting raw-vs-PRISM comparisons.
Use `--require-paper-claimable` when the audit is a paper-artifact release gate:
the command exits nonzero if the benchmark archive is internally valid but the
recomputed `claim_readiness.paper_claimable` value is still `false`.
Archived directories can be moved after
creation; paths recorded under the original `<run_id>/...` are rebased to the audited
directory and validated from the archived copy under review. The audit output includes a
`conflicts` count from
`state.json`; nonzero values point to recorded `ConflictCardIR` entries for rejected
transaction proposals such as stale reads or incompatible writes.

Inspect a task without running the harness:

```bash
uv run prism inspect examples/gcd/task.yaml
```

Check clone-ready public readiness without benchmark checkouts, model calls, or EDA licenses:

```bash
uv run prism doctor
uv run prism doctor --run-smoke --run-root /tmp/prism-doctor-smoke
uv run prism doctor --output /tmp/prism-doctor.json
```

The doctor output is JSON. A no-secret clone is ready when `readiness` is
`ready`, `clone_smoke_ready` is `true`, and `smoke_summary.fail` is `0`.
The `support_context` object is safe to paste into an issue: it records the
installed PRISM-RTL version, Python/platform summary, `uv`/`git` availability,
and current git commit/status without echoing the workspace path, home
directory, API keys, or endpoint URLs. Use `--output` to write the same
shareable JSON to a `doctor.json` file while keeping stdout JSON available for
scripts.
The required-path checks include package metadata, `LICENSE`, examples,
benchmark manifests, and the public CI recipe. `doctor --run-smoke` executes
the shortest fake-provider harness run, audits the generated run, exercises
the quickstart `fir_16tap` fake flow and audits that run, audits a smoke
benchmark run, previews benchmark source checkouts with `bench fetch --dry-run`,
imports `professor_seed`, and imports the CHStone smoke manifest. If any
executed smoke check fails,
`readiness` becomes `smoke_failed` and the command exits nonzero. The
`no_secret_smoke_commands` field lists the commands expected to work in a fresh
clone without API keys, external benchmark checkouts, commercial EDA licenses,
local model endpoints, or vendored external benchmark sources. It includes
model-hint and fake provider dry-call checks, scoped command-group help for
`providers`, `tools`, `bench`, `memory`, and `evolve`, plus task-manifest
inspection and `audit --help`, so provider routing, nested CLI entry points,
example schema loading, and the artifact-audit surface stay discoverable.
Dependency installation may still download Python packages when
the local `uv` cache is empty. These checks use fake evidence only; they prove
clone usability and artifact integrity, not hardware-correctness or paper-claim evidence. The
`research_claim_readiness` object keeps that boundary explicit. It reports
whether a non-fake provider is configured, the `professor_seed` benchmark
manifests are present, `PRISM_SYNTH_TARGET_LIBRARY` is configured for commercial
backend evidence, and a tracked `.github/workflows/ci.yml` exists. It also lists
the remaining paper evidence, including a direct/raw baseline and an audited
generic-agent baseline track, plus an audited benchmark matrix whose
`claim_readiness.paper_claimable` value is `true`,
without echoing secrets, local endpoint URLs, or commercial library paths. The
`no_secret_quality_commands` field lists the full local quality and
package-install gate mirrored by `docs/ci/github-actions.yml`, including the
built-wheel console-script smoke.

## Providers

PRISM-RTL supports OpenAI, Anthropic, and local OpenAI-compatible endpoints behind one provider contract. Model names are runtime configuration, not framework constants.
Canonical provider names are `openai`, `anthropic`, `local`, and `fake`; CLI and
`PRISM_DEFAULT_PROVIDER` also accept user-facing aliases such as `chatgpt`,
`claude`, and `local-llm`.

The first experiment track is scoped to Codex, Claude Code, PRISM with OpenAI
models, and PRISM with Anthropic models. Local OpenAI-compatible endpoints stay
available as an extension point, but they are not required for the first
experiment setup. Benchmark runs now include generic coding-agent baseline
slots for Codex and Claude Code. Configure those external CLIs with
`PRISM_CODEX_BASELINE_COMMAND` and `PRISM_CLAUDE_CODE_BASELINE_COMMAND`, or pass
`--codex-baseline-command` / `--claude-code-baseline-command` to `prism bench run`.
Command templates may use `{task_path}`, `{run_dir}`, `{prompt_path}`,
`{output_dir}`, and `{top_module}` placeholders.

Before launching a real first experiment, run the preflight gate. Add
`--run-rehearsal` when you want PRISM to generate and audit a fake smoke
RunPackage in the same preflight JSON, proving the harness, RunPackage audit,
stage-aware candidate generation, EDA evidence capture, work-order contexts,
prompt-layout checks, usage summary, and benchmark report plumbing without
making API calls or consuming EDA licenses:

```bash
uv run prism bench preflight benchmarks/manifests/professor_seed.yaml \
  --tool-flow commercial \
  --synthesis-target-library "$PRISM_SYNTH_TARGET_LIBRARY" \
  --run-rehearsal \
  --rehearsal-root /tmp/prism-first-experiment-preflight
```

```bash
export OPENAI_API_KEY=...
uv run prism run examples/fir_16tap/task.yaml --provider chatgpt --model "$PRISM_OPENAI_MODEL"

export ANTHROPIC_API_KEY=...
uv run prism run examples/gcd/task.yaml --provider claude --model "$PRISM_ANTHROPIC_MODEL"

uv run prism run examples/gcd/task.yaml \
  --provider local-llm \
  --base-url http://127.0.0.1:8000/v1 \
  --model Qwen/Qwen3-32B
```

TeamLeader records a routing decision before each structured model call. CLI
role overrides are treated as constraints for those decisions, so roles can use
different model routes while the run keeps one canonical trace:

```bash
uv run prism run examples/gcd/task.yaml \
  --provider chatgpt \
  --model "$PRISM_OPENAI_MODEL" \
  --role-provider microarchitecture_planner=claude \
  --role-model microarchitecture_planner="$PRISM_ANTHROPIC_MODEL"
```

The same overrides can be supplied through `PRISM_ROLE_PROVIDERS` and
`PRISM_ROLE_MODELS` as comma-separated `role=value` pairs.

Check provider readiness without making a model call:

```bash
uv run prism providers doctor
uv run prism providers doctor --provider openai
```

The doctor report includes configured/missing environment variable names and booleans only; it does not echo API key values or local endpoint URLs. To exercise the live provider contract after readiness is green, use:

```bash
uv run prism dry-call --provider openai --model gpt-5.5
uv run prism dry-call --provider anthropic
```

Use `--dry-run` when you want deterministic local behavior without model calls. Secrets are never written to telemetry; provider logs keep only provider name, model name, redacted endpoint host, token counts when available, latency, and request identifiers when returned. Each run also writes `usage_summary.json` with elapsed runtime, model-call counts, token totals, cached/cache-write/cache-read tokens when providers expose them, reasoning tokens when exposed, and optional estimated API cost when `--price-table` or `PRISM_PRICE_TABLE` points to a local pricing JSON file. Completed PRISM runs also write `run_package_manifest.json`, which hashes the run IR snapshots, reports, telemetry, usage summary, RTL, testbench, scripts, and evidence-linked artifacts for later replay or audit. The manifest also records microarchitecture candidate IDs, evidence gate/status summaries, tool-flow coverage, and the maximum evidence gate so a benchmark report can inspect traceability without reparsing every episode first.

## Tool Flows

Tool integrations are adapter-based:

- `fake`: always available; validates harness plumbing and records deterministic fake-only evidence.
- `commercial`: serious deployment path; runs Synopsys VCS compile plus the generated simulation binary when `vcs` is available. It also generates Design Compiler, Formality, and PrimeTime scripts. Set `PRISM_SYNTH_TARGET_LIBRARY` or pass `--synthesis-target-library` to execute `dc_shell` synthesis; Formality and PrimeTime execute after a synthesized netlist exists, otherwise their scripts are hashed and recorded as skipped prerequisite evidence. When DC/PT reports are present, PRISM hashes them and records selected metrics such as total cell area, worst slack, and timing pass/fail.
- `open`: optional convenience path; runs Verilator lint, Icarus compile, `vvp` self-checking golden simulation, and Yosys synthesis gates when available, while recording skipped evidence when tools are unavailable.

```bash
uv run prism tools doctor
uv run prism tools doctor --commercial
uv run prism tools doctor --open
```

Use `--timeout-seconds N` on `prism run` or `prism bench run` to bound external tool invocations.
For commercial synthesis, timing, and memory-generation readiness, configure
library inputs through environment variables or CLI flags:

```bash
export PRISM_SYNTH_TARGET_LIBRARY=/path/to/slow.db
export PRISM_SYNTH_LINK_LIBRARY="/path/to/slow.db /path/to/io.db"
export PRISM_SYNTH_CLOCK_PERIOD_NS=2.5
export PRISM_MEMORY_COMPILER_COMMAND="sramgen --config /path/to/sram.yaml"
uv run prism run examples/gcd/task.yaml --tool-flow commercial
uv run prism tools doctor --commercial \
  --synthesis-target-library /path/to/slow.db \
  --memory-compiler-command "sramgen --config /path/to/sram.yaml"
```

`tools doctor --commercial` reports both binary availability and readiness blockers such as
missing `PRISM_SYNTH_TARGET_LIBRARY` or the run-artifact prerequisite that Formality and
PrimeTime need a synthesized netlist from a prior `dc_shell` gate. It reports
whether a memory compiler command is configured without echoing the command
text, since those commands often contain foundry or license-server details.
`tools doctor --open` runs lightweight version probes so a tool found on `PATH`
can still be reported as `unusable_tool` when its runtime environment is broken.
`tools doctor` output is designed to be shareable: it reports availability,
readiness, probe excerpts, and `tool_path_sha256` fingerprints without printing a
raw binary path or synthesis library path.
Passing DC, Formality, and PrimeTime backend reports are marked as paper-claimable
for their gate level. A Formality failed report or PrimeTime negative worst slack
is recorded as failing evidence even when the tool process exits with code 0.

Fake evidence proves the harness is wired correctly. It is not hardware-correctness evidence and should not be used for paper claims.
Skipped evidence is readiness telemetry, not verification success. If every configured
tool gate is skipped because a license, binary, or target library is unavailable, the
candidate/run verdict is `fail` with evidence confidence `none`.

## Evidence-Gated Memory

Memory is stored as frozen SQLite versions under a configurable DB path. Inference
runs may load a specific version, but they never write memory. Train runs write a
`memory_promotions.json` decision artifact and promote a new frozen version only
when `MemoryWriteGate` sees a passing episode with paper-claimable evidence.
Fake-only evidence is recorded as rejected promotion evidence.

```bash
uv run prism memory list
uv run prism run examples/fir_16tap/task.yaml --mode train --dry-run
uv run prism run examples/fir_16tap/task.yaml \
  --mode inference --memory-version 1 --dry-run
```

## Benchmark Skeleton

PRISM-RTL commits only benchmark metadata and tiny hand-written examples. External benchmark checkouts belong under ignored local directories.

```bash
uv run prism bench fetch benchmarks/sources.yaml --dest benchmarks/external --dry-run
uv run prism bench fetch benchmarks/sources.yaml --dest benchmarks/external
uv run prism bench import benchmarks/manifests/professor_seed.yaml
uv run prism bench import benchmarks/manifests/chstone_smoke.yaml
uv run prism bench split benchmarks/manifests/professor_seed.yaml
uv run prism bench run benchmarks/manifests/professor_seed.yaml --limit 3 --dry-run
uv run prism bench run benchmarks/manifests/professor_seed.yaml \
  --split-manifest runs/<split_id>/split_manifest.json --split holdout --dry-run
uv run prism bench report runs/<bench_run_id>
```

`bench fetch` previews clone commands with `--dry-run`; without `--dry-run`, it
clones the configured upstream repositories into the ignored checkout root and
checks out the revisions pinned in `benchmarks/lock.yaml` when present. Add
`--write-lock` when you intentionally want to update the configured benchmark
lockfile with newly resolved commits.
The dry-run fetch path is part of `prism doctor --run-smoke` and the no-secret
CI recipe, so a fresh clone validates source URLs, locked revisions, selected
paths, and ignored checkout destinations before any network checkout happens.

Benchmark imports write `import_manifest.json`, `report.md`, and `report.html` under
`runs/<import_id>/`.
The import step records local task hashes, hardware contracts, source license/citation
metadata, leakage labels, pending external checkout status, and selected external
source hashes/revisions under case-relative keys when checkouts are present, without
copying upstream repositories into Git. Benchmark manifests may map external cases
to public PRISM task manifests with `external_tasks`; those cases become runnable
only after the ignored upstream checkout is present.
`benchmarks/manifests/chstone_smoke.yaml` provides a small CHStone SHA external
smoke case: it is safe to import from a fresh clone as pending checkout metadata,
and becomes a ready external case after `bench fetch` populates
`benchmarks/external/chstone`.

Benchmark splits write `split_manifest.json`, `report.md`, and `report.html` under
`runs/<split_id>/`.
The default policy is deterministic for the manifest and seed: train cases may feed
future memory or prompt-evolution proposals, while validation and holdout cases are
reserved for frozen inference-mode evaluation.

Benchmark runs write `success_matrix.json`, `report.md`, and `report.html`. Reports
separate prior claims, prior reproduction, direct baseline results, generic coding-agent
baseline results, and PRISM results
so that each case has an evidence gate such as `parse`, `compile`, `elaborate`,
`sim_gold`, `assert`, `synth`, `equiv`, `timing`, or `ppa_target`.
The human report also lists direct-baseline, generic-agent baseline, and PRISM run report paths per case,
rendered relative to the benchmark run directory when possible, plus the evidence
confidence attached to each outcome. This keeps the machine-readable matrix and
the inspectable artifacts connected even after a run directory is archived or
copied elsewhere.
Every PRISM run linked from the matrix also has a `run_package_manifest.json`
that is audited alongside `episode.json`, `state.json`, telemetry, reports, and
evidence artifacts. This gives the experiment a stable RunPackage boundary even
before any external model keys are selected. The audit rejects manifest
traceability summaries that drift from the episode candidates or EDA evidence.
Direct baselines run before PRISM when the benchmark is not in `--dry-run` mode:
they use a single structured model call to emit raw RTL, then reuse the same
verification planner and tool adapter boundary as PRISM. Each direct-baseline and
PRISM row includes a redacted model telemetry summary with provider, model,
schema, token total, and request-identifier counts; prompts, secrets, base URLs,
and raw provider responses are not copied into benchmark reports.
Generic coding-agent baselines are external-command baselines. PRISM writes a
baseline prompt and output directory, runs the configured Codex or Claude Code
command under a bounded timeout, and records command provenance, stdout/stderr,
runtime, exit status, and a local report without copying secrets into the
matrix. Missing generic-agent commands stay visible as `not_attempted` rows so
the first comparison axes cannot silently disappear.
Benchmark reports also include a claim-readiness summary that keeps weak,
fake-only, skipped, or simulation-only evidence from being mistaken for
paper-claimable synthesis, equivalence, timing, or PPA proof. A matrix is
paper-claimable only when every attempted PRISM row has paper-claimable evidence
at or beyond the `synth` backend gate and the direct/raw baseline was attempted
with a non-fake provider, while the required Codex and Claude Code generic-agent
baselines were attempted.
When a split manifest is supplied, `bench run` filters to the selected split,
records per-row memory-write permission, and preserves pending or limit-skipped
cases as `not_attempted` rows instead of silently dropping them from the matrix.

## Harness Evolution

Harness evolution is governed by generated proposal artifacts. Proposals are
ignored by Git, require human approval, and carry a change contract, regression
commands, and rollback plan. They do not patch framework code automatically.

```bash
uv run prism evolve propose runs/ --output-dir proposals
uv run prism evolve eval proposals/<proposal_id>.json
```

`prism evolve propose` clusters run telemetry, candidate episodes, memory
promotion decisions, and benchmark success matrices into typed mutation
proposals. `prism evolve eval` validates one proposal and runs the proposal's
allow-listed regression commands before any maintainer chooses to implement it.

## Architecture

Agents do not directly mutate accepted run state. Each agent returns a `ProposalEnvelopeIR` with a base state hash, read set, write set, intended stage, patch bundle, and required validators. The transaction manager validates schemas, anchor freshness, semantic write ownership, and stage checks before committing a new `HarnessStateIR`.

This keeps the harness replayable:

- artifact references include path, SHA256, producer, and stage;
- tool evidence includes command, redacted environment, `contract_hash`,
  `tool_config_hash`, redacted `environment_fingerprint`, artifact hashes, verdict,
  metrics, and log digest;
- `prism audit` rejects archived evidence that lacks required replay metadata or
  includes a raw tool path in the environment fingerprint;
- the PEV loop rejects non-replayable tool evidence before committing it to
  accepted run state;
- failed gates are normalized into failure cards and bounded repair attempts before a candidate verdict is finalized;
- model calls, tool runs, repairs, and write proposals are gated by deterministic dispatch keys;
- stale evidence is not cited as proof after an input artifact changes.

## Development

The repository versions a no-secret GitHub Actions workflow recipe at
`docs/ci/github-actions.yml`. It mirrors the public local quality gates and does
not require model API keys, local endpoints, commercial EDA tools, or external
benchmark checkouts.

```bash
uv run ruff format --check .
uv run ruff check .
uv run mypy src tests
uv run pytest tests/test_public_hygiene.py
uv run pytest
uv build
WHEEL="$(find dist -name 'prism_rtl-*.whl' | sort | tail -n 1)"
uv venv /tmp/prism-wheel-smoke
uv pip install --python /tmp/prism-wheel-smoke/bin/python "$WHEEL"
/tmp/prism-wheel-smoke/bin/prism --help
/tmp/prism-wheel-smoke/bin/prism --version
/tmp/prism-wheel-smoke/bin/prism audit --help
/tmp/prism-wheel-smoke/bin/prism models
/tmp/prism-wheel-smoke/bin/prism inspect examples/gcd/task.yaml
/tmp/prism-wheel-smoke/bin/prism dry-call --provider fake
/tmp/prism-wheel-smoke/bin/prism providers
/tmp/prism-wheel-smoke/bin/prism tools
/tmp/prism-wheel-smoke/bin/prism bench
/tmp/prism-wheel-smoke/bin/prism memory
/tmp/prism-wheel-smoke/bin/prism evolve
/tmp/prism-wheel-smoke/bin/prism doctor
/tmp/prism-wheel-smoke/bin/prism doctor --run-smoke --run-root /tmp/prism-wheel-doctor-smoke --output /tmp/prism-wheel-doctor.json
```

Public docs and examples should be understandable from a fresh clone. Keep private planning notes, raw run trees, EDA logs, secrets, and external benchmark repositories out of Git.
