# Benchmarks

PRISM-RTL tracks benchmark metadata, manifests, and lockfiles. External repositories are fetched locally under `benchmarks/external/`, which is ignored by Git.

```bash
uv run prism bench fetch benchmarks/sources.yaml --dest benchmarks/external --dry-run
uv run prism bench run benchmarks/manifests/professor_seed.yaml --limit 3 --dry-run
uv run prism bench report runs/<bench_run_id>
```

Each benchmark run writes a `success_matrix.json` and `report.md` under `runs/<bench_run_id>/`. Do not commit cloned benchmark repositories, proprietary tool outputs, raw waveforms, or large generated run trees. Commit only metadata, task manifests, summarized evidence, and reproducible instructions.
