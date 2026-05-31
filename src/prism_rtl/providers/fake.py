from __future__ import annotations

from prism_rtl.ir.agent_call import AgentCallIR
from prism_rtl.providers.base import ProviderResponseIR


class FakeProviderAdapter:
    provider_name = "fake"

    def __init__(self, message: str = "fake provider response") -> None:
        self.message = message

    def create_response(self, call: AgentCallIR) -> ProviderResponseIR:
        return ProviderResponseIR(
            call_id=call.call_id,
            response_id=f"fake-response:{call.call_id}",
            message=self.message,
            cached_input_tokens=0,
        )
