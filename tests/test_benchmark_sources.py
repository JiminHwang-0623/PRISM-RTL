from __future__ import annotations

import yaml

from prism_rtl.datasets.manifest import BenchmarkSourcesIR


def test_benchmark_sources_manifest_validates() -> None:
    with open("benchmarks/sources.yaml", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)

    manifest = BenchmarkSourcesIR.model_validate(payload)

    assert "machsuite" in manifest.sources
    assert manifest.clone_root == "benchmarks/external"
