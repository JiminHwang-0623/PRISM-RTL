from __future__ import annotations

from pydantic import Field

from prism_rtl.config import ProviderName
from prism_rtl.ir.base import PrismBaseModel

OPENAI_DOC_REFS = [
    "https://developers.openai.com/api/docs/guides/latest-model#using-reasoning-models",
    "https://developers.openai.com/api/docs/guides/prompt-caching",
    "https://developers.openai.com/api/docs/guides/tools",
    "https://developers.openai.com/api/docs/guides/tools-tool-search",
    "https://developers.openai.com/api/docs/guides/conversation-state",
]
ANTHROPIC_DOC_REFS = [
    "https://platform.claude.com/docs/en/api/messages",
    "https://platform.claude.com/docs/en/build-with-claude/prompt-caching",
    "https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview",
]


class PromptProfileIR(PrismBaseModel):
    provider: ProviderName
    role: str
    version: str
    system: str
    response_style: str
    context_layout: list[str] = Field(default_factory=list)
    tool_policy: list[str] = Field(default_factory=list)
    state_policy: list[str] = Field(default_factory=list)
    cache_policy: str = ""
    structured_output_policy: str = ""
    official_doc_refs: list[str] = Field(default_factory=list)

    def metadata(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "role": self.role,
            "version": self.version,
            "response_style": self.response_style,
            "context_layout": self.context_layout,
            "tool_policy": self.tool_policy,
            "state_policy": self.state_policy,
            "cache_policy": self.cache_policy,
            "structured_output_policy": self.structured_output_policy,
            "official_doc_refs": self.official_doc_refs,
        }


def profile_for(provider: ProviderName, role: str) -> PromptProfileIR:
    if provider == "anthropic":
        return _anthropic_profile(role)
    if provider == "local":
        return _local_profile(role)
    if provider == "openai":
        return _openai_profile(role)
    return PromptProfileIR(
        provider="fake",
        role=role,
        version="fake-deterministic-v2",
        system=_system_prompt(role, provider_notes=_fake_notes()),
        response_style="deterministic-schema-fixture",
        context_layout=["profile", "role_contract", "schema", "payload"],
        tool_policy=["No real tools are exposed by the fake structured provider."],
        state_policy=["Return the preloaded fixture object for deterministic tests."],
        cache_policy="No provider cache; stable hashes are still recorded for audit.",
        structured_output_policy="Fixture object is validated by the requested Pydantic schema.",
    )


def _openai_profile(role: str) -> PromptProfileIR:
    return PromptProfileIR(
        provider="openai",
        role=role,
        version="openai-responses-stage-agent-v2",
        system=_system_prompt(role, provider_notes=_openai_notes()),
        response_style="responses-api-structured-output",
        context_layout=[
            "stable product/role/provider policy first",
            "stable tool namespace and schema descriptions next",
            "dynamic RunBoard slice, work order, evidence, and user payload last",
        ],
        tool_policy=[
            "Expose deterministic function tools with descriptions carrying side effects, "
            "retry safety, and expected inputs.",
            "Prefer tool_search or role-scoped tool subsets when the catalog is large.",
            "Keep EDA execution generic; domain value comes from evidence normalization.",
        ],
        state_policy=[
            "Use previous_response_id for stateful Responses API turns when available.",
            "For stateless runs, preserve IDs, artifacts, assumptions, tool outcomes, and next "
            "actions in the dynamic RunBoard slice.",
        ],
        cache_policy=(
            "Keep stable content at the beginning, use prompt_cache_key consistently, and "
            "record cached token telemetry when the provider reports it."
        ),
        structured_output_policy=(
            "Use provider structured outputs for schema validation instead of restating the "
            "full JSON schema in natural language."
        ),
        official_doc_refs=OPENAI_DOC_REFS,
    )


def _anthropic_profile(role: str) -> PromptProfileIR:
    return PromptProfileIR(
        provider="anthropic",
        role=role,
        version="anthropic-messages-stage-agent-v2",
        system=_system_prompt(role, provider_notes=_anthropic_notes()),
        response_style="messages-api-cache-aware-schema-output",
        context_layout=[
            "tools first",
            "stable system blocks second",
            "dynamic messages with RunBoard, work order, evidence, and payload last",
        ],
        tool_policy=[
            "Define client tools with input_schema and execute them only in the PRISM runtime.",
            "Use strict tool schemas where the provider and selected model support them.",
            "Treat tool_result content as an observation that still needs RunBoard validation.",
        ],
        state_policy=[
            "Messages are reconstructed from PRISM state; the RunBoard is the durable source.",
            "Preserve tool_use and tool_result IDs when a future multi-turn Claude loop is wired.",
        ],
        cache_policy=(
            "Place reusable tool and system content before messages and add cache_control to "
            "stable blocks when supported."
        ),
        structured_output_policy=(
            "Validate model output in PRISM runtime and retry or repair invalid schema output "
            "outside the prompt."
        ),
        official_doc_refs=ANTHROPIC_DOC_REFS,
    )


def _local_profile(role: str) -> PromptProfileIR:
    return PromptProfileIR(
        provider="local",
        role=role,
        version="local-openai-compatible-json-v2",
        system=_system_prompt(role, provider_notes=_local_notes()),
        response_style="compact-json-with-validation-retry",
        context_layout=[
            "short stable role contract",
            "small role-scoped tool subset",
            "current RunBoard slice and work order",
        ],
        tool_policy=[
            "Expose fewer tools at once and rely on external validation for every result.",
            "Prefer read/search/planning tools before mutation tools on weaker local models.",
        ],
        state_policy=[
            "Do not rely on provider state; reconstruct every turn from PRISM artifacts.",
            "Keep output compact so smaller context windows remain usable.",
        ],
        cache_policy="Best effort only unless the endpoint advertises compatible cache telemetry.",
        structured_output_policy="Return valid JSON only; PRISM validates and retries externally.",
    )


def _system_prompt(role: str, *, provider_notes: list[str]) -> str:
    sections = [
        "PRISM-RTL is Program-to-RTL Reasoning with Intermediate Stage-aware "
        "Microarchitecture planning.",
        f"You are the `{role}` structured agent inside PRISM-RTL.",
        _role_contract(role),
        "The harness owns execution, file mutation, shell commands, tool permissions, "
        "RunBoard transactions, and final acceptance.",
        "Every durable fact must have a typed home: RunBoardIR, WorkOrderIR, "
        "StageAwareMicroarchitecturePlanIR, EdaTrajectoryIR, EvidenceIR, FailureCardIR, "
        "RepairProposalIR, or RunPackageManifestIR.",
        "Preserve artifact IDs, hashes, assumptions, stage names, EDA evidence, and failure IDs "
        "exactly when they are present.",
        "Return only data that matches the requested schema. Put reasoning in schema fields, not "
        "free-form prose.",
        *provider_notes,
    ]
    return "\n".join(f"- {section}" for section in sections)


def _role_contract(role: str) -> str:
    if role == "team_leader":
        return (
            "Own stage transitions, dynamic role assignment, work-order creation, dispatch "
            "decisions, repair/replan decisions, and done criteria; never bypass typed tools "
            "or mutate artifacts directly."
        )
    if role == "program_analyzer":
        return (
            "Extract behavioral facts, loops, dataflow, source hashes, golden commands, and "
            "ambiguities from the executable reference program."
        )
    if role == "contract_resolver":
        return (
            "Resolve compact hardware intent into explicit clock, reset, interface, memory, "
            "latency, throughput, and evidence assumptions."
        )
    if role == "microarchitecture_planner":
        return (
            "Produce stage-aware microarchitecture candidates before RTL exists: state, "
            "schedule, memory binding, hazards, protocols, PPA hypotheses, and verification "
            "obligations."
        )
    if role == "rtl_generator":
        return "Generate RTL that faithfully implements the accepted typed microarchitecture plan."
    if role == "verification_planner":
        return (
            "Create executable testbench, assertions, golden comparison, and EDA check plans "
            "from the program, contract, and accepted plan."
        )
    if role == "eda_driver":
        return (
            "Invoke generic shell/task tools under policy and record replayable EDA trajectories; "
            "do not hide vendor-tool details in prose."
        )
    if role == "eda_triage":
        return (
            "Normalize EDA logs and reports into evidence, warnings, metrics, verdicts, and "
            "stage-routing hints."
        )
    if role == "repair_agent":
        return (
            "Propose bounded repairs tied to FailureCardIR evidence and the blamed stage rather "
            "than patching symptoms blindly."
        )
    if role == "package_reviewer":
        return (
            "Review RunPackage completeness, reproducibility, artifact hashes, public hygiene, "
            "and claim readiness."
        )
    return "Perform only the bounded work described by the active WorkOrderIR."


def _openai_notes() -> list[str]:
    return [
        "OpenAI profile: stable prefix first, dynamic RunBoard and work order last.",
        "OpenAI profile: use prompt_cache_key and previous_response_id when available.",
        "OpenAI profile: tool-specific instructions belong primarily in tool descriptions.",
    ]


def _anthropic_notes() -> list[str]:
    return [
        "Anthropic profile: keep tools, then system, then messages cache-friendly.",
        "Anthropic profile: use cache_control on stable reusable blocks when available.",
        "Anthropic profile: client tools execute in PRISM; returned tool results are untrusted.",
    ]


def _local_notes() -> list[str]:
    return [
        "Local profile: use compact JSON and smaller role-scoped context.",
        "Local profile: assume weaker tool reliability and validate everything outside the model.",
    ]


def _fake_notes() -> list[str]:
    return ["Fake profile: deterministic fixture responses are used for tests and dry runs."]
