from __future__ import annotations

from prism_rtl.ir.agent_call import AgentCallIR
from prism_rtl.providers.base import ProviderRequestIR, ProviderResponseIR
from prism_rtl.providers.rendering import render_dynamic_suffix, render_stable_prefix


class FakeProviderAdapter:
    provider_name = "fake"

    def __init__(self, message: str = "fake provider response") -> None:
        self.message = message

    def build_request(self, call: AgentCallIR) -> ProviderRequestIR:
        return ProviderRequestIR(
            provider=self.provider_name,
            model=call.model,
            endpoint="in-process",
            body={
                "stable_prefix": render_stable_prefix(call),
                "dynamic_suffix": render_dynamic_suffix(call),
                "tool_names": call.tool_names,
                "metadata": call.provider_request_metadata(),
            },
            metadata=call.provider_request_metadata(),
        )

    def create_response(self, call: AgentCallIR) -> ProviderResponseIR:
        _ = self.build_request(call)
        return ProviderResponseIR(
            call_id=call.call_id,
            response_id=f"fake-response:{call.call_id}",
            message=self.message,
            cached_input_tokens=0,
        )
