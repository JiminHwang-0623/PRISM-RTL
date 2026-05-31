from __future__ import annotations

from prism_rtl.ir.agent_call import AgentCallIR
from prism_rtl.providers.base import ProviderRequestIR, ProviderResponseIR
from prism_rtl.providers.rendering import (
    json_schema_object,
    render_dynamic_suffix,
    render_stable_prefix,
    tool_specs_from_call,
)


class AnthropicProviderAdapter:
    provider_name = "anthropic"

    def build_request(self, call: AgentCallIR) -> ProviderRequestIR:
        system_block: dict[str, object] = {
            "type": "text",
            "text": render_stable_prefix(call),
        }
        if call.capabilities.supports_cache_control:
            system_block["cache_control"] = {"type": "ephemeral"}
        body: dict[str, object] = {
            "model": call.model,
            "max_tokens": 4096,
            "system": [system_block],
            "messages": [{"role": "user", "content": render_dynamic_suffix(call)}],
            "metadata": call.provider_request_metadata(),
        }
        tools = [_anthropic_tool_schema(spec) for spec in tool_specs_from_call(call)]
        if tools:
            body["tools"] = tools
        return ProviderRequestIR(
            provider=self.provider_name,
            model=call.model,
            endpoint="/v1/messages",
            body=body,
            metadata=call.provider_request_metadata(),
        )

    def create_response(self, call: AgentCallIR) -> ProviderResponseIR:
        _ = self.build_request(call)
        raise RuntimeError(
            "Anthropic network execution is not wired in the clean provider adapter yet"
        )


def _anthropic_tool_schema(spec: dict[str, object]) -> dict[str, object]:
    return {
        "name": str(spec.get("name", "")),
        "description": str(spec.get("description", "")),
        "input_schema": json_schema_object(spec.get("input_schema")),
    }
