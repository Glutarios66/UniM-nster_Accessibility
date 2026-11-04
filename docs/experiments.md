# Experiments and datasets

## Datasets

`pdfa11y fixtures --out fixtures` regenerates every synthetic document
deterministically (reportlab + Pillow). `fixtures/manifest.json` records the
split and the ground truth for each file: expected headings in reading order,
language, and the number of lists, tables and figures.

| Split | Files | Purpose |
|---|---|---|
| `pilot` | report_figure (headings, figure + caption, lists, link, running header/footer, logo), two_column, table (ruled), german, nonembedded_fonts (problematic), rotated_form (rotated page + Form XObject), scanned (image-only), tagged_partial (independent hand-made tags, poor roles, Figures without Alt), tagged_broken (dangling MCID, no ParentTree) | developing heuristics |
| `eval` | memo, paper (two columns + figure + table, US Letter), scanned_memo (300 dpi), tagged_memo | **held out**: different text, layout and page size; not used for tuning |
| `external` | e.g. `fixtures/external/arxiv_1706.03762.pdf` (download yourself; git-ignored) | robustness on real documents |

Results on these sets are small-sample, synthetic indications. Report them as
such and do not present them as benchmark performance.

## Running an experiment matrix

```bash
uv run pdfa11y experiment run experiments/heldout.yaml -o out/experiments/heldout
```

The spec (`application/experiments.py`):

```yaml
name: heldout
dataset: {manifest: ../fixtures/manifest.json, split: eval}   # or files: [...]
pipelines: [baseline, auto, hybrid]
repeats: 2              # repeats expose variance of non-deterministic (GenAI) runs; results are never overwritten
concurrency: 3
options: {semantic_eval: false}
```

**Outputs:**
* `runs.csv`: one row per document × pipeline × repeat with status, route,
  adapters, requirement counts, veraPDF, ground-truth F1 and order, semantic
  score, experimental score, issues, duration, AI tokens and cost, cache hits.
* `summary.json` / `summary.csv`: means per pipeline and variance across
  repeats.
* `experiment_manifest.json`:
  * the spec, documents and splits;
  * the full pipeline YAML and hashes;
  * code version (package version, source-tree hash, git commit if present);
  * dependency, veraPDF and Tesseract versions, and veraPDF profiles;
  * a pointer to each run's manifest, which holds stage timings, adapter
    versions, decisions, AI models, prompt hashes and the ledger.

Unavailable pipelines (e.g. `hybrid` without a provider) appear as
`unavailable`, not as results.

## Isolating stages

* Reuse cached parse and layout outputs: they are on by default and visible
  per stage as `cache_hit`.
* Rerun from a snapshot with alternative later stages:
  `pdfa11y rerun RUN --from-stage structure --pipeline hybrid`.
* `POST /jobs/compare` runs several pipelines on one document.
