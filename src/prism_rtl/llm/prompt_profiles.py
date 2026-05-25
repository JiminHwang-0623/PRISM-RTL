from __future__ import annotations

from prism_rtl.config import ProviderName
from prism_rtl.ir.base import PrismBaseModel


class PromptProfileIR(PrismBaseModel):
    provider: ProviderName
    role: str
    version: str
    system: str
    response_style: str


def profile_for(provider: ProviderName, role: str) -> PromptProfileIR:
    if provider == "anthropic":
        return PromptProfileIR(
            provider=provider,
            role=role,
            version="anthropic-xml-schema-v1",
            system=(
                "<role>PRISM-RTL structured agent</role>\n"
                "<contract>Return only data matching the requested schema. "
                "Preserve hardware constraints, stage boundaries, and evidence "
                "requirements.</contract>"
            ),
            response_style="xml-context-json-schema-output",
        )
    if provider == "local":
        return PromptProfileIR(
            provider=provider,
            role=role,
            version="local-json-repair-v1",
            system=(
                "You are a PRISM-RTL structured agent. Return valid JSON matching the schema. "
                "Use compact fields and do not include prose outside JSON."
            ),
            response_style="json-object-with-validation-retry",
        )
    if provider == "openai":
        return PromptProfileIR(
            provider=provider,
            role=role,
            version="openai-responses-structured-v1",
            system=(
                "You are a PRISM-RTL structured agent. Produce the requested validated object. "
                "Keep reasoning in structured fields and preserve evidence constraints."
            ),
            response_style="responses-api-structured-output",
        )
    return PromptProfileIR(
        provider="fake",
        role=role,
        version="fake-deterministic-v1",
        system="Deterministic PRISM-RTL fake provider.",
        response_style="deterministic",
    )
