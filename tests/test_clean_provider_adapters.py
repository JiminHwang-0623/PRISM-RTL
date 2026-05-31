from __future__ import annotations

from prism_rtl.ir.agent_call import AgentCallIR, ProviderName
from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.ir.stages import AgentMode, AgentRole
from prism_rtl.providers import (
    AnthropicProviderAdapter,
    FakeProviderAdapter,
    OpenAICompatibleProviderAdapter,
    OpenAIProviderAdapter,
)
from prism_rtl.runtime.context import ContextBuilder
from prism_rtl.tools import build_default_registry


def test_openai_adapter_renders_responses_request_with_cache_key_and_tools() -> None:
    call = _sample_call(provider="openai", model="gpt-5.5")

    request = OpenAIProviderAdapter().build_request(call)

    assert request.endpoint == "/v1/responses"
    assert request.body["model"] == "gpt-5.5"
    assert request.body["prompt_cache_key"] == call.prompt_cache_key
    assert request.body["metadata"] == call.provider_request_metadata()
    tools = request.body["tools"]
    assert isinstance(tools, list)
    assert [tool["name"] for tool in tools][:3] == [
        "apply_patch",
        "artifact_register",
        "edit_file",
    ]
    assert tools[0]["type"] == "function"
    assert "input" in request.body


def test_anthropic_adapter_renders_messages_request_with_cache_control() -> None:
    call = _sample_call(provider="anthropic", model="claude-opus-4.8")

    request = AnthropicProviderAdapter().build_request(call)

    assert request.endpoint == "/v1/messages"
    assert request.body["model"] == "claude-opus-4.8"
    system = request.body["system"]
    assert isinstance(system, list)
    assert system[0]["cache_control"] == {"type": "ephemeral"}
    tools = request.body["tools"]
    assert isinstance(tools, list)
    assert tools[0]["input_schema"]["type"] == "object"


def test_local_adapter_renders_openai_compatible_chat_request() -> None:
    call = _sample_call(provider="local", model="qwen-local")

    request = OpenAICompatibleProviderAdapter("http://127.0.0.1:8000/v1").build_request(call)

    assert request.endpoint == "http://127.0.0.1:8000/v1/chat/completions"
    assert request.body["response_format"] == {"type": "json_object"}
    tools = request.body["tools"]
    assert isinstance(tools, list)
    assert tools[0]["type"] == "function"
    assert "function" in tools[0]


def test_fake_adapter_builds_and_returns_deterministic_response() -> None:
    call = _sample_call(provider="fake", model="deterministic")
    adapter = FakeProviderAdapter(message="ready")

    request = adapter.build_request(call)
    response = adapter.create_response(call)

    assert request.endpoint == "in-process"
    assert request.body["tool_names"] == call.tool_names
    assert response.response_id == "fake-response:call-provider"
    assert response.message == "ready"


def _sample_call(*, provider: ProviderName, model: str) -> AgentCallIR:
    runboard = RunBoardIR(run_id="run-provider")
    return ContextBuilder().build_agent_call(
        call_id="call-provider",
        runboard=runboard,
        role=AgentRole.TEAM_LEADER,
        mode=AgentMode.PLAN,
        provider=provider,
        model=model,
        output_schema="WorkOrderIR",
        stable_blocks=[],
        dynamic_blocks=[],
        tools=build_default_registry().specs(),
    )
