# PRISM-RTL

PRISM-RTL은 참조 프로그램과 작은 하드웨어 계약을 입력으로 받아 프로그램 분석, 단계 인식 마이크로아키텍처 후보, SystemVerilog 산출물, 검증 계획, EDA 증거, 재현 가능한 실행 보고서를 만드는 Python 프레임워크입니다.

핵심 흐름은 다음과 같습니다.

```text
reference program + hardware contract
  -> ProgramAnalysisIR
  -> MicroarchitecturePlanIR candidates
  -> RTL + verification artifacts
  -> tool evidence
  -> bounded repair
  -> report
```

## 설치

`uv`가 아직 없다면 먼저 설치해야 합니다. Linux, macOS, Windows용 standalone
installer와 package-manager 방식은
[공식 uv 설치 가이드](https://docs.astral.sh/uv/getting-started/installation/)에서
확인할 수 있습니다.

```bash
git clone https://github.com/JiminHwang-0623/PRISM-RTL.git
cd PRISM-RTL
uv sync --locked --dev
uv run prism --help
uv run prism --version
uv run prism doctor
uv run pytest
```

Python 3.11 이상이 필요합니다. `uv sync --locked --dev`는 `uv.lock`을 사용하므로
local development, smoke check, public CI recipe가 같은 dependency set을 해석합니다.

## 설정

`.env.example`은 PRISM-RTL이 읽는 runtime 환경 변수를 문서화합니다. 지속적인 로컬
기본값이 필요하면 파일을 복사하거나 필요한 줄만 source하면 됩니다. 예시는 fresh
clone이 secret 없이 동작하도록 `PRISM_DEFAULT_PROVIDER=fake`를 유지하며, 빈 optional
값은 unset으로 처리합니다. Local OpenAI-compatible endpoint를 실제로 띄우기 전까지
`PRISM_LOCAL_BASE_URL`과 `PRISM_LOCAL_MODEL`은 비워두세요.

주요 설정은 다음과 같습니다.

- Provider key와 model: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
  `PRISM_OPENAI_MODEL`, `PRISM_ANTHROPIC_MODEL`, `PRISM_LOCAL_BASE_URL`,
  `PRISM_LOCAL_API_KEY`, `PRISM_LOCAL_MODEL`.
- Run/memory 경로: `PRISM_RUN_ROOT`, `PRISM_MEMORY_DB`,
  `PRISM_MEMORY_VERSION`. `PRISM_MEMORY_DB`가 unset이면 memory는
  `runs/prism_memory.sqlite`를 사용합니다.
- Commercial backend 입력: `PRISM_SYNTH_TARGET_LIBRARY`,
  `PRISM_SYNTH_LINK_LIBRARY`, `PRISM_SYNTH_CLOCK_PERIOD_NS`, SRAM macro 생성 flow용
  optional `PRISM_MEMORY_COMPILER_COMMAND`.

## 빠른 실행

외부 EDA 라이선스 없이 fake tool flow를 실행할 수 있습니다.

```bash
uv run prism run examples/gcd/task.yaml --dry-run
uv run prism run examples/fir_16tap/task.yaml --tool-flow fake
```

각 실행은 `runs/<run_id>/` 아래에 `episode.json`, `artifacts.json`, `state.json`, `telemetry.jsonl`, `report.md`, `report.html`, 실행 가능한 reasoning check, RTL, testbench artifact를 생성합니다. 이 디렉터리는 Git에서 무시됩니다.

실행 또는 benchmark 디렉터리를 공유하거나 인용하기 전에 artifact 무결성을 확인할 수 있습니다.

```bash
uv run prism audit runs/<run_id>
uv run prism audit runs/<benchmark_run_id>
uv run prism audit runs/<benchmark_run_id> --require-paper-claimable
```

Audit은 필수 파일, 저장된 schema payload, artifact hash, tool-evidence
input/output hash를 검증합니다. 또한 `telemetry.jsonl`을 파싱하고 raw prompt,
API key, likely secret value가 archive trace에 들어오면 거부합니다. Benchmark
디렉터리에서는 claim readiness를 다시 계산하고 direct-baseline/PRISM report link도
확인하며, 각 linked report가 success-matrix row에 기록된 `run_id`의 실행인지도
검증합니다. Benchmark audit JSON은 recomputed claim readiness를 `claim_readiness`로
노출하므로, archive된 matrix가 실제로 paper-claimable인지와 남은 blocker를 바로
확인할 수 있습니다. Direct baseline은 linked `baseline_result.json`의 status, gate, notes,
redacted model telemetry가 matrix row와 같은지 확인하고, linked `tool_evidence.json`
input/output hash, telemetry, replay metadata까지 검증한 뒤 raw-vs-PRISM 비교를 신뢰합니다.
`--require-paper-claimable`은 audit을 paper-artifact release gate로 쓸 때 사용합니다.
Benchmark archive 자체는 유효하지만 recomputed `claim_readiness.paper_claimable`
값이 아직 `false`이면 command가 nonzero로 종료됩니다. 생성 뒤 archive 위치가 바뀌어도 원래
`<run_id>/...` 아래에 기록된 경로는 audit 대상 디렉터리 기준으로 다시 해석하고
현재 검토 중인 archive copy에서 검증합니다. Audit 출력의 `conflicts` 값은
`state.json`에 저장된
`ConflictCardIR` 개수입니다. 0이 아니면 stale read나 incompatible write처럼 거절된
transaction proposal이 기록되어 있다는 뜻입니다.

네트워크, 모델 호출, EDA 라이선스 없이 fresh clone public readiness를 확인할 수 있습니다.

```bash
uv run prism doctor
uv run prism doctor --run-smoke --run-root /tmp/prism-doctor-smoke
uv run prism doctor --output /tmp/prism-doctor.json
```

Doctor 출력은 JSON입니다. Secret이 없는 fresh clone은 `readiness`가 `ready`,
`clone_smoke_ready`가 `true`, `smoke_summary.fail`이 `0`일 때 준비된 상태로
볼 수 있습니다. `support_context` 객체는 issue에 붙여도 안전한 진단 요약입니다.
설치된 PRISM-RTL version, Python/platform 요약, `uv`/`git` availability, 현재
git commit/status를 기록하지만 workspace path, home directory, API key, endpoint
URL은 출력하지 않습니다. `--output`을 사용하면 stdout JSON은 유지하면서 같은
공유용 JSON을 `doctor.json` 파일로 저장할 수 있습니다. Required-path check는 package metadata, `LICENSE`, examples,
benchmark manifests, public CI recipe를 포함합니다. `doctor --run-smoke`는 가장
짧은 fake-provider harness run을 실행하고, 생성된 run audit, quickstart
`fir_16tap` fake flow와 그 run audit, smoke benchmark audit, `bench fetch --dry-run`
checkout preview, `professor_seed` import, CHStone smoke manifest import를 차례로
확인합니다. 실행된 smoke check 중 하나라도
실패하면 `readiness`는 `smoke_failed`가 되고 command는 nonzero로 종료됩니다.
`no_secret_smoke_commands` 필드는 API key, external benchmark checkout,
commercial EDA license, local model endpoint, vendored external benchmark source
없이 fresh clone에서 동작해야 하는 명령 목록입니다. 또한 model hint와 fake
provider dry-call check, `providers`, `tools`, `bench`, `memory`, `evolve`의
scoped command-group help를 포함해 provider routing과 nested CLI entry point가
계속 discoverable하도록 고정하고, task-manifest inspection과 `audit --help`도
포함해 example schema loading 및 artifact-audit surface를 확인합니다. 다만 local
`uv` cache가 비어
있으면 dependency installation 과정에서 Python package를 다운로드할 수 있습니다.
이 검사는 fake evidence만 사용합니다. 즉 clone 사용성과 artifact integrity를
증명하지만 hardware correctness나 paper claim 증거는 아닙니다.
`research_claim_readiness` 객체는 이 경계를 별도로 고정합니다. non-fake
provider 설정 여부, `professor_seed` benchmark manifest 존재 여부,
commercial backend evidence를 위한 `PRISM_SYNTH_TARGET_LIBRARY` 설정 여부,
tracked `.github/workflows/ci.yml` 존재 여부를 보고합니다. 또한 direct/raw
baseline, generic-agent baseline track, 그리고 `claim_readiness.paper_claimable`
값이 `true`인 audited benchmark matrix처럼 아직 필요한 paper evidence를 나열하되,
secret, local endpoint URL, commercial library path는 출력하지 않습니다.
`no_secret_quality_commands` 필드는 `docs/ci/github-actions.yml`이 반영하는 전체
local quality/package-install gate 목록이며, built wheel console-script smoke까지
포함합니다.

## Provider

OpenAI, Anthropic, local OpenAI-compatible endpoint를 같은 provider contract 뒤에서 사용합니다.
모델 이름은 코드에 고정하지 않고 환경 변수나 CLI 인자로 지정합니다. Canonical provider
이름은 `openai`, `anthropic`, `local`, `fake`이며 CLI와 `PRISM_DEFAULT_PROVIDER`는
`chatgpt`, `claude`, `local-llm` 같은 alias도 입력으로 받습니다.

첫 실험 비교축은 Codex, Claude Code, PRISM+OpenAI, PRISM+Anthropic으로 둡니다.
local OpenAI-compatible endpoint는 확장점으로 유지하지만, 첫 실험 준비에는 요구하지
않습니다. Benchmark run은 Codex와 Claude Code generic coding-agent baseline slot을
항상 matrix에 남깁니다. 실제 외부 CLI 실행은 `PRISM_CODEX_BASELINE_COMMAND`,
`PRISM_CLAUDE_CODE_BASELINE_COMMAND` 또는 `prism bench run`의
`--codex-baseline-command`, `--claude-code-baseline-command`로 설정합니다. Command
template은 `{task_path}`, `{run_dir}`, `{prompt_path}`, `{output_dir}`, `{top_module}`
placeholder를 사용할 수 있습니다.

```bash
export OPENAI_API_KEY=...
uv run prism run examples/fir_16tap/task.yaml --provider chatgpt --model "$PRISM_OPENAI_MODEL"
```

TeamLeader는 structured model call 전마다 routing decision을 기록합니다. CLI role
override는 그 decision에 적용되는 constraint로 취급되며, 역할별로 다른 provider/model을
지정할 수 있습니다.

```bash
uv run prism run examples/gcd/task.yaml \
  --provider chatgpt \
  --model "$PRISM_OPENAI_MODEL" \
  --role-provider microarchitecture_planner=claude \
  --role-model microarchitecture_planner="$PRISM_ANTHROPIC_MODEL"
```

같은 override는 `PRISM_ROLE_PROVIDERS`, `PRISM_ROLE_MODELS`에 comma-separated
`role=value` 형식으로 넣을 수도 있습니다.

모델 호출 없이 provider 설정 readiness를 먼저 확인할 수 있습니다.

```bash
uv run prism providers doctor
uv run prism providers doctor --provider openai
```

Doctor report는 설정된/누락된 환경 변수 이름과 boolean만 출력하며 API key 값이나 local
endpoint URL은 출력하지 않습니다. Readiness가 준비된 뒤 실제 provider contract를 최소
호출로 확인하려면 다음을 실행합니다.

```bash
uv run prism dry-call --provider openai --model gpt-5.5
uv run prism dry-call --provider anthropic
```

API 키나 secret 값은 telemetry에 기록하지 않습니다. 각 run은 `usage_summary.json`도
남기며 runtime, model-call 수, input/output token, provider가 제공하는 cached/cache
write/cache read token, reasoning token, 그리고 `--price-table` 또는
`PRISM_PRICE_TABLE`로 가격표를 지정한 경우 추정 API cost를 기록합니다. 완료된 PRISM
run은 `run_package_manifest.json`도 남기며 run IR snapshot, report, telemetry, usage
summary, RTL, testbench, script, evidence-linked artifact의 hash를 기록해 나중에
replay/audit 경계로 사용할 수 있게 합니다.

## Tool Flow

- `fake`: 항상 실행 가능한 harness plumbing 검증용 flow이며 hardware correctness 또는 paper claim 증거로 쓰지 않습니다.
- `commercial`: `vcs`가 있으면 Synopsys VCS compile과 생성된 simulation binary 실행을 기록합니다. Design Compiler, Formality, PrimeTime script를 생성하며, `PRISM_SYNTH_TARGET_LIBRARY` 또는 `--synthesis-target-library`가 설정되어 있으면 `dc_shell` synthesis를 실행합니다. Formality/PrimeTime은 synthesized netlist가 생긴 뒤 실행하고, prerequisite이 없으면 script hash와 함께 skipped evidence로 남깁니다. DC/PT report가 있으면 파일 해시와 함께 total cell area, worst slack, timing pass/fail 같은 선별 메트릭도 evidence에 기록합니다.
- `open`: Verilator, Icarus, `vvp`, Yosys가 있을 때 lint/compile/golden simulation/synthesis gate를 실행하고, 없는 도구는 skipped evidence로 기록합니다.

`prism run`과 `prism bench run`에서는 `--timeout-seconds N`으로 외부 tool invocation 제한 시간을 지정할 수 있습니다.
Commercial synthesis, timing, memory generation readiness 입력은 환경 변수나 CLI 인자로 지정할 수 있습니다.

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

`tools doctor --commercial`은 tool binary availability와 함께 `PRISM_SYNTH_TARGET_LIBRARY`
누락, Formality/PrimeTime이 요구하는 prior `dc_shell` synthesized netlist 같은 readiness
blocker를 함께 보고합니다. Memory compiler command는 foundry/license-server 세부 정보를
포함할 수 있으므로 command text 대신 configured 여부만 보고합니다.
`tools doctor --open`은 가벼운 version probe를 실행해서 `PATH`에서 발견된 tool이라도
runtime 환경이 깨져 있으면 `unusable_tool`로 보고합니다.
`tools doctor` 출력은 issue나 artifact bundle에 공유할 수 있게 availability,
readiness, probe excerpt, `tool_path_sha256` fingerprint를 보여주되 raw binary path나
synthesis library path는 출력하지 않습니다.
DC, Formality, PrimeTime backend report가 pass를 증명하면 해당 gate의 evidence는
paper-claimable로 기록합니다. Formality failed report 또는 PrimeTime negative worst
slack은 tool process가 0으로 종료되어도 failing evidence로 기록합니다.
Skipped evidence는 readiness telemetry이지 verification success가 아닙니다. license,
binary, target library가 없어 모든 configured tool gate가 skipped이면 candidate/run
verdict는 `fail`, evidence confidence는 `none`입니다.

## Benchmark

외부 benchmark repository는 `benchmarks/external/` 아래에 clone하며 이 경로는 Git에서
무시합니다. `benchmarks/manifests/chstone_smoke.yaml`은 CHStone SHA 한 case짜리
external smoke manifest입니다. Fresh clone에서는 pending checkout metadata로 안전하게
import되고, `bench fetch`가 `benchmarks/external/chstone`을 채운 뒤에는 selected source
hash를 기록하는 ready external case가 됩니다.
Dry-run fetch는 `prism doctor --run-smoke`와 no-secret CI recipe에 포함되어 fresh
clone이 network checkout 전에 source URL, locked revision, selected path, ignored
checkout destination을 먼저 검증합니다.

```bash
uv run prism bench import benchmarks/manifests/chstone_smoke.yaml
uv run prism bench split benchmarks/manifests/chstone_smoke.yaml
```

benchmark run은 `success_matrix.json`, `report.md`, `report.html`을 생성합니다.
사람이 읽는 report는 case별 direct-baseline, generic-agent baseline, PRISM run
report 경로와 outcome별 evidence confidence를 함께 보여줍니다. 가능한 경우 report
path는 benchmark run directory 기준 relative path로 렌더링되므로 run directory를
archive하거나 다른 위치로 copy한 뒤에도 machine-readable matrix와 inspect 가능한
artifact를 바로 연결할 수 있습니다.
Matrix에 연결된 각 PRISM run의 `run_package_manifest.json`도 `episode.json`,
`state.json`, telemetry, report, evidence artifact와 함께 audit됩니다. 그래서 실제
model key를 고르기 전에도 실험 산출물의 RunPackage 경계가 고정됩니다.
Generic coding-agent baseline은 외부 command baseline입니다. PRISM은 baseline prompt와
output directory를 만들고, 설정된 Codex 또는 Claude Code command를 timeout 안에서
실행한 뒤 command provenance, stdout/stderr, runtime, exit status, local report를
남깁니다. Command가 설정되지 않은 baseline은 `not_attempted`로 남겨 첫 비교축이
조용히 빠지지 않게 합니다.
Claim-readiness summary는 weak, fake-only, skipped, simulation-only evidence가
paper-claimable synthesis/equivalence/timing/PPA proof로 오해되지 않게 합니다.
Matrix가 paper-claimable이 되려면 모든 attempted PRISM row가 `synth` 이상의
backend gate에서 paper-claimable evidence를 가져야 하고 direct/raw baseline도
non-fake provider로 attempted 상태여야 하며, 필요한 Codex와 Claude Code
generic-agent baseline도 attempted 상태여야 합니다.

## 아키텍처 메모

Agent는 accepted run state를 직접 바꾸지 않습니다. 실패한 gate는 `FailureCardIR`로 정규화되고, 후보 verdict가 확정되기 전에 `max_repairs` 한도 안에서 bounded repair attempt가 기록됩니다.
Tool evidence는 command, redacted environment, `contract_hash`, `tool_config_hash`,
redacted `environment_fingerprint`, artifact hash, verdict, metric, log digest를
함께 저장하므로 같은 계약, 입력, tool 설정에서 나온 결과인지 나중에 비교할 수
있습니다. `prism audit`은 필수 replay metadata가 빠진 archived evidence나
environment fingerprint 안에 raw tool path가 들어간 evidence를 거부합니다.
또한 PEV loop는 non-replayable tool evidence를 accepted run state에 커밋하기
전에 거부합니다.

## 검증 명령

`docs/ci/github-actions.yml`에는 secret이 필요 없는 GitHub Actions workflow recipe가
있습니다. 이 recipe는 public local quality gate를 그대로 반영하며 model API key,
local endpoint, commercial EDA tool, 외부 benchmark checkout을 요구하지 않습니다.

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

공개 문서와 예제는 fresh clone 사용자가 이해하고 실행할 수 있는 수준으로 유지합니다. private 계획, raw run tree, EDA 로그, secret, 외부 benchmark checkout은 Git에 넣지 않습니다.
