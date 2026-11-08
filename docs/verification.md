# Verification log

> **Historical (2026-11-03/04).** Later verification results are recorded in [development-log.md](development-log.md),
> [evaluation.md](evaluation.md) and [technology-benchmark.md](technology-benchmark.md).

**Environment:**
* macOS 26.6.2 (arm64, 18 GB RAM), Python 3.12.15, uv 0.12.23;
* veraPDF 1.30.0 (profiles ua1, ua2, wt1a, wt1r, plus PDF/A);
* Tesseract 5.5.3 (`eng` only);
* no AI API keys, no Ollama, no Docker.

Run on 2026-11-03/04.

## 1. Clean-state run of every README command

`rm -rf .venv var out && ./scripts/verify_readme.sh out/verify.log`. Exit
codes:

```
0  uv sync
0  uv run pdfa11y fixtures
0  uv run pdfa11y capabilities
0  uv run pdfa11y pipelines list
0  uv run pdfa11y process fixtures/pilot/report_figure.pdf -p auto --gt-manifest fixtures/manifest.json -o out/report
0  uv run pdfa11y inspect out/report/remediated.pdf
0  uv run pdfa11y fix fixtures/pilot/german.pdf -o out/fix
0  uv run pdfa11y evaluate fixtures/pilot/german.pdf
0  uv run pdfa11y ir show out/report/ir.json
0  uv run pdfa11y ir set out/report/ir.json e34 --alt "Bar chart: remediated documents per quarter" -o out/edited.json
0  uv run pdfa11y rerun run-680776843933 --from-stage enrich --ir out/edited.json -o out/report_edited
0  uv run pdfa11y inspect out/report_edited/remediated.pdf
0  uv run pdfa11y batch fixtures/pilot -p auto --concurrency 3
0  uv run pdfa11y compare fixtures/eval/paper.pdf --pipelines baseline,auto,hybrid,image_first -o out/compare
0  uv run pdfa11y experiment run experiments/heldout.yaml -o out/experiments/heldout
0  uv run pdfa11y experiment run experiments/pilot.yaml -o out/experiments/pilot
0  curl -s -f localhost:8766/health
0  curl -s -f -X POST localhost:8766/jobs/remediate -F file=@fixtures/pilot/report_figure.pdf -F pipeline=auto
   (API run status: succeeded)
0  curl -s -f -o out/api_remediated.pdf localhost:8766/runs/<run>/artifacts/output_pdf
0  curl -s -f -o out/api_ir.json        localhost:8766/runs/<run>/artifacts/ir
0  curl -s -f -o out/api_report.json    localhost:8766/runs/<run>/report
0  uv run pytest -q        -> 39 passed
```

The fixture PDFs are regenerated deterministically in content. Their bytes
differ between generations because reportlab embeds creation timestamps.

## 2. One document end to end (`report_figure.pdf`, auto → baseline)

```
route: baseline via R4.default_deterministic - born-digital document without complexity triggers
[ok] parse      pikepdf_parser         2 pages, PDF 1.4, tagged=False, category=born_digital
[skipped] text_recovery tesseract_ocr  condition 'needs_ocr' false
[ok] layout     pdfminer_grounded      687 spans, 70 lines, 5 graphics
[ok] structure  rule_based             Artifact=8 Caption=1 Div=1 Figure=1 H1=1 H2=3 H3=2 L=2 LI=6 Lbl=6 LBody=6 Link=1 P=8 Sect=6
[ok] enrich     rule_semantics         lang=en (detected), title from first H1, alt_from_caption=1
[ok] write      pikepdf_struct_writer  mode=rebuild, struct_elems=45, mcids=30
[ok] write      conformance_gate       PDF/UA-1 identification ADDED: veraPDF 1.30.0 ua1: 0 failed rules
[ok] validate   structural_checks      15 checks, 0 failed
[ok] validate   verapdf                profile=ua1 compliant=True failed_rules=0
[ok] validate   ground_truth           5 GT checks, 0 failed
requirements: pass=20 fail=0 n/a=3
```

The resulting structure tree is in `examples/report/structure_tree.txt`. It is
produced by `pdfa11y inspect`, which re-extracts the text behind every MCID
from the output content streams:
* `H1 'Accessible Reporting Guidelines'`;
* nested `Sect`/`H2`/`H3`;
* `P` containing a `Link` (MCID + OBJR);
* two `L` lists with `Lbl`/`LBody`;
* `Div[Figure(/Alt, BBox), Caption]`;
* running header, footer and logos as `/Artifact` (Pagination).

**IR modification reflected in the PDF.** After `ir set … --alt "Bar chart:
…"` and `rerun --from-stage enrich`, `inspect` shows `Figure Alt='Bar chart:
remediated documents per quarter'`. The rerun executed only write and validate
(`rerun.from_snapshot` decision) and still passes veraPDF. The same check is
automated in `tests/test_tagging.py::test_changed_semantics_visible_in_pdf`,
which also changes a P into an H4, and `tests/test_api.py`, which does the same
via `POST /runs/{id}/rerun`.

## 3. Pilot batch (auto) — process-isolated workers

| File | Route | Req. pass/fail | veraPDF failed rules | PDF/UA-1 id added |
|---|---|---|---|---|
| german.pdf | baseline (R4) | 16/0 | 0 | yes |
| nonembedded_fonts.pdf | baseline (R4) | 16/3 | 2 (7.21.4.1 fonts not embedded; 5-1 identification) | **no** |
| report_figure.pdf | baseline (R4) | 19/0 | 0 | yes |
| rotated_form.pdf | baseline (R4) | 16/0 | 0 | yes |
| scanned.pdf | baseline (R3, OCR) | 16/0 | 0 | yes |
| table.pdf | baseline (R2b: fallback from hybrid) | 17/0 | 0 | yes |
| tagged_broken.pdf | baseline (R2b; existing tree rejected: dangling MCID, no ParentTree) | 16/0 | 0 | yes |
| tagged_partial.pdf | **preserve (R1)**: 7 roles upgraded, caption alt, logos/pagination → artifacts, link tagged | 18/0 | 0 | yes (status `partial`: optional VLM step unavailable) |
| two_column.pdf | baseline (R2b) | 16/0 | 0 | yes |

## 4. Held-out evaluation split (repeats = 2) — `examples/experiments/heldout/`

| Document | baseline | auto (route) | hybrid |
|---|---|---|---|
| memo.pdf | 18/0 req., veraPDF 0, heading F1 1.0, order 1.0 | same (R4) | unavailable |
| paper.pdf (2 columns, figure, table) | 17/1 req., veraPDF 0, **heading F1 0.833, order 0.9** | same (R2b) | unavailable |
| scanned_memo.pdf (300 dpi scan) | 16/0, veraPDF 0 (OCR) | same (R3) | unavailable |
| tagged_memo.pdf | 17/0, veraPDF 0 (rebuild) | 16/0 (R1 preserve) | unavailable |

* Deterministic runs are identical across repeats.
* The second repeat reused cached parse/OCR/layout stages (`cache_hits` 2–3).
* paper.pdf's remaining failure and the heading F1 below 1 are **not tuned
  away**, because this split is held out.
* These are 4 synthetic documents. They indicate behaviour, not general
  performance.

## 5. Real-world robustness: arXiv 1706.03762 (15 pages, LaTeX)

The file is downloaded to `fixtures/external/` (git-ignored) and processed with
`auto` → baseline (R2b) in about 12 s:
* 7,441 spans, 527 MCIDs, 116 glyph-level `TJ` splits, 113 links tagged;
* tree integrity (S03) pass, all content tagged or artifact (S04) pass;
* veraPDF ua1: 4 failed rules:
  * 7.3-1: one uncaptioned figure without alt text, which needs a VLM;
  * 7.21.4.1 and 7.21.7: one non-embedded or unmapped font in the source,
    which is not repairable;
  * 5-1: identification withheld accordingly.
* 5 Form-XObject text operators shared by several elements (attention
  visualisations) were assigned to the majority owner and reported.

## 6. Test suite (39 tests, about 75 s)

`uv run pytest -q` passes 39 tests. They cover:

* **IR:** round trip, all validation rules, migration.
* **Grounding:** operator ↔ glyph text.
* **Writer:**
  * a `TJ` split gives **pixel-identical rendering** and the correct MCID text;
  * marked-content nesting stays balanced;
  * StructTreeRoot and ParentTree are consistent;
  * heading text is grounded;
  * visual and text preservation over all pages (pixel equality);
  * an IR alt-text/role change is reflected in the PDF.
* **Pipelines:**
  * YAML validation errors;
  * hybrid and image_first are `unavailable` without providers (with no
    hidden baseline run);
  * auto routing (preserve, rebuild of a broken tree, R2b fallback, R4);
  * two strategies give distinguishable adapters and metrics;
  * OCR text is tagged;
  * veraPDF evidence gate;
  * a missing validator is reported as `not_run`;
  * invalid inputs are rejected;
  * cache labelling;
  * batch and compare;
  * metadata-only fixing.
* **GenAI** (real `anthropic` SDK against a scripted test-only HTTP stand-in):
  * consent required for external AI;
  * hybrid refinement:
    * a hallucinated ID is ignored;
    * a non-permutation reading order is rejected;
    * a grounded role change is written;
  * VLM alt text written to `/Alt`;
  * no document text in the ledger;
  * the separate evaluator model is used, with structured output and refusal
    fallback in the request;
  * image-first: an invented region is rejected;
  * refusal handling.
* **API:** upload → 202 → worker → download PDF/IR/report → rerun with edits;
  compare, evaluate, validate; 404/422 paths.

## Not verified here

* No live GenAI calls: no key or local model is available. All hybrid,
  image-first and semantic-evaluation code paths are verified only against the
  scripted stand-in, so there are no real AI quality numbers yet.
* Docker images were not built (no Docker).
* PostgreSQL was not exercised.
