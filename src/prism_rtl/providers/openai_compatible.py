from __future__ import annotations

from prism_rtl.ir.agent_call import AgentCallIR
from prism_rtl.providers.base import ProviderRequestIR, ProviderResponseIR
from prism_rtl.providers.rendering import (
    json_schema_object,
    render_dynamic_suffix,
    render_stable_prefix,
    tool_specs_from_call,
)


class OpenAICompatibleProviderAdapter:
    provider_name = "local"

    def __init__(self, base_url: str = "") -> None:
        self.base_url = base_url.rstrip("/")

    def build_request(self, call: AgentCallIR) -> ProviderRequestIR:
        body: dict[str, object] = {
            "model": call.model,
            "messages": [
                {"role": "system", "content": render_stable_prefix(call)},
                {"role": "user", "content": render_dynamic_suffix(call)},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "metadata": call.provider_request_metadata(),
        }
        tools = [_chat_completion_tool_schema(spec) for spec in tool_specs_from_call(call)]
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        endpoint = f"{self.base_url}/chat/completions" if self.base_url else "/chat/completions"
        return ProviderRequestIR(
            provider=self.provider_name,
            model=call.model,
            endpoint=endpoint,
            body=body,
            metadata=call.provider_request_metadata(),
        )

    def create_response(self, call: AgentCallIR) -> ProviderResponseIR:
        _ = self.build_request(call)
        raise RuntimeError(
            "OpenAI-compatible network execution is not wired in the clean provider adapter yet"
        )


def _chat_completion_tool_schema(spec: dict[str, object]) -> dict[str, object]:
    return {
        "type": "function",
        "function": {
            "name": str(spec.get("name", "")),
            "description": str(spec.get("description", "")),
            "parameters": json_schema_object(spec.get("input_schema")),
        },
    }
