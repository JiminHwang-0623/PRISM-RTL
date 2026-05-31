from __future__ import annotations

from prism_rtl.ir.agent_call import PromptBlockIR
from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.stages import AgentMode, AgentRole
from prism_rtl.prompts.layout_audit import audit_agent_call_prompt_layout
from prism_rtl.runtime.context import ContextBuilder
from prism_rtl.tools import build_default_registry


def test_prompt_layout_audit_accepts_openai_cache_friendly_agent_call() -> None:
    call = ContextBuilder().build_agent_call(
        call_id="call-openai",
        runboard=RunBoardIR(run_id="run-openai"),
        role=AgentRole.TEAM_LEADER,
        mode=AgentMode.PLAN,
        provider="openai",
        model="gpt-5.5",
        output_schema="WorkOrderIR",
        stable_blocks=[
            PromptBlockIR(
                block_id="identity",
                kind="identity",
                content="PRISM-RTL",
                stable=True,
            )
        ],
        dynamic_blocks=[
            PromptBlockIR(
                block_id="work-order",
                kind="work_order",
                content='{"objective":"plan"}',
                stable=False,
            )
        ],
        tools=build_default_registry().specs(),
    )

    audit = audit_agent_call_prompt_layout(call)

    assert audit.readiness == "ready"
    assert audit.cache_friendly is True
    assert audit.provider_native_order.startswith("OpenAI native order")
    assert any("prompt_cache_key" in item for item in audit.evidence)


def test_prompt_layout_audit_accepts_anthropic_tools_system_messages_order() -> None:
    call = ContextBuilder().build_agent_call(
        call_id="call-anthropic",
        runboard=RunBoardIR(run_id="run-anthropic"),
        role=AgentRole.TEAM_LEADER,
        mode=AgentMode.PLAN,
        provider="anthropic",
        model="claude-opus-4.8",
        output_schema="WorkOrderIR",
        stable_blocks=[],
        dynamic_blocks=[],
        tools=build_default_registry().specs(),
    )

    audit = audit_agent_call_prompt_layout(call)

    assert audit.readiness == "ready"
    assert audit.cache_friendly is True
    assert audit.provider_native_order.startswith("Anthropic native order")
    assert any("cache_control" in item for item in audit.evidence)


def test_prompt_layout_audit_blocks_dynamic_content_in_stable_prefix() -> None:
    call = ContextBuilder().build_agent_call(
        call_id="call-bad",
        runboard=RunBoardIR(run_id="run-bad"),
        role=AgentRole.TEAM_LEADER,
        mode=AgentMode.PLAN,
        provider="openai",
        model="gpt-5.5",
        output_schema="WorkOrderIR",
        stable_blocks=[
            PromptBlockIR(
                block_id="bad-dynamic",
                kind="runboard_slice",
                content='{"failure_ids":["f1"]}',
                stable=False,
            )
        ],
        dynamic_blocks=[],
        tools=[],
    )

    audit = audit_agent_call_prompt_layout(call)

    assert audit.readiness == "blocked"
    assert audit.cache_friendly is False
    assert any("stable_prefix contains dynamic blocks" in blocker for blocker in audit.blockers)
