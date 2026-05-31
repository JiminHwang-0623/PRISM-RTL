from __future__ import annotations

from prism_rtl.ir.agent_call import AgentCallIR
from prism_rtl.providers.base import ProviderRequestIR, ProviderResponseIR
from prism_rtl.providers.rendering import (
    json_schema_object,
    render_dynamic_suffix,
    render_stable_prefix,
    tool_specs_from_call,
)


class OpenAIProviderAdapter:
    provider_name = "openai"

    def build_request(self, call: AgentCallIR) -> ProviderRequestIR:
        body: dict[str, object] = {
            "model": call.model,
            "input": [
                {"role": "system", "content": render_stable_prefix(call)},
                {"role": "user", "content": render_dynamic_suffix(call)},
            ],
            "metadata": call.provider_request_metadata(),
        }
        if call.prompt_cache_key is not None:
            body["prompt_cache_key"] = call.prompt_cache_key
        if call.previous_response_id is not None:
            body["previous_response_id"] = call.previous_response_id
        tools = [_openai_tool_schema(spec) for spec in tool_specs_from_call(call)]
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        return ProviderRequestIR(
            provider=self.provider_name,
            model=call.model,
            endpoint="/v1/responses",
            body=body,
            metadata=call.provider_request_metadata(),
        )

    def create_response(self, call: AgentCallIR) -> ProviderResponseIR:
        _ = self.build_request(call)
        raise RuntimeError(
            "OpenAI network execution is not wired in the clean provider adapter yet"
        )


def _openai_tool_schema(spec: dict[str, object]) -> dict[str, object]:
    return {
        "type": "function",
        "name": str(spec.get("name", "")),
        "description": str(spec.get("description", "")),
        "parameters": json_schema_object(spec.get("input_schema")),
    }
