# Evaluation

Status: 2026-11-08. This document describes how the framework is evaluated: tools, metrics, datasets, configurations
and where results are recorded. Results are reported only where they come from executed runs. The main quantitative
results are in [technology-benchmark.md](technology-benchmark.md).

## 1. Objectives

1. **Technical validity.** Is the output a well-formed tagged PDF that passes the machine-checkable PDF/UA rules?
2. **Structural and semantic quality.** Do roles, order, headings, alt text and formulas match the document?
3. **Comparison of approaches.** Deterministic, heuristic, learned and GenAI technologies per stage; `baseline` vs
   `hybrid` vs `preserve` vs `auto` (thesis research questions F1–F3, benchmark protocol).
4. **Efficiency.** Runtime, memory, AI cost.
5. **Robustness.** Run success, fallbacks, behaviour on scanned, PDF 2.0, malformed and already tagged input.

The thesis restricts evaluation to automated methods. No manual human evaluation is implemented. pdfeval contains a
template for human reference annotations (`pdfeval/reference/`), but no such annotations exist.

## 2. Evaluation architecture

```mermaid
flowchart LR
    subgraph pdfa11y run
        W["write"] --> V1["structural_checks<br/>S01–S15"]
        W --> V2["verapdf<br/>ua1 / ua2"]
        W --> V3["ground_truth<br/>(fixtures)"]
        V1 & V2 & V3 --> AGG["aggregate →<br/>evaluation_report.json<br/>(internal catalogue)"]
        OUT --> PD["pdfeval, deterministic part<br/>(after every run, D40)<br/>pdfeval_report, T"]
    end
    OUT["output.pdf"] --> PE["pdfeval evaluate with GenAI<br/>(43 requirements, T/S/Q,<br/>integrity vs original)"]
    OUT --> REF["score_reference.py<br/>(role F1, heading F1, order<br/>vs third-party tagged PDF)"]
    OUT --> SP["score_special.py<br/>(OCR F1, formulas vs T9)"]
    W --> OUT
```

There are two evaluators with different purposes:

| | Internal evaluation (pdfa11y) | pdfeval |
|---|---|---|
| Purpose | Feedback inside each run; conformance gate | Independent scoring for the thesis; its deterministic part also runs after every pdfa11y run (D40) |
| Code | `src/pdfa11y/adapters/validation/` | `pdfeval/` (no import of pdfa11y) |
| Catalogue | 23 reconstructed requirements | 43 thesis requirements, 113 rules (catalogue 1.5.0) |
| Methods | S01–S15, veraPDF, ground truth (no GenAI judge since D40) | 59 deterministic rules, 18 veraPDF rules (`*-V1`), 36 semantic rules (0–4), integrity check |
| Output | `evaluation_report.json` | `<name>.report.json` / `.html` with T, S, Q |

The identifier collision between the two catalogues is documented in
[accessibility-requirements.md](accessibility-requirements.md), section 1.

## 3. Methods

### 3.1 Technical validation (deterministic)

| Method | What it checks | Limits |
|---|---|---|
| `structural:pikepdf` (S01–S15) | Re-parsed from scratch, without writer imports: tree, roles, MCID ↔ tree ↔ ParentTree ↔ OBJR, all painted content tagged or artifact (with plausibility of the artifact share), Figure alt, heading hierarchy, lists, tables, annotations, Lang, title, fonts, bookmarks, text availability | Technical, not semantic |
| `verapdf:<profile>` | Official PDF/UA-1, PDF/UA-2 (+ ISO/TS 32005) or WTPDF rules with an explicit profile. Per failed rule: clause, test, check count, contexts | Machine-checkable subset only |
| `ground_truth:manifest` | Against fixture annotations: heading precision/recall/F1 and order concordance, language, list/table/figure counts | Only where annotations exist |
| pdfeval D rules | 59 deterministic rules on PDF objects, plus 18 rules that map veraPDF results to requirements (`*-V1`) (structure, text, interactive, content), including contrast (WCAG formula) and OCR comparison of the extractable text (PER-19-D3) | See `pdfeval/docs/evaluation-report.md`, section 3 |
| pdfeval integrity | Rendered pages pixel-compared and visible words compared against the original; Q capped at 0.40 on failure | Requires the original |

A method that cannot run produces `not_run` / `inconclusive` and never `pass`.

### 3.2 Semantic evaluation (GenAI)

| Method | Model and configuration | Output |
|---|---|---|
| pdfeval S rules | Default in this project: `DeepSeek-V4-Flash` via uniGPT; template `eval-template-1.1`; temperature 0.0; `response_format: json_object`; `max_tokens` 4000; scoring config 1.3.0 (1.2.0: pdfeval ADR-0010; 1.3.0: ADR-0012): depth `quick` = 1 run per item, at most 3 items per rule; `deep` = adaptive (up to 3 runs only for scores at the pass boundary 2/3 or confidence < 0.6; a top score 4 gets one confirmation run); `full` = 3 fixed runs. Deterministic prefilter for placeholder alt texts and number-only headings (rubric level 0); GenAI skipped when a cap fixes Q (α·T ≥ cap) | Rubric 0–4 per item; S = weighted mean; Q = 0.5 T + 0.5 S; `scores.S_basis` reports what S rests on |
| pdfa11y internal GenAI judge (`genai_semantic_eval`, rubric 0–3) | removed 2026-11-14 (D40); never run (0 of 1,020 local runs had it enabled) | – |

Safeguards (pdfeval ADR-0004):

- The evaluating model differs from the generating model (gemma-4-31B-it generates, DeepSeek-V4-Flash judges).
- GenAI never overrides a deterministic `fail`.
- Document content is fenced in `<pdf_data>`, and items with injection patterns are not sent.
- Results are cached by content hash.

### 3.3 Reference-based structural metrics (benchmark)

`tests/Technology Testing/benchmark/score_reference.py` compares the structure tree of an output with a third-party
tagged version of the same document (`pdfeval.facts.extract`):

- role macro-F1;
- heading F1;
- heading-level accuracy;
- reading order (difflib `SequenceMatcher` ratio of the word sequence of the tree).

References exist for 4 documents.

### 3.4 Performance

- Wall time and peak RSS per run: `/usr/bin/time -l` in `run_matrix.py`.
- Stage durations: `manifest.json` `stages[].duration_s`.
- AI cost: tokens, uniGPT credits and reported cost per call in `ai_calls.json`; totals in `metrics.ai`.

### 3.5 Robustness and reliability

- **Run status:** `succeeded | partial | unavailable | failed`.
- **Recorded events:** fallbacks (`Decision` with `fallback=true`), rollback of failed optional steps.
- **Integrity:** pixel and word comparison against the original.
- **Inputs:** scanned, PDF 2.0, already tagged, malformed and synthetic edge cases (fixtures) in the benchmark's
  variant and extended sets.
- **GenAI variance:** not measured in the benchmark (one run per configuration). pdfeval reports it with
  `--depth deep`.

### 3.6 Automated tests

| Suite | Size | Last result |
|---|---|---|
| `tests/` (pdfa11y) | 167 test functions, 191 test cases | 205 passed, 2026-11-16 |
| `pdfeval/tests/` | – | 131 passed, 2026-11-16 (120 on 2026-11-14) |
| pdfeval mutation tests | 43 mutations | 42/43 detected, 43/43 monotone (`pdfeval/docs/validation/mutations.md`, 2026-11-04) |

No test calls a real AI model; providers are tested against local HTTP stand-ins.

## 4. Metrics

### 4.1 Internal evaluation report

Fields in `metrics` of `evaluation_report.json` and `manifest.json`:

- requirement counts per status;
- structural and technical pass rates;
- veraPDF fields (ran, profile, compliant, failed rules, failed checks);
- critical failures;
- `pdfeval`: summary of the deterministic pdfeval run (T, S = null, conformance and headline status, integrity,
  requirement counts, failing requirements, veraPDF failed rules, duration) or `ran: false` with the reason (D40);
- stage timing, AI calls, tokens and cost;
- issue counts and elements needing review;
- `conformance_claimed`.

`experimental_wcag3_inspired_score` is a weighted share of tested requirements (pass 1, warning 0.5, fail 0;
weights 3/2/1 by priority). It is an **experimental research metric**, not a WCAG 3 rating, and ignores untested
requirements.

Check statuses are `pass`, `fail`, `warning`, `not_applicable`, `not_tested`, `not_run`, `unsupported` and
`inconclusive`. Disagreeing methods are listed as `conflicts`.

### 4.2 pdfeval scores

Defined in `pdfeval/catalog/scoring.yaml` 1.3.0 (ADR-0010; 1.3.0 integrity without colour-only changes, ADR-0012) and pdfeval ADR-0005.

- **Rule scores.** Instance score per D rule = passed / (passed + failed). Per S rule = mean of item medians / 4.
- **Aggregates.** T and S are weighted means over requirements (core 3, supplemental 1); Q = 0.5 T + 0.5 S.
- **Exclusions.** N/A and inconclusive results are excluded from the denominator and lower the separately reported
  coverage.
- **Blocker cap.** A failing blocker (PER-06, PER-19) or `integrity_failed` caps Q at 0.40.
- **Status.** Each core requirement is judged `met`, `minor` or `not_met` by its worst rule (pdfeval ADR-0014, scoring configuration 1.4.0): a failing D rule with an instance score ≥ 0.95 is tolerated, 0.80–0.95 is a minor finding, a semantic rule below 0.75 with a score ≥ 0.50 is minor, lower values and any failure of the blocker requirements are `not_met`. Status: `baseline_not_met`, `baseline_incomplete`, `baseline_met_with_findings` (new), `baseline_met` or `baseline_met_plus`; the former strict status is kept as `conformance_status_strict`. This is a status of
  the framework, not a certification.

## 5. Datasets

| Dataset | Content | Location | Use |
|---|---|---|---|
| Synthetic fixtures | `pilot` (9 files) and held-out `eval` (4 files) with ground-truth manifest | `fixtures/`, `pdfa11y fixtures` | Development, tests, benchmark "extended" set |
| Test Files | 18 real documents (university brochures, official notices, reports, examples with third-party remediated versions) | `Test Files/` (not distributed) | Technology test T1–T9, pipeline benchmark |
| Test PDFs | Further documents (`test2`, `test5` used in the benchmark without AI) | `Test PDFs/` | Benchmark extended set |
| Derived variants | Rendered scans (300 dpi, clean and noisy), PDF 2.0 copies | `var/bench/corpus/` (`derive_corpus.py`) | OCR and PDF/UA-2 sub-tests |
| arXiv 1706.03762 | 15-page LaTeX paper | `fixtures/external/` (git-ignored) | Robustness run, 2026-11-04 ([verification.md](verification.md)) |

Consent: Test Files and their derived versions may be sent to uniGPT (consent of 2026-11-04). Fixtures, `test2` and
`test5` were processed without AI.

## 6. Recorded evaluations

| Evaluation | Date | Configuration | Result document |
|---|---|---|---|
| README command verification, fixtures, arXiv run | 2026-11-03/04 | deterministic pipelines, no AI | [verification.md](verification.md) (historical: 39 tests then) |
| pdfeval validation | 2026-11-04 | mutations, validator comparison, two-model agreement (32/37 items exact) | `pdfeval/docs/evaluation-report.md` |
| Batch runs over Test Files | 2026-11-04/05 | baseline, hybrid with uniGPT | summarised in D15, D16 ([design-decisions.md](design-decisions.md)) |
| Technology test T1–T9 | 2026-11-05/06 | per-stage libraries and models | `tests/Technology Testing/PROTOKOLL.md`, `results/`, [technology-benchmark.md](technology-benchmark.md) section 4 |
| Pipeline benchmark | 2026-11-07/08 | 26 configurations, 271 runs, pre-registered protocol | [technology-benchmark.md](technology-benchmark.md); raw data `tests/Technology Testing/benchmark/results/` |
| Table detection and structure on GPT.pdf | 2026-11-12 | reference of 5 tables (`tables/gt_gpt.json`, annotated by Claude); pdfa11y rules, pdfplumber (3 strategies), OpenDataLoader (2 modes), Docling TableFormer (with/without OCR), PaddleOCR table pipeline, 6 uniGPT models (gemma-4 also without image); one run each; detection, cell accuracy, shape, header F1, merged cells, false positives | [technology-benchmark.md](technology-benchmark.md) §14; `results/tables_gpt.json` |
| Standard-font substitute (D30) | 2026-11-12 | widths of Liberation 2.1.5 vs Adobe core metrics (pdfminer.six); `baseline` without AI over the 14 Test Files vs `xb_on` of 2026-11-11 (failed veraPDF rules); GPT.pdf page 8 rendered before/after (pypdfium2, 3x) | D30 |
| GPT.pdf, `auto` vs. tool pipelines | 2026-11-14 | one run each (`pdfa11y compare`, concurrency 1): auto (→ hybrid, gemma-4-31B-it via uniGPT), baseline, opendataloader, opendataloader_tagged, docling, doclayout_yolo, paddle_layout, easyocr; pdfeval technical without GenAI, with the original | `out/compare_gpt_2026-11-14/` (`comparison.json`, `pdfeval/*.report.json`); T: auto 0.941, baseline 0.934, easyocr 0.907, docling 0.878, opendataloader 0.868, doclayout_yolo 0.857, paddle_layout 0.848, opendataloader_tagged 0.780; veraPDF ua1 in the run: 0 failed rules only for auto and baseline |
| Local container, parity with local and VM (D41) | 2026-11-14 | image `pdfa11y:local` (Ubuntu 24.04, linux/amd64, emulated on macOS arm64, Docker Desktop 4.93.0, 8 GB); GPT.pdf `auto` over the local API, gemma-4-31B-it via uniGPT, one run; stage results compared with the local run run-1d964ff08ff6 and the VM run run-61293dfda1fb; CLI `batch` `baseline` on gesamtmitdb2518 via `work/` | D41; run-e2881c26846d: same stage results (hybrid, PaddleOCR 23 words, 21 role changes, 6 tables, 7/6 formulas, veraPDF ua1 compliant), pdfeval T 0.9409; 494 s including the first Paddle download (native 222 s); second run run-079d0b857871 with the same results, 419 s + 56 s pdfeval; CLI batch pdfeval T 0.9385 |
| pdfeval evidence classes, PER-08-S1 1.2.0, PER-13-S1 1.1.0 (pdfeval ADR-0013) | 2026-11-15 | 28 reports (14 Test Files remediated with `baseline` and their originals) with catalogue 1.2.0 vs 1.3.0, no AI; probe of the affected item only: 13 Test Files with one short paragraph containing a digit retagged as H2, 3 tables with correct vs shifted `/Headers`; DeepSeek-V4-Flash via uniGPT, one run each | `pdfeval/docs/validation/semantic-probe-2026-11-15/`: 28/28 reports with equal T, Q, status and digest; PER-08-S1 mutants below the pass mark 13/13 (old 9/13), controls passed 7/13 in both; PER-13-S1: clean control 4 → 2 (old 4 → 4), two tables with spans mixed (n = 3, weak) |
| pdfeval three-level assessment per core requirement (pdfeval ADR-0014) | 2026-11-15 | 128 stored pdfeval reports recomputed with the strict and the new rule (no new AI calls); thresholds varied (27 combinations); 23 mutations on the remediated Beispiel-Dokument with a scripted judge (every semantic item 4) | `pdfeval/docs/validation/conformance-levels-2026-11-15/`: with AI 1 of 13 reports changes (PerEpi → `baseline_met_with_findings`), without AI 8 of 115 (→ `baseline_incomplete`); status and Q concordant in 12 of 12 pairs; 18 of 27 threshold settings without change (PerEpi depends on `s_minor`); 0 of 23 mutations improve the status, 19 lower it |
| Run-time changes D45 | 2026-11-16 | 12 stored IRs: formula stage all pages vs candidate pages (no AI); 3 stored hybrid runs rerun from layout with `PDFA11Y_AI_CONCURRENCY` 1 vs 2 (gemma-4-31B-it, one run each); PaddleOCR 300 vs 200 dpi on 18 rendered pages of 6 Test Files and 3 real scans | D45, `e3_parallel_structure_tables.json`, `e4_ocr_dpi.json`: identical formulas; identical requests, stages after layout −20 to −31 %; 200 dpi equal word accuracy but bullets lost on a real scan (not adopted) |
| Structure fixes D44 (pdfa11y) and PER-11-D2 1.3.0 (pdfeval) | 2026-11-16 | 27 files old vs new segmentation (no AI); 55 PDFs old vs new PER-11-D2 (no AI); author's batch of 14 Test Files vs a new batch, both with pdfeval 1.5.0 and DeepSeek-V4-Flash, one run, with original | D44, pdfeval ADR-0015 addendum, `tests/Technology Testing/benchmark/results/structure_fixes_2026-11-16/`: mean Q 0.879 → 0.891, S 0.783 → 0.807; PER-07 not met 5 → 3, PER-08 5 → 3, PER-11 2 → 1; per-file noise up to ±0.02 because the sample depends on the file hash |
| pdfeval false positives (pdfeval ADR-0015) | 2026-11-16 | 55 PDFs (remediated Test Files, batch outputs, originals, fixtures) with old and new rules, no veraPDF; GPT.pdf output and PerEpi with DeepSeek-V4-Flash via uniGPT, one run | `pdfeval/docs/validation/false-positives-2026-11-16/`: no other D rule changed; PER-11-D2 −15, PER-04-D2 −4 false failures; UND-09-D1 keeps the real failures with a correct reason; GPT.pdf Q 0.896 → 0.915 (PER-03, PER-04 pass), PerEpi unchanged |
| Parallel alt-text requests (D43) | 2026-11-15 | `pdfa11y rerun --from-stage structure` of three stored hybrid runs (wissen_leben, lehrreich, Erstsemester), `PDFA11Y_AI_CONCURRENCY` 1 vs 2, gemma-4-31B-it via uniGPT, one run each | D43, `tests/Technology Testing/benchmark/results/e2_parallel_alt_text.json`: `genai_alt_text` 351.8 → 223.1 s; all requests identical; 5615 of 5616 Figure/Artifact elements identical (one alt text differs in two words); pdfeval T equal |
| veraPDF reuse in `validate` (D42) | 2026-11-15 | 14 Test Files, `baseline` and `preserve`, CLI `process --no-cache`, no AI, before (commit da527d2) and after the change; fresh veraPDF run on every output whose gate run was reused | D42, `tests/Technology Testing/benchmark/results/e5_verapdf_reuse.json`: 17 runs, 0 outcome differences; 8/8 reused reports equal to a fresh run; `verapdf` step 25.1 s → 14.6 s in total |
| Bookmark titles (D39) | 2026-11-14 | old and new title rule on the stored final IRs of the last `auto` batch (14 Test Files, 586 heading bookmarks), no AI; reference: PDFium text of the target page of the original, word order (whitespace ignored) and exact; `baseline` end to end with and without D39 on wissen_leben and the Abschlussbericht (structure tree compared) | D39, `results/d39_bookmark_titles.json` |
| Cover title (D35) | 2026-11-13 | dry run of `cover_title` and `_coherent_heading` over the stored IRs of the 14 Test Files; lehrreich `baseline` end to end | D35 |
| Mixed-language paragraphs (D33) | 2026-11-13 | dry run of `_split_languages` over the stored IRs of the 14 Test Files (no AI); GPT.pdf end to end | D33 |
| Contrast repair (D34) | 2026-11-13 | GPT.pdf `baseline` (decisions, renderings before/after, pdfeval PER-18-D1 and integrity without AI); `baseline` without AI over the 14 Test Files (all decisions inspected) | D34 |
| Long descriptions of complex figures (D32) | 2026-11-13 | Abschlussbericht PerEpi pp. 9-10; gemma-4-31B-it via uniGPT, one run per variant; reference read from a 4x rendering; whole image vs. 4/5/6 strips, agreement and majority; end to end `auto`; pdfeval DeepSeek-V4-Flash `quick` before/after | D32; `var/bench/longdesc/` |
| LLM table structure, regression (D31) | 2026-11-12 | `run_matrix.py regress_tables`: `hybrid` without (`tt_off`) and with (`tt_on`) `genai_tables`, same code, one run each, dev + holdout digital documents; deterministic pdfeval (`eval_matrix.py --only '^tt'`); veraPDF, T, role counts, table decisions, AI cost. Final series 2026-11-13 with cue first: 14 of 14 comparable | D31; `results/regress_tables.json` |
| pdfeval PER-13-S2 on GPT.pdf (D31) | 2026-11-12 | DeepSeek-V4-Flash, `--depth quick`, one run each on `hybrid` output before and after D31 | pdfeval ADR-0011 |
| Alt text language (D29) | 2026-11-12 | scan of all stored runs with pdfa11y's own rule (lingua, ≥ 4 words, confidence ≥ 0.9; no AI); image-first after the change on info_plagiate (gemma-4-31B-it, uniGPT, one run); a second document was not evaluable (uniGPT HTTP 503) | D29; `tests/Technology Testing/benchmark/alt_language_scan.py`, `results/alt_language.json` |
| Regression check of the brochure changes (D28) | 2026-11-11/12 | same code with and without the changes; `baseline` and `hybrid` on the 14 digital main documents (dev + holdout), one run each; veraPDF, pdfeval T, element counts; ≈ 0.4 credits | `tests/Technology Testing/benchmark/results/regress.json`; D28 |
| Cheaper semantic evaluation (pdfeval config 1.2.0) | 2026-11-10 | 3 remediated Test Files (`fh_hybrid`: Titel, Überschriften, db2516), judge DeepSeek-V4-Flash, one run per variant: quick 1.1.0 vs 1.2.0, `reasoning_effort` low vs default, deep (adaptive) vs full; ≈ 0.24 credits | pdfeval ADR-0010; `tests/Technology Testing/benchmark/results/semantic_efficiency.json` |
| Image-first with four VLMs (addendum, not pre-registered) | 2026-11-08 | `image_first`, prompt `page-1.1`; gemma-4-31B-it (uniGPT), gpt-5.5, claude-opus-5-5, gemini-3.5-flash; 11 digital Test Files, one run each; veraPDF, pdfeval T, reference metrics, no semantic evaluation | [technology-benchmark.md](technology-benchmark.md) section 13; `results/vision.json` |

Headline results of the pipeline benchmark (14 main documents, dev + holdout):

- `hybrid` is veraPDF-compliant on 13/14 documents, `baseline` on 4/14 (Wilcoxon p = 0.0039). Q is 0.858 vs 0.827
  (holdout, n = 8).
- `auto` picks the best of the three pipelines on 12/14 documents (mean regret 0.003).
- `preserve` keeps 97–100 % of the structure of 4 third-party remediated controls.

Headline results of the image-first addendum (11 documents; TB 13):

- claude-opus-5-5: 10/11 compliant, T 0.958, reading order 0.941 (3 reference documents), 3.70 USD reported.
- gpt-5.5: 9/11 compliant (Erstsemester measured before fix R-12), T 0.957, reading order 0.936, about 8.77 USD
  (estimated from tokens with third-party list prices).
- hybrid on the same documents: 10/11, T 0.971, reading order 0.869. Role macro F1 of all VLM runs 0.25–0.28 vs
  0.84 for rules.
- gemini-3.5-flash: not evaluated (free-tier quota; 12 of 112 pages answered).

## 7. Reproducibility

- Every run stores:
  - the pipeline configuration and its hash;
  - the code version (package version, source hash);
  - dependency, veraPDF and Tesseract versions;
  - adapter versions and parameters per stage, decisions, AI models, prompt versions and hashes (`manifest.json`,
    `ai_calls.json`).
- The local container (D41) gives a uniform environment for reruns: the same Ubuntu packages as the university
  VM and the dependency versions of the lock files. On 2026-11-14 it reproduced the stage results of GPT.pdf `auto`
  from the local and the VM run in two runs (section 6); other documents and hosts were not compared.
- The benchmark is re-runnable with the commands in [technology-benchmark.md](technology-benchmark.md), section 12.
  Seeds for bootstrap statistics are fixed (20261107).
- **Not reproducible bit-for-bit:**
  - GenAI outputs: remote models, sampling, possible server-side model changes;
  - runtimes, which depend on the machine and on model downloads.

## 8. Limitations of the evaluation

Details and evidence: [limitations.md](limitations.md), section "Evaluation".

- pdfeval was written by the same author as pdfa11y. Independent are veraPDF, the third-party references and the
  OCR/formula ground truth.
- Semantic scores are judgements of one model at depth `quick`. Their agreement with humans is unknown.
- Known blind spots: PER-13 does not detect lost tables; PER-11-D2 counts formula labels as lists; PER-14-D2 does not
  see untagged formula images.
- Small, opportunistic corpus (14 main documents), only 4 references, synthetic scans, no PAC.
