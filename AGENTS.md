# AGENTS.md

## Project Identity

PRISM-RTL stands for **Program-to-RTL Reasoning with Intermediate Stage-aware Microarchitecture planning**.

This repository is a public, user-facing Python framework for agentic RTL generation and verification. Treat every committed file as something an external user may clone, read, install, and run.

## Public Repository Boundary

- Keep public-facing language clear, reproducible, and user-oriented.
- Do not commit private planning notes, meeting transcripts, graph analysis dumps, scratch files, or terminology that only makes sense to the maintainer.
- Do not rely on `GOAL.md`, research-plan drafts, `Professor.md`, Graphify outputs, local Codex/OpenCode/OpenAgent settings, or other ignored files as public documentation or runtime inputs.
- If a private note contains an idea worth preserving, rewrite it into public product language before adding it to `README.md`, `docs/`, examples, or code comments.
- Default public documentation language is English. Korean mirrors are welcome as separate files, especially `README.ko.md`, but they must not be the only source of setup or usage information.

## Implementation Direction

- Build PRISM-RTL as an end-to-end framework, not a conservative patch set around older ORBIT ideas.
- Optimize for harness engineering: explicit task state, deterministic tool boundaries, inspectable traces, resumable runs, evaluator feedback, and reproducible external-tool execution.
- Center the architecture on program-to-RTL reasoning with intermediate, stage-aware microarchitecture planning.
- Prefer typed Python modules, small interfaces, structured schemas, and auditable artifacts over implicit prompt-only behavior.
- Treat memory or skill graphs as optional research inputs, not as the core framework abstraction unless a concrete implementation need emerges.

## Python Tooling

- Prefer `uv` for dependency management and command execution.
- Target Python 3.11+ unless project constraints require otherwise.
- Use `pyproject.toml` as the source of truth for package metadata, dependencies, linting, formatting, typing, and test configuration.
- Preferred quality commands once the project is scaffolded:
  - `uv run ruff format .`
  - `uv run ruff check .`
  - `uv run mypy src tests`
  - `uv run pytest`
- If these commands are not wired yet, add or update the project configuration instead of inventing parallel tooling.

## Model Providers and Prompting

- Support OpenAI, Anthropic, and local OpenAI-compatible model endpoints as first-class providers.
- Use standard environment variables where possible:
  - `OPENAI_API_KEY`
  - `ANTHROPIC_API_KEY`
  - `PRISM_LOCAL_BASE_URL`
  - `PRISM_LOCAL_MODEL`
- Do not hard-code secrets, personal shell paths, or maintainer-specific model choices.
- Keep provider-specific prompting isolated behind adapter/configuration layers so each model family can follow its official prompting guidance.
- Prefer structured outputs, explicit tool contracts, and validation around model responses.
- When updating prompts for a provider, consult the current official provider guidance before changing system prompts, tool schemas, or reasoning instructions.

## RTL and EDA Tooling

- Treat commercial EDA tool adapters as the primary deployment path.
- Open-source EDA adapters may be supported, but the framework must not require open-source EDA tools to run in a commercial-tool environment.
- Keep tool integrations behind explicit adapter interfaces.
- Provide a dry-run or fake-tool backend for CI, examples, and local smoke tests when external licenses are unavailable.
- Never commit proprietary tool output, license files, vendor secrets, or large generated simulation/synthesis artifacts.

## Tests and Verification

- Add focused tests with every behavior change.
- Prefer deterministic tests that exercise schemas, planning state transitions, provider adapters, tool adapters, and trace persistence.
- For agentic flows, test both successful paths and repair/failure paths.
- Keep external EDA invocation tests opt-in unless they can run through a fake backend in normal CI.
- Do not update snapshots or golden files without checking that the changed behavior is intentional and public-facing.

## Documentation

- `README.md` should explain the framework from an external user's perspective: what it does, installation, quickstart, configuration, and a minimal runnable example.
- `README.ko.md` may mirror the public README in Korean.
- Public docs should describe stable concepts, CLI/API usage, adapters, examples, and extension points.
- Internal plans, research notes, meeting-derived decisions, and local investigation logs belong in ignored files only.

## Git Workflow

- `main` represents the version external users should be able to clone and use.
- Default direct publish target is `main`. When the maintainer asks to push the repository state without requesting a separate review branch, reconcile the work onto `main` and push `main`.
- Create a short-lived feature branch only when doing a concrete goal-directed implementation, larger refactor, or risky investigation that benefits from isolation.
- For agent-driven implementation work, create the feature branch at the start of the goal work, keep commits focused, run the relevant verification, then merge the verified result back into `main` and push `main`.
- Do not push short-lived agent branches as the final public state unless the maintainer explicitly asks for a branch or pull request.
- Use pull requests when external review, CI review, or a public discussion record is useful; otherwise keep the default maintainer workflow centered on a verified `main`.
- Keep commits focused and reviewable.
- Before pushing, check that public files contain no private plans, local paths, API keys, hidden assumptions, or maintainer-only vocabulary.
- Prefer squash merges for feature branches unless preserving a series of meaningful commits is more useful.
- Do not force-push shared branches unless the maintainer explicitly asks.

## Periodic Research Context

- During substantial design or implementation work, periodically inspect the local Graphify outputs for Code-as-Agent-Harness, gstack, OpenCode, and oh-my-openagent when they are available.
- Use those analyses as private context to improve architecture and harness design.
- Do not copy private Graphify wording, local file paths, or maintainer-only notes into public docs or code comments.
- If an insight from those repositories is adopted, express it as a general PRISM-RTL design principle or implementation choice.

## Agent Operating Rules

- Read the local code before editing.
- Keep changes scoped to the current task, but make the framework end-to-end coherent when the task is architectural.
- Prefer existing project conventions once they exist.
- Avoid adding dependencies without a clear framework need.
- Run the relevant quality commands before handing off, or state exactly why they could not be run.
- Preserve user changes and do not revert unrelated files.
