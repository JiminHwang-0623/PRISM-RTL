# Benchmarks

PRISM-RTL tracks benchmark metadata, manifests, and lockfiles. External repositories are fetched locally under `benchmarks/external/`, which is ignored by Git.

```bash
uv run prism bench fetch benchmarks/sources.yaml --dest benchmarks/external --dry-run
uv run prism bench fetch benchmarks/sources.yaml --dest benchmarks/external
uv run prism bench import benchmarks/manifests/professor_seed.yaml
uv run prism bench import benchmarks/manifests/chstone_smoke.yaml
uv run prism bench split benchmarks/manifests/professor_seed.yaml
uv run prism bench run benchmarks/manifests/professor_seed.yaml --limit 3 --dry-run
uv run prism bench run benchmarks/manifests/professor_seed.yaml \
  --split-manifest runs/<split_id>/split_manifest.json --split holdout --dry-run
uv run prism bench report runs/<bench_run_id>
```

`bench fetch` is explicit: keep `--dry-run` for a metadata preview, or omit it to
clone upstream repositories into the ignored checkout root. Existing checkouts
are left untouched unless `--update` is provided, and configured sources are
checked out to the revisions pinned in `benchmarks/lock.yaml` when present. Use
`--write-lock` only when you intend to update the lockfile with newly resolved
commits.

Each benchmark import writes an `import_manifest.json`, `report.md`, and `report.html`
under `runs/<import_id>/`. The import report separates ready local seed tasks from
external cases that still need an ignored upstream checkout or a PRISM task manifest.
When a selected external checkout path exists, import records source file hashes
under case-relative keys and the checkout Git revision while leaving upstream code in
`benchmarks/external/`.
Curated external cases can point at tracked PRISM task manifests under
`benchmarks/tasks/` through the benchmark manifest's `external_tasks` mapping; the
task manifest is public metadata, while the upstream C/C++ source remains local.
`benchmarks/manifests/chstone_smoke.yaml` is a one-case external smoke manifest
for CHStone SHA. In a fresh clone it imports as `pending_checkout`; after
`bench fetch` has populated `benchmarks/external/chstone`, the same manifest
records selected upstream source hashes and becomes runnable through a split
manifest.

Each benchmark split writes a deterministic `split_manifest.json`, `report.md`, and
`report.html` under `runs/<split_id>/`. Use train cases for memory or prompt-evolution
experiments; keep validation and holdout cases frozen for inference-mode evaluation.

Each benchmark run writes a `success_matrix.json`, `report.md`, and `report.html` under
`runs/<bench_run_id>/`. Split-aware runs keep pending external or limit-skipped cases
visible as `not_attempted` rows and record whether the split permits memory writes.
Reports include direct-baseline telemetry, PRISM telemetry, and a claim-readiness
summary so weak or simulation-only evidence is visible before anyone cites a row
as paper-claimable.
Do not commit cloned benchmark repositories, proprietary tool outputs, raw waveforms,
or large generated run trees. Commit only metadata, task manifests, summarized
evidence, and reproducible instructions.
