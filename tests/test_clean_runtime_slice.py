from __future__ import annotations

from pathlib import Path

from prism_rtl.ir.agent_call import PromptBlockIR
from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.stages import AgentMode, AgentRole, RunStage
from prism_rtl.ir.tool import ToolConcurrency, ToolSideEffect, ToolSpecIR
from prism_rtl.providers.fake import FakeProviderAdapter
from prism_rtl.runtime.context import ContextBuilder
from prism_rtl.runtime.runboard_store import RunBoardStore


def test_context_builder_keeps_stable_prefix_and_dynamic_suffix_separate() -> None:
    runboard = RunBoardIR(run_id="run-1")
    stable = [
        PromptBlockIR(
            block_id="identity",
            kind="identity",
            content="PRISM-RTL",
            stable=True,
        )
    ]
    dynamic = [
        PromptBlockIR(
            block_id="work-order",
            kind="work_order",
            content='{"objective":"inspect"}',
            stable=False,
        )
    ]
    tools = [
        ToolSpecIR(
            name="run_shell",
            description="Run a noninteractive shell command.",
            input_schema={"type": "object", "properties": {"cmd": {"type": "string"}}},
            side_effects=[ToolSideEffect.SHELL],
            concurrency=ToolConcurrency.EXCLUSIVE,
            requires_permission=True,
        ),
        ToolSpecIR(
            name="read_file",
            description="Read a file.",
            input_schema={"type": "object", "properties": {"path": {"type": "string"}}},
            side_effects=[ToolSideEffect.READ],
            concurrency=ToolConcurrency.PARALLEL_SAFE,
            read_only=True,
        ),
    ]

    call = ContextBuilder().build_agent_call(
        call_id="call-1",
        runboard=runboard,
        role=AgentRole.TEAM_LEADER,
        mode=AgentMode.PLAN,
        provider="openai",
        model="gpt-5.5",
        output_schema="WorkOrderIR",
        stable_blocks=stable,
        dynamic_blocks=dynamic,
        tools=tools,
    )

    assert call.prompt_cache_key is not None
    assert [block.block_id for block in call.stable_prefix] == [
        "profile",
        "identity",
        "tool:read_file",
        "tool:run_shell",
    ]
    assert [block.block_id for block in call.dynamic_suffix] == ["work-order"]
    assert [slice_.kind for slice_ in call.context_slices] == [
        "stable_prefix",
        "dynamic_suffix",
        "tool_catalog",
        "runboard",
    ]
    assert call.cache_plan is not None
    assert call.cache_plan.stable_slice_id == call.context_slices[0].slice_id
    assert call.cache_plan.prompt_cache_key == call.prompt_cache_key
    metadata = call.provider_request_metadata()
    assert metadata["stable_prefix_hash"] == call.stable_prefix_hash
    assert metadata["stable_context_slice_id"] == call.context_slices[0].slice_id
    assert metadata["dynamic_context_slice_id"] == call.context_slices[1].slice_id
    assert call.context_slices[2].metadata["tool_count"] == "2"


def test_runboard_persists_agent_calls_and_tool_results(tmp_path: Path) -> None:
    runboard = RunBoardIR(run_id="run-2")
    runboard.advance(RunStage.RUNBOARD_INITIALIZED, "created clean runtime board")

    call = ContextBuilder().build_agent_call(
        call_id="call-1",
        runboard=runboard,
        role=AgentRole.TEAM_LEADER,
        mode=AgentMode.INQUIRY,
        provider="fake",
        model="deterministic",
        output_schema="RunBoardIR",
        stable_blocks=[],
        dynamic_blocks=[],
        tools=[],
    )
    runboard.record_agent_call(call)
    response = FakeProviderAdapter().create_response(call)

    store = RunBoardStore(tmp_path)
    saved = store.save(runboard)
    loaded = store.load("run-2")

    assert saved.name == "runboard.json"
    assert loaded.current_stage == RunStage.RUNBOARD_INITIALIZED
    assert loaded.agent_calls[0].call_id == "call-1"
    assert response.response_id == "fake-response:call-1"
    assert loaded.state_hash == runboard.state_hash
