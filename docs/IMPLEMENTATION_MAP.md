# PRISM-RTL Implementation Map

This document maps the current clean implementation: the package layout, major
runtime calls, and artifact flow a reader should follow when inspecting a
completed PRISM-RTL run.

## 1. Package Map

```text
src/prism_rtl/
  cli.py
    Command line entry point.

  config.py
    Loads project, provider, model, tool, EDA, and benchmark configuration.
    User-facing provider aliases such as `chatgpt`, `claude`, and `local-llm`
    are normalized here before they enter durable run state. Role-specific
    provider/model overrides are treated as user constraints that TeamLeader
    routing decisions may apply.

  ir/
    Pydantic schemas for all durable state and artifacts. `RoleRoutingDecisionIR`
    records which provider/model a TeamLeader policy chose for a role, why, and
    which runtime-state summary informed the decision.

  runtime/
    The execution kernel: run loop, sessions, context assembly, permissions,
    hooks, transactions, artifact store, telemetry, compaction, and doctor
    checks. The first implemented slice includes `context.py` and
    `runboard_store.py`; the transaction slice adds
    `runboard_transactions.py` for atomic RunBoard commits and rollback.

  providers/
    OpenAI, Anthropic, local OpenAI-compatible, and fake adapters. Converts
    AgentCallIR to provider-native requests and provider responses back to a
    common event stream. The current slice includes request renderers for
    OpenAI Responses, Anthropic Messages, local OpenAI-compatible chat
    completions, and the deterministic fake provider. ProviderRouter can execute
    the run default route or a concrete `RoleRoutingDecisionIR`. Structured
    model calls now carry provider-specific prompt profile metadata, cache
    policy, official-doc provenance, and sanitized prompt metadata into
    telemetry so TeamLeader dispatch traces reveal how OpenAI, Anthropic, local,
    and fake calls were shaped. Structured model calls can now receive the
    active `AgentCallIR` work-order context so the actual provider prompt
    includes the stable prefix, dynamic suffix, context slice IDs, and
    role-scoped tool catalog.

  agents/
    Role definitions, team-leader logic, prompt profile selection, and
    WorkOrderIR construction. The current TeamLeader slice records dynamic
    role-routing decisions before structured model calls and now issues bounded
    work orders for model, reasoning, RTL, verification, EDA, repair, and
    package-review stages. Each work order can be rendered into an AgentCallIR
    context manifest with role-scoped tools and prompt-layout audit evidence.

  prompts/
    Provider-neutral prompt blocks and provider-specific prompt profile
    renderers. The same PRISM semantics are rendered differently for OpenAI,
    Anthropic, and local OpenAI-compatible endpoints. Prompt profiles encode
    role authority, context ordering, tool policy, state handling,
    cache strategy, structured-output strategy, and provider documentation
    provenance without copying third-party prompt text. Prompt layout audits
    check that stable provider policy and tool catalogs remain cache-friendly
    while dynamic RunBoard, work-order, evidence, and user-request content stays
    in the suffix.

  tools/
    Generic coding-agent tools: files, search, shell, long tasks, subagents,
    MCP, tool search, artifact registration, and work-item updates. The current
    implemented slice includes registry/executor plus file, search, shell,
    task-handle, and task-output tools. The subagent slice adds
    dispatch/status/wait tools over typed `WorkOrderIR` objects. The
    tool-search slice adds deterministic catalog injection and cache-friendly
    tool summaries. The artifact slice adds explicit file registration with
    hashes, anchors, and RunBoard events. The permission slice adds policy
    decisions before side-effect execution. The MCP slice adds typed local
    resource list/read surfaces. The work-item slice adds a cache-stable
    `work_item_update`/`todo_update` surface for RunBoard-visible todo state.

  eda/
    Tool discovery, EDA trajectory records, artifact scanning, report parsers,
    and failure routing. EDA tools are executed through generic shell/task
    tools; this package normalizes evidence. The current slice includes
    `trajectory.py`, which turns generic shell results into replayable
    `EdaTrajectoryIR` records, plus `fake_backend.py` for license-free CI and
    example trajectories. It also includes `eda/parsers/` interfaces for VCS,
    Design Compiler, Formality, PrimeTime, and memory compiler report
    normalization, plus an `evidence_bridge.py` path that converts parsed
    trajectories into RunBoard evidence and failure cards. Probe manifests can
    also be promoted into evidence bundles. The current probe slice adds opt-in VCS,
    Design Compiler, Formality, and PrimeTime minimal smoke workspaces under
    `/tmp`, each with a durable `probe_result.json` manifest.
    Commercial readiness also tracks an optional memory compiler command in
    config, doctor, and first-experiment preflight without exposing the command
    text in shareable JSON.

  benchmarks/
    Benchmark acquisition and preparation, starting with MachSuite AES.
    `PreparedProgramInputIR` is the generic input-preparation surface for
    task manifests, source files, reference programs, and data files.
    `MachSuiteAesPreparationIR` wraps that generic surface with AES-specific
    source/data checks and RunBoard input hashes. Benchmark runs persist
    per-case prepared input JSON files and summarize readiness/hash counts in
    the success matrix. Runtime/model telemetry records per-run duration and
    provider usage summaries so the first experiment can compare Codex,
    Claude Code, PRISM+OpenAI, and PRISM+Anthropic before local LLM serving is
    configured. Generic coding-agent baseline slots now capture configured
    external Codex/Claude Code command runs, prompt files, stdout/stderr,
    runtime, exit status, and local reports without treating those outputs as
    PRISM stage-aware evidence. First-experiment preflight checks the required
    Codex, Claude Code, PRISM+OpenAI, and PRISM+Anthropic axes before real API
    or EDA runs are launched, and can optionally run a fake smoke benchmark
    rehearsal that generates and audits a RunPackage in the same preflight
    report. First-experiment comparison then merges completed OpenAI and
    Anthropic benchmark matrices into a single auditable report with
    direct-model ablations, PRISM ablations, runtime, token, and cost evidence
    where available.

  package/
    RunPackage manifest generation and export. The current slice promotes
    `/tmp` EDA probe results and completed PRISM runs into
    `run_package_manifest.json` files with categorized RTL/testbench/script/
    report/IR/telemetry/summary artifacts and normalized hashes. Completed
    runs also persist `work_orders.json` so the RunPackage shows which roles
    the TeamLeader assigned, their allowed tools, read/write scope, and
    completion status. `work_order_agent_contexts.json` records the provider,
    model, visible tool catalog, context slice IDs, prompt-cache key, and
    layout audit for each issued work order. `prism audit` treats both
    work-order files as required RunPackage state and validates that completed
    work orders, role-scoped visible tools, provider cache metadata, and
    prompt-layout readiness are internally consistent.
```

## 2. Top-Level Call Order

```text
prism-rtl run <program> --intent <intent>
  -> cli.main
  -> cli._cmd_run
  -> harness.task_loader.load_task
  -> cli._config_from_args / config.RunConfig.from_env
  -> harness.team_leader.TeamLeader.run
  -> harness.workspace.RunWorkspace.create
  -> harness.run_state.RunState.start
  -> harness.telemetry.TelemetrySink
  -> harness.transaction.TransactionManager
  -> harness.dispatch_gate.DispatchGate
  -> llm.router.ProviderRouter
```

TeamLeader then drives the stage-aware flow:

```text
program analysis
  -> harness.routing.TeamLeaderRoutingPolicy.decide
  -> harness.work_orders.issue_team_leader_work_order
  -> harness.work_order_context.build_work_order_agent_context
  -> llm.router.ProviderRouter.call_structured
  -> harness.transaction.TransactionManager.commit

microarchitecture planning
  -> harness.work_order_context.build_work_order_agent_context
  -> ProviderRouter.call_structured
  -> accept MicroarchitecturePlanIR candidates

candidate rollout
  -> issue reviewer WorkOrderIR
  -> reasoning.templates.write_reasoning_artifacts
  -> issue rtl_generator WorkOrderIR
  -> agents.rtl_generator.DeterministicRTLGenerator.generate
  -> issue verification_planner WorkOrderIR
  -> agents.verification_planner.DeterministicVerificationPlanner.plan
  -> issue eda_driver WorkOrderIR
  -> eda.tool_runner.adapter_for(config).run
  -> eda.evidence_ledger.evidence_replay_metadata_blockers
  -> eda.failure_normalizer.FailureNormalizer.normalize
  -> optional repair_agent WorkOrderIR
  -> agents.repair_agent.DeterministicRepairAgent.propose_repair
```

Finalization:

```text
TeamLeader package_reviewer WorkOrderIR
  -> write episode.json / artifacts.json
  -> harness.work_order_context.build_work_order_agent_context
  -> write work_order_agent_contexts.json
  -> write work_orders.json / state.json
  -> reports.markdown.render_run_report
  -> experiments.telemetry.summarize_run_usage
  -> package.manifest.build_run_package_manifest
  -> write run_package_manifest.json
```

## 3. Runtime Flow

```mermaid
flowchart TD
    A["CLI run command"] --> B["Load config"]
    B --> C["Create run workspace"]
    C --> D["Initialize RunBoardIR"]
    D --> E["TeamLeader routing policy"]
    E --> F["Issue WorkOrderIR"]
    F --> G["Build AgentCallIR work-order context"]
    G --> H["ProviderRouter structured call or bounded local agent"]
    H --> I["Validate typed IR"]
    I --> J["TransactionManager commit"]
    J --> K["Candidate reasoning / RTL / verification"]
    K --> L["Generic EDA adapter execution"]
    L --> M["Normalize evidence and failures"]
    M --> N{"Repair needed?"}
    N -->|"yes"| O["Repair WorkOrderIR"]
    O --> J
    N -->|"no"| P["RunPackage finalization"]
    P --> Q["Work-order AgentCallIR context manifests"]
    Q --> R["Usage summary and package manifest"]
```

## 4. Tool Call Lifecycle

```text
ToolCallIR
  -> resolve ToolSpecIR by name or alias
  -> validate JSON schema
  -> run tool-specific semantic validation
  -> evaluate permissions
  -> execute tool
  -> stream progress
  -> persist large output or generated artifacts
  -> normalize ToolResultIR and ToolExecutionIR
  -> create RunBoard transaction with tool execution/result events
  -> return provider-native tool result
```

Concurrency policy:

- read-only/search tools can batch in parallel,
- file writes, shell commands, long tasks, and EDA license actions run serially
  by default,
- future schedulers may add resource locks for independent EDA jobs.

## 5. EDA Trajectory Flow

```text
run_shell / run_long_task
  -> ShellCommandIR
  -> command execution in run workspace or /tmp probe workspace
  -> raw stdout/stderr capture
  -> artifact scan
  -> EdaTrajectoryIR
  -> parser selection
  -> EvidenceIR
  -> FailureCardIR when needed
  -> stage-routed repair decision
```

EDA execution remains generic. Domain value comes from trajectory capture,
report parsing, artifact hashes, and failure routing.

Probe packaging:

```text
eda.probes.run_*_minimal_probe
  -> eda.probes._finalize_probe_result
  -> package.manifest.build_probe_run_package_manifest
  -> /tmp/.../run_package_manifest.json
```

## 6. Prompt Cache Layout

```text
Stable prefix:
  PRISM policy and product identity
  provider-specific prompt profile
  agent role contract
  agent mode contract
  stage machine
  IR schemas
  stable tool namespace descriptions
  stable tool schemas for the role

Dynamic suffix:
  RunBoard slice
  active WorkOrderIR
  recent artifacts and evidence
  recent failure cards
  current user request
  recent conversation state
```

The context builder owns this layout. Provider adapters translate it into
OpenAI prompt-cache keys, Anthropic cache controls, or local-compatible request
metadata as supported.
`ContextSliceIR` and `PromptCachePlanIR` make stable-prefix, dynamic-suffix,
tool-catalog, and RunBoard slices explicit so routing and cache behavior can be
audited independently of raw prompt text.

Prompt profiles must be authored from official provider guidance and internal
PRISM requirements. Third-party prompt collections may inform architecture
patterns, but raw prompt text should not be copied into public source or docs.

## 7. Agent Role Call Graph

```text
team_leader
  -> program_analyzer
  -> contract_resolver
  -> microarchitecture_planner
  -> rtl_generator
  -> verification_planner
  -> eda_driver
  -> eda_triage
  -> repair_agent
  -> package_reviewer
```

The actual run may skip or revisit roles. The team leader owns stage
transitions; subagents own bounded work orders.

## 8. First Implementation Slices

1. Done: scaffold package entry point alias, clean IR schemas, prompt-cache
   aware context builder, RunBoard persistence, provider adapter protocol, fake
   provider, and tests.
2. Done: implement generic file/search/shell/task-output/tool-search/artifact,
   permission, MCP list/read, and work-item update tools behind `ToolSpecIR`
   and `ToolResultIR`.
3. Done: add subagent dispatch and long-running task handles. Long-running
   task start/status/output/cancel handles are implemented, and subagent
   dispatch/status/wait tools now consume typed `WorkOrderIR` scopes.
4. Done: implement RunBoard transactions beyond simple persistence.
5. Done: implement first EDA trajectory capture from generic shell results.
6. Done: add provider adapters that consume `AgentCallIR` directly and render
   provider-native request bodies.
7. Done: add fake EDA backend through the new trajectory path.
8. Done: add MachSuite AES preparation metadata and RunBoard input hashes.
9. Done: add VCS/DC/Formality/PrimeTime/memory compiler parser interfaces.
10. Done: add parser-backed RunBoard evidence cards.
11. Done: add opt-in `/tmp` commercial-tool smoke probes for VCS, Design
    Compiler, Formality, and PrimeTime minimal flows.
12. Done: connect probe manifests to parser-backed evidence bundles.
13. Done: implement RunBoard transactions beyond simple persistence.
14. Done: add subagent dispatch and long-running task handles. Generic
    long-running task handles and typed subagent dispatch/status/wait surfaces
    are implemented.
15. Done: add TeamLeader role-routing decisions and cache/context slice
    manifests for structured model calls.
16. Done: harden generic tool execution traces. `ToolExecutor` now records
    `ToolExecutionIR` plus a RunBoard transaction for each recorded tool call,
    and the default tool registry includes workspace-scoped `edit_file` and
    `apply_patch` tools.
17. Done: add a generic benchmark input-preparation interface. MachSuite AES
    now exposes `PreparedProgramInputIR` while preserving AES-specific
    readiness checks, so later program tracks can reuse the same task/source/
    reference/data hash surface.
18. Done: connect prepared inputs to benchmark evaluation output. Benchmark
    runs now write `prepared_inputs/*.json` artifacts and include prepared
    input readiness, hash counts, contract hash, and artifact path in each
    success-matrix row.
19. Done: promote `/tmp` EDA probe outputs into RunPackage manifests. VCS,
    Design Compiler, Formality, and PrimeTime probe finalization now writes a
    `run_package_manifest.json` beside `probe_result.json`, categorizing
    RTL/script/report artifacts and preserving normalized artifact hashes for
    later agent context and replay.
20. Done: add experiment-readiness usage telemetry. PRISM runs now emit
    `usage_summary.json` with runtime, provider/model call counts, input/output
    tokens, cached/cache-write/cache-read tokens, reasoning tokens when exposed,
    and optional estimated API cost from a configured price table. The first
    experiment track is Codex, Claude Code, PRISM+OpenAI, and PRISM+Anthropic;
    local OpenAI-compatible models remain supported but excluded from the first
    experiment track until local serving is configured.
21. Done: add generic coding-agent baseline artifacts. Benchmark runs now
    include Codex and Claude Code baseline slots, command-template configuration
    through environment variables or CLI flags, per-baseline prompt/output
    directories, stdout/stderr capture, telemetry, local reports, matrix rows,
    claim-readiness blockers, and benchmark audit checks.
22. Done: write normal-run RunPackage manifests. Completed PRISM runs now emit
    `run_package_manifest.json` after final telemetry, hashing top-level IR
    snapshots, reports, telemetry, usage summaries, candidate RTL/testbench
    artifacts, and evidence-linked outputs. `prism audit` validates the manifest
    schema, run identity, runboard hash, and every recorded package artifact hash.
23. Done: add first-experiment preflight and comparison artifacts.
    `prism bench preflight` checks the Codex, Claude Code, PRISM+OpenAI, and
    PRISM+Anthropic axes, excludes local OpenAI-compatible models from the first
    experiment track, verifies MachSuite AES readiness, and confirms commercial
    tool-flow configuration without leaking secrets. `prism bench compare`
    combines completed provider-specific benchmark runs into
    `first_experiment_comparison.json`, `report.md`, and `report.html` so the
    first paper experiment has a single comparison artifact before manual model
    and API-key selection.
24. Done: add PRISM ablation baselines for the first experiment. Benchmark
    runs can now include `prism-without-plan` and `prism-without-repair`
    ablations, selected through `PRISM_ABLATIONS` or repeated `--ablation`
    flags. The first ablation preserves a structured PRISM prompt but skips the
    intermediate microarchitecture plan; the second runs the stage-aware flow
    with repair disabled. Matrix rows, claim-readiness checks, audit artifacts,
    and first-experiment comparison reports now surface those ablation results
    next to the full PRISM and generic-agent baselines.
25. Done: harden provider-specific prompt profiles for structured agent calls.
    OpenAI profiles now record Responses-oriented structured outputs,
    `prompt_cache_key`, previous-response state handling, and tool-search
    policy. Anthropic profiles now record Messages-oriented tools/system/
    messages ordering, `cache_control`, client-tool execution boundaries, and
    cache token telemetry. Local profiles remain compact and validation-first.
    TeamLeader role profiles explicitly name dynamic role assignment,
    WorkOrderIR creation, stage transitions, and the rule that the harness owns
    mutation and tool execution.
26. Done: add prompt-layout audit for cache-friendly agent calls. The audit
    checks that stable prefix blocks are stable and cacheable, tool catalogs are
    represented by a stable context slice, dynamic work-order content stays out
    of the prefix, and provider-native OpenAI or Anthropic cache markers are
    present when supported.
27. Done: persist TeamLeader-issued WorkOrderIR records in completed runs.
    TeamLeader now records issued and completed work orders for structured
    model calls, reasoning checks, RTL generation, verification planning, EDA
    tool-flow execution, bounded repair attempts, and RunPackage preparation.
    `work_orders.json`, `state.json`, telemetry events, and RunPackage manifests
    now expose dynamic role assignment, allowed tool scope, expected artifacts,
    read/write anchors, and completion status.
28. Done: render work orders into cache-aware agent-call context manifests.
    Each WorkOrderIR can now produce an AgentCallIR-shaped context using the
    selected provider/model, role mode, stable role blocks, dynamic work-order
    and RunBoard slices, and the role-scoped visible tools. Completed runs write
    `work_order_agent_contexts.json` and telemetry with prompt-layout audit
    readiness so the user can inspect whether a future LLM worker would receive
    a cache-friendly tool/system/context layout.
29. Done: audit work-order and agent-context readiness before experiments.
    `prism audit` now requires `work_orders.json` and
    `work_order_agent_contexts.json`, validates that finalized runs have no
    active work orders, checks that every work order has a matching
    cache-aware context manifest, rejects omitted allowed tools and blocked
    prompt layouts, and reports prompt-layout readiness counts in the audit
    JSON.
30. Done: feed model-call work orders through AgentCallIR context. TeamLeader
    now builds a work-order `AgentCallIR` before structured provider calls for
    program analysis and microarchitecture planning, records the dispatch-time
    context manifest in telemetry, and passes the stable prefix plus dynamic
    work-order suffix into `ProviderRouter` so real OpenAI, Anthropic, local,
    and fake model calls are shaped by the same context contract that the
    RunPackage later audits.
31. Done: add first-experiment fake harness rehearsal. `prism bench preflight`
    now accepts `--run-rehearsal` and `--rehearsal-root` to run a no-API,
    no-commercial-EDA smoke benchmark through the fake backend, audit the
    generated benchmark RunPackage, and report nested run, work-order,
    agent-context, and prompt-layout readiness counts beside the real
    first-experiment blockers.
32. Done: surface stage/evidence rehearsal readiness. The same rehearsal now
    reports candidate count, evidence item count, max evidence gate, and
    paper-claimable evidence count, and blocks the rehearsal check if the fake
    path did not actually exercise stage-aware candidates and EDA evidence.
33. Done: add RunPackage traceability summaries. `run_package_manifest.json`
    now records microarchitecture candidate IDs, evidence gate/status counts,
    tool-flow coverage, and max evidence gate, and `prism audit` rejects a
    manifest whose summaries drift from the persisted episode evidence.
34. Done: expose memory compiler readiness. `RunConfig`,
    `tools doctor --commercial`, and `bench preflight` now understand
    `PRISM_MEMORY_COMPILER_COMMAND` or `--memory-compiler-command` as an
    optional commercial memory-generation readiness signal, reported only as a
    configured boolean.

## 9. Test Map

```text
tests/ir/
  Schema validation, JSON round trips, compatibility migrations.

tests/runtime/
  Run loop, transactions, rollback, compaction, permissions, hooks.

tests/providers/
  Fake provider, OpenAI/Anthropic request-shape conversion, tool-result mapping.

tests/tools/
  File/search/shell/task/subagent behavior with fake execution.

tests/eda/
  Fake trajectories, parser fixtures, failure routing, artifact scanning.

tests/integration/
  End-to-end fake MachSuite AES run from Program + HardwareIntent to
  RunPackageManifestIR.
```

Commercial EDA tests must be opt-in and must write outputs outside the public
repository, normally under `/tmp/prism-rtl-*`.
