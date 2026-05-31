"""Provider adapters for the clean AgentCallIR runtime."""

from prism_rtl.providers.base import ProviderAdapter, ProviderResponseIR
from prism_rtl.providers.fake import FakeProviderAdapter

__all__ = ["FakeProviderAdapter", "ProviderAdapter", "ProviderResponseIR"]
