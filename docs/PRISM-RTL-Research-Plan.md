# PRISM-RTL Research Plan

> **P**rogram-to-RTL **R**easoning with **I**ntermediate **S**tage-aware **M**icroarchitecture planning  
> **Date**: 2026-05-25  
> **Venue**: Independent Research Workspace  
> **Status**: Planning Phase — Ready for Execution

---

## 1. Vision & Contribution

### Thesis Statement

Current LLM-based RTL generation treats the problem as "natural language → Verilog." This skips the central hardware design question: **how should a computation be spatialized into microarchitecture?**

PRISM-RTL shifts the paradigm:

> **Reference program semantics → typed microarchitecture decision space → EDA-gated bounded search → RTL**

The agent must decide how computation should be **pipelined, buffered, parallelized, and resource-bound** before RTL emission. The entire process is governed by a **stage-aware Plan-Execute-Verify (PEV) loop** with evidence-gated memory promotion.

### Core Contribution

1. **Program-to-Microarchitecture Planning IR**: Explicit `ProgramAnalysisIR` and `MicroarchitecturePlanIR` before RTL generation
2. **Stage-Aware PEV Loop**: Feedback is routed to the responsible stage (program analysis, microarchitecture planning, RTL generation, verification, synthesis)
3. **EDA-Gated Memory Promotion**: Clean tool-backed episodes are promoted to typed memory only in train mode; inference uses frozen read-only memory
4. **Empirical Comparison**: Systematic evaluation against direct LLM, spec-to-RTL agents, and HLS baselines

---

## 2. Problem Statement

### From Professor.md Feedback

The advisor's key critiques of the previous approach:

- **Input ambiguity**: Natural language specs are too long and imprecise. "Program is what we should receive."
- **Missing microarchitecture decisions**: "Where to cut and parallelize/pipeline/memorize" is the real design question. RTL conversion is trivial once structure is decided.
- **Chat-driven inefficiency**: Manual chat iteration is too slow, non-optimal, and unproductive. "Script it so it runs by itself 10-20 times."
- **Tool automation**: The framework must detect when to call external tools (simulator, synthesizer) and route results automatically.
- **Information flow focus**: "What matters is where feedback enters and how it changes internal state," not which agent exists.

### Prior Work Gap

| System | Input | Microarchitecture Decision | PEV Loop | PPA Feedback | Program Semantic Analysis |
|---|---|---|---|---|---|
| VerilogEval | NL spec | none | tests | no | no |
| MAGE | NL spec | limited | yes | limited | no |
| C2HLSC / HLSPilot | C/C++ | HLS compiler directives | HLS flow | yes | compiler, not agent |
| FormalRTL | NL / assertions | agent roles | formal | limited | no |
| **PRISM-RTL (this work)** | **reference program + contract** | **ProgramAnalysisIR + MicroarchitecturePlanIR** | **yes (stage-aware)** | **yes (DC/PT)** | **yes (agent-driven)** |

---

## 3. Architecture

### Harness 3-Layer Mapping (Code-as-Agent-Harness Philosophy)

> *From "Code as Agent Harness" survey (arXiv 2605.18747v1): code is not output but executable operational substrate; reasoning must be externalized into inspectable state; long-term tasks need closed-loop control; memory includes telemetry and governance; multi-agent scaling requires shared substrate and transactional consistency.*

| Layer | RTL-Domain Mapping | Concrete Objects |
|---|---|---|
| **Interface** | Typed inputs, tool schemas, permission boundaries | `ProgramTaskIR`, `MicroarchitecturePlanIR`, `ArtifactRef`, `ToolRunRequest`, `ToolRunEvidence` |
| **Mechanisms** | PEV loop, agents, workspace, sandbox, tool execution, failure routing | `TeamLeader`, `ProgramAnalyzer`, `MicroarchitecturePlanner`, `RTLGenerator`, `Verifier`, `SynthesisAgent`, `ToolRunner`, `MemoryWriteGate` |
| **Scaling** | Parallel rollouts, memory compaction, frozen versions, benchmark automation | `RunManifest`, `MemoryVersion`, `BenchmarkSuite`, `EvaluationReport` |

### Agent Role Decomposition

| Role | Responsibility | State Mutation? |
|---|---|---|
| `TeamLeader` | Owns PEV loop, delegates agents/tools, decides next action from evidence | proposes transitions only |
| `ProgramAnalyzer` | Converts reference program → behavior/constraint `ProgramAnalysisIR` | no |
| `MicroarchitecturePlanner` | Chooses pipeline, parallelism, buffering, memory, resource sharing → `MicroarchitecturePlanIR` | no |
| `RTLGenerator` | Writes RTL according to plan → `RTLArtifactIR` | candidate artifact only |
| `Verifier` | Plans and writes tests/assertions/reference checkers | validation artifact only |
| `ToolExecutionService` | Runs Verilator/VCS/DC/Formality, captures evidence | framework-owned |
| `SynthesisAgent` | Diagnoses DC logs, proposes synthesis fixes | no |
| `OptimizerAgent` | Proposes PPA-improving actions after valid baseline | no |
| `MemoryCurator` | Proposes memory candidates from episodes | no |
| `EvaluatorAgent` | Compares baseline vs PRISM vs prior work | reports only |

### State & Artifact Schema

```
ProgramTaskIR
  → ProgramAnalysisIR (dataflow, control, memory access patterns)
  → MicroarchitecturePlanIR (partition, schedule, pipeline, parallelism, binding, memory, interface, control)
  → RTLArtifactIR (RTL files, module hierarchy, port/interface facts)
  → VerificationArtifactIR (testbench, assertions, reference model binding)
  → ToolRunEvidenceIR (tool, command hash, artifact hashes, verdict, metrics, log digest)
  → CandidateEpisodeIR (full PEV trace)
  → MemoryProposalIR (DesignPatternMemory, RTLPatternMemory, VerificationPatternMemory, GuardScar)
```

---

## 4. Verification Design

### TB 3-Level Strategy

| Level | Name | Use When | Artifacts |
|---|---|---|---|
| **1** | Simple SV self-checking | pure function, fixed transaction kernel | `tb_top.sv`, golden vectors, latency-aware scoreboard |
| **2** | Protocol assertions | valid/ready, AXI-stream, latency-variable pipeline | `interface.sv`, `assertions.sv`, latency-aware scoreboard |
| **3** | Full UVM | bus protocols, multiple drivers/monitors, coverage | UVM package, sequence, driver, monitor, scoreboard, coverage |

### Tool Flow Gates (6 stages)

```
[0] Verilator smoke       → syntax/elab fast fail
[1] VCS simulation        → compile/elab/sim + TB + assertions
[2] DC synthesis          → area, timing, WNS/TNS, cell count
[3] Formality             → RTL vs gate-level netlist equivalence
[4] PrimeTime             → signoff-style timing evidence
[5] Evidence normalization  → ToolRunEvidenceIR / FailureCardIR
```

**Note**: Formality checks RTL vs synthesized netlist, not reference program vs RTL. Functional correctness is proven by simulation scoreboard comparing reference program output vs RTL output.

### New IR Definitions

- `TestPlanIR`: test level, scenarios, vector strategy, coverage targets, pass gates
- `ReferenceModelBindingIR`: program path/hash, language, runner command, input/output serialization, determinism policy
- `ScoreboardIR`: comparison mode (cycle_exact / fixed_latency / variable_latency_tagged / stream_packet), latency model, tolerance
- `AssertionPlanIR`: protocol rules, reset assumptions, SVA properties, bound signals
- `ToolFlowPlanIR`: ordered gates, command templates, pass/fail predicates, redaction policy
- `FailureCardIR`: failure class, source tool, log digest, blamed stage, candidate repair actions, recurrence signature

---

## 5. Dataset Acquisition

### External Sources (not committed, normalized into repo manifests)

| Source | Candidate Programs | Class |
|---|---|---|
| PolyBench/C | `atax`, `mvt`, `gemm`, `bicg`, `fdtd-2d` | dataflow, memory |
| MachSuite | `gemm/blocked`, `stencil2d`, `spmv/crs`, `fft/strided` | dataflow, memory, control |
| CHStone | `aes`, `sha`, `adpcm`, `jpeg`, `mips` | control, crypto, media |
| Xilinx Vitis HLS | FIR, 2D convolution, AXI stream, array partition | streaming, protocol, memory |
| Xilinx Packet Processing | ARP, traffic manager, packet parser | control/protocol |
| Rosetta Vitis | optical flow, digit recognition, spam filter | dataflow, memory |
| C2HLS / HLStrans | PolyBench/MachSuite-derived C | HLS baseline |
| TACLeBench | `bitcount`, `fir2dim`, `sha`, `adpcm`, `gsm` | control/timing |
| LeFlow | TensorFlow → LLVM IR → FPGA | dataflow/control |
| LegUp | C → FPGA high-level synthesis | control/memory |
| HLSFactory | PolyBench/MachSuite/CHStone adapters | acquisition infra |
| DPDK-style RSS | Toeplitz hash RSS | streaming/protocol |

### Repo-Owned Seed Cases (12 initial)

`fir_16tap`, `conv2d_3x3_linebuffer`, `matrix_vector_16x16`, `gcd_euclid`, `packet_header_parser_ipv4`, `histogram_256bin`, `sliding_window_sum`, `axi_stream_filter_tlast`, `polybench_atax`, `machsuite_stencil2d`, `chstone_sha`, `vitis_axi_stream_sidechannel`

---

## 6. LLM Provider Architecture

### Provider Routing

| Provider | Env | Prompt Style | Output Contract | Fallback |
|---|---|---|---|---|
| **OpenAI** | `OPENAI_API_KEY`, `RTL_AGENT_OPENAI_MODEL=gpt-5.4` | JSON-schema-first, strict response schema, compact | Pydantic JSON validation, retry on schema error | Claude for reasoning-heavy planning |
| **Claude** | `ANTHROPIC_API_KEY`, `RTL_AGENT_ANTHROPIC_MODEL=claude-opus-4-6` | XML sectioning, role boundaries, forbidden actions | JSON inside XML-delimited contract | OpenAI for strict schema generation |
| **Local** | `RTL_AGENT_LOCAL_BASE_URL`, `RTL_AGENT_LOCAL_MODEL` | Small context, few-shot, lower complexity | minimal JSON, local validation/repair | OpenAI/Claude after local failure |

All providers emit the **same Pydantic-typed output contract**. The prompt profile adapts schema framing and sectioning, but the harness enforces one canonical artifact type regardless of provider.

### Prompt Style Differences

| Aspect | OpenAI | Claude | Local |
|---|---|---|---|
| System prompt | short, clear role | long persona + forbidden actions | concise role, few-shot examples |
| User prompt | JSON schema inline, compact | XML sectioning (`<design_plan>`, `<constraints>`) | Markdown + code blocks |
| Output format | `response_format={type:"json_object"}` | JSON inside XML delimiters | Plain JSON, schema validation required |
| Few-shot | 1-2 examples, schema-centric | 3-5 examples, narrative-centric | 5+ examples, pattern matching |
| Error handling | schema error → retry with correction | XML parse error → re-delimit | JSON parse error → regex fallback |
| Strength | schema compliance, tool calling | reasoning, long-context, role adherence | cheap, fast, offline |

### Task-to-Provider Mapping

- `ProgramAnalyzer`, `MicroarchitecturePlanner`: Claude primary, OpenAI fallback
- `SchemaEmitter`, `FailureCardNormalizer`: OpenAI primary
- `RTLGenerator`: OpenAI/Claude A/B, local for smoke
- `SimpleTBGenerator`: local-first for cheap cases, OpenAI fallback
- `MemoryCurator`: Claude primary, deterministic write gate final

### Unified Output Contract

Regardless of provider, every agent returns a **single Pydantic model** that the harness validates before any state transition. This is the core Harness principle: *the code (Pydantic schema) is the operational substrate; the LLM fills it; the harness enforces it.*

---

## 7. Implementation Roadmap

### Phase 1: Foundation (Week 1-2)

| Task | Output | QA |
|---|---|---|
| Git archive & clean slate | `archive/orbit-agent-engineer-flow-v2-2026-05-25` branch, `feat/prism-rtl-clean-slate` branch, `src/prism_rtl/` structure | archive branch exists, `src/orbit/` removed |
| ADR | `docs/adr/2026-05-25-prism-rtl-clean-slate.md` | PRISM thesis and legacy policy stated |
| Dataset schema | `src/prism_rtl/datasets/program_task.py`, `data/program_tasks/manifest.sample.jsonl` | 12 seed cases validate, leakage policy enforced |
| EDA smoke | `docs/eda-tool-smoke-report.md` | all tools version + exit code recorded, no secrets |

### Phase 2: Core Framework (Week 2-4)

| Task | Output | QA |
|---|---|---|
| LLM provider router | `src/prism_rtl/llm/{types,providers,router,prompt_profiles}.py` | provider payload differences + fallback tested |
| Core schemas | `src/prism_rtl/ir/{program,microarchitecture,artifacts,verification,toolflow,episode}.py` | strict Pydantic round-trip, `extra="forbid"` |
| TeamLeader PEV runner | `src/prism_rtl/harness/{team_leader,run_state,routing}.py` | dry-run records plan→execution→failure→revision→stop |
| Candidate workspace | `src/prism_rtl/harness/{workspace,candidate,artifact_hash}.py` | run directory contains manifest, hashes, episode JSON |

### Phase 3: Verification Pipeline (Week 4-5)

| Task | Output | QA |
|---|---|---|
| TB generation | `src/prism_rtl/verification/{tb_generator,scoreboard,assertions}.py` | FIR/GCD Level 1, AXI Level 2 tests pass |
| Tool flow | `src/prism_rtl/verification/tool_flow.py` | 6-stage gate order enforced |
| Failure cards | `src/prism_rtl/verification/failure_card.py` | tool failures normalize to FailureCardIR |

### Phase 4: Benchmark & Comparison (Week 5-8)

| Task | Output | QA |
|---|---|---|
| Memory governance | `src/prism_rtl/memory/{models,sqlite_store,write_gate}.py` | train promotes clean evidence, inference mutation fails |
| Benchmark harness | `src/prism_rtl/experiments/{manifest_runner,baselines,metrics,reports}.py` | 12 seed cases produce JSON metrics for ≥1 baseline + PRISM |

### Phase 5: Paper Writing (Week 8-10)

| Task | Output | QA |
|---|---|---|
| Evidence pipeline | `research-notes/topics/2026-05-25/prism-rtl-paper-outline.md`, `scripts/reports/prism_metrics_table.py` | outline + metrics table exist |

---

## 8. Paper Structure

1. **Introduction**: Problem (NL-to-Verilog bypasses microarchitecture), contributions
2. **Motivation & Gap**: Taxonomy table showing prior work limitations
3. **System Overview**: Information flow diagram (program → analysis → plan → RTL → verify → synthesize → feedback → revise)
4. **Algorithm**: Formal objects (P, C, O, A, M, R, V, S), bounded PEV pseudo-code, stopping conditions
5. **Implementation**: Agent roles, IR schemas, TB levels, tool flow
6. **Evaluation**: 3 questions — (a) Does explicit planning improve pass rate/PPA? (b) Does stage-aware feedback reduce iterations? (c) Does evidence-gated memory improve candidates without inference contamination?
7. **Case Studies**: 2-3 kernels with iteration-by-iteration evidence trace
8. **Limitations**: Restricted program subset, no global optimality guarantee, equivalence bounded by contract/test scope

---

## 9. Risk & Mitigation

| Risk | Impact | Mitigation |
|---|---|---|
| Dirty branch hides work | lost work | archive branch + per-file ledger before any deletion |
| Scope explosion | no runnable MVP | build smallest self-running TeamLeader loop first |
| Program benchmark too broad | weak results | start with 12 seed cases where microarchitecture matters |
| Backend lock-in | research becomes framework demo | keep PRISM-native schemas, backend as adapter only |
| EDA tool instability | unreliable experiments | Verilator smoke first; VCS/DC/Formality scheduled with sanitized logs |
| Memory contamination | holdout leakage | strict train/inference split, frozen memory versions, write gate tests |
| PPA non-reproducible | weak paper | hash artifacts, record tool versions, fixed seeds, run manifests |
| "HLS with agents" dismissal | reviewer rejection | make HLS explicit baseline; show PRISM produces human-readable MicroarchitecturePlanIR; emphasize agentic decision policy |
| Reference equivalence difficulty | false confidence | restricted kernel subset, explicit I/O contract, differential tests, optional formal |
| Search space explosion | wasted iterations | typed action space, stage-specific routing, declared decision axes, Pareto tracking |

---

## 10. Next Actions (Immediate)

1. **Archive current branch**: `git branch archive/orbit-agent-engineer-flow-v2-2026-05-25`
2. **Create clean-slate branch**: `git checkout -b feat/prism-rtl-clean-slate`
3. **Write ADR**: `docs/adr/2026-05-25-prism-rtl-clean-slate.md`
4. **Run EDA smoke**: `verilator_bin --version`, `vcs -ID`, `dc_shell -version`, etc.
5. **Define first 3 seed cases**: FIR, GCD, matrix-vector with I/O contracts
6. **Implement ProgramTaskIR**: Pydantic model with validation

---

## 11. Harness Philosophy Traceability

| Survey Principle | PRISM-RTL Application | Evidence in This Plan |
|---|---|---|
| Code as executable substrate | RTL, TB, tool scripts are executable artifacts, not prose | Section 4: TB 3-level, tool flow gates, FailureCardIR |
| Externalized reasoning state | `ProgramAnalysisIR`, `MicroarchitecturePlanIR`, `FailureCardIR` | Section 3: schema hierarchy; Section 4: new IR definitions |
| Closed-loop PEV control | TeamLeader owns plan→execute→verify→revise | Section 3: PEV loop with 5 stopping conditions |
| State governance with telemetry | SQLite memory, tool ledger, memory versions, frozen inference; every tool run produces immutable `ToolRunEvidenceIR` telemetry | Section 3: MemoryWriteGate; Section 7 Phase 4: memory governance; all evidence is append-only telemetry |
| Multi-agent transactional consistency | **Agents are proposers only**; harness validates Pydantic output, runs tools, and commits memory transactionally; no agent mutates global state directly | Section 3: agent roles with explicit "proposes only" / "validation artifact only" / "reports only" mutation rules; Section 6: unified Pydantic output contract regardless of provider |

---

*Plan complete. Ready for execution.*
