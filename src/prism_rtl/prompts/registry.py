from __future__ import annotations

from prism_rtl.config import ProviderName
from prism_rtl.llm.prompt_profiles import PromptProfileIR, profile_for


def get_prompt_profile(provider: ProviderName, role: str) -> PromptProfileIR:
    return profile_for(provider, role)
