from __future__ import annotations

from prism_rtl.config import RunConfig
from prism_rtl.ir.base import PrismBaseModel
from prism_rtl.llm.router import ProviderRouter


class HealthIR(PrismBaseModel):
    ok: bool
    message: str


def test_fake_provider_returns_validated_schema() -> None:
    expected = HealthIR(ok=True, message="ready")
    router = ProviderRouter(RunConfig(provider="fake", model="deterministic", dry_run=True))

    result = router.call_structured(
        role="health",
        user_payload={"request": "health"},
        schema=HealthIR,
        fake_value=expected,
    )

    assert result.parsed == expected
    assert result.usage.total_tokens == 0
