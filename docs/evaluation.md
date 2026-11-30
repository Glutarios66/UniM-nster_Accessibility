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
| Catalogue | 23 reconstructed requirements | 43 thesis requirements (28 core, 15 supplemental since 2.0.0), 116 rules (catalogue 2.2.0, 2026-11-22; earlier results name their catalogue) |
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
- **GenAI variance:** not measured in the benchmark (one run per configuration). Measured afterwards on 3 Test Files
  (E7, 2026-11-17, section 6): the generator (gemma-4-31B-it, `auto`) produced identical structure and alt texts in
  3 of 3 repeat runs; the judge (DeepSeek-V4-Flash, `quick`) varied Q by up to 0.022 per document (pooled SD 0.008),
  T was identical. pdfeval reports per-item spread with `--depth deep`.

### 3.6 Automated tests

| Suite | Size | Last result |
|---|---|---|
| `tests/` (pdfa11y) | removed from the repository on 2026-11-29 | 335 passed, 1 skipped, 2026-11-29 (last run before removal; superseded: 206 passed, 2026-11-17) |
| `pdfeval/tests/` | – | 158 passed, 2026-11-29 (superseded: 131 on 2026-11-16, 120 on 2026-11-14) |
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
| External document-analysis tools vs pdfa11y (E6) | 2026-11-17 | 14 Test Files; `opendataloader_tagged` (ODL writes the PDF), `opendataloader`, `docling`, `paddle_layout` (tool structure, pdfa11y writer, Tesseract, no AI), `baseline` (no AI), `auto` (batch 2026-11-16, gemma-4-31B-it); one run each, sequential on the author's Mac; pdfeval 1.5.0, DeepSeek-V4-Flash quick, one run, with original; `score_reference.py` on the 4 references; DocLayout-YOLO not run (no weights) | `tests/Technology Testing/benchmark/results/e6_tools_vs_pdfa11y.json`: mean Q ODL-tagged 0.453, ODL 0.776, Docling 0.783, Paddle 0.828, baseline 0.864, auto 0.891 (10 uncapped documents: 0.838 / 0.846 / 0.833 / 0.867 / 0.888); veraPDF ua1 compliant 1 / 3 / 3 / 7 / 4 / 14 of 14; Q capped by a blocker 12 / 2 / 2 / 0 / 0 / 0 (ODL-tagged mostly fonts not embedded, 7.21.4.1; ODL and Docling empty structure elements, PER-06-D4); integrity passed 84/84; role macro-F1 vs references 0.35 / 0.34 / 0.34 / 0.47 / 0.87 / 0.89, reading order 0.946 / 0.946 / 0.880 / 0.932 / 0.902 / 0.925; baseline wins against ODL 7:1:6, Docling 7:1:6, Paddle 9:1:4 (Q, tolerance 0.02); runtime over 14 documents 162 / 196 / 313 / 451 / 495 s; pdfeval cost 0.59 credits for 84 reports |
| Subheadings below headings larger than the first (D48) | 2026-11-18 | Rule-based structure on stored layout snapshots of 14 Test Files and 14 fixtures, switch off/on, no AI; one GPT.pdf `auto` run (run-21fc3d62b6bb) | `tests/Technology Testing/benchmark/results/d48_subheadings.json`: 26 of 28 inputs unchanged; GPT.pdf p. 13 "Research note" H1 → H2 (as intended), wissen_leben one false word-cloud heading H1 → H2; with AI only "Research note" changes, veraPDF compliant; pdfeval (DeepSeek-V4-Flash, quick, one run) Q 0.915 (before: 0.902, run-1da607fb4b64), sample differs per file; the judge sampled p. 13 for PER-08-S1: H1/H2 correct, only *Scanned table* untagged as heading (score 2/4) |
| Local (Mac, PaddleOCR) vs university VM (RapidOCR), same code (E10) | 2026-11-18 | Test File `GPT.pdf`, `auto` → hybrid, `--no-cache`, 1 run each (run-1da607fb4b64 local, run-7e834d4744e2 VM); generator gemma-4-31B-it, judge DeepSeek-V4-Flash, `--depth quick`, both judged on the Mac | `tests/Technology Testing/benchmark/results/e10_local_vs_vm.json`: both veraPDF UA-1 compliant (0 failed rules), T 0.960 both; S 0.845 vs 0.919, Q 0.902 vs 0.939 (local vs VM); 134 of 136 heading/paragraph elements identical, only two p. 13 headings differ (VM: `H1 SCANNED DOCUMENT PAGE > H2 Research note > H2 Scanned table`; local: two H1 and *Scanned table* as P). The S gap comes from the quick sample, whose seed includes the file SHA-256: the judge saw different pages/headings (e.g. PER-10-S1 local p. 2, 8, 13 vs VM p. 3, 6, 12), so it is not a quality difference. Run time 184 s vs 186 s (OCR 51 s vs 17 s, formula stage 28 s vs 59 s) |
| Formula recognition cold vs warm, with memory (T9b) | 2026-11-20 | Test File `GPT.pdf` p. 6 (5 equations), crops at 300 dpi; author's Mac (M3 Pro), fresh process per configuration, models cached; Docling 2.142.0 CodeFormula (PDF page, CPU and automatic device, 1 first + 3 warm runs), Docling without formula enrichment, PP-FormulaNet_plus-M (paddleocr 3.7.0, 1 + 3 passes), gemma-4-31B-it via uniGPT (prompt v2, one run); PP-DocLayout_plus-L detection; `baseline --no-ocr --no-cache` (run-9cd7e640cc96) | `tests/Technology Testing/results/T9b_formula_warm.json`: CodeFormula load 4 s, warm 398–406 s per page (auto) / 443–465 s (CPU), 2.0 GB, exact 4/5 (similarity 0.993), 10 formula items for 5 equations; without CodeFormula 0.4 s, 1.1 GB; PP-FormulaNet load 5.8 s, 4.8–5.6 s for 5 formulas, 1.5 GB, exact 3/5 (0.917); VLM 4.7 s for 5 formulas, 0.0011 credits, exact 5/5; PP-DocLayout 5.9 s (1 page) / 18.9 s (13 pages) incl. environment start, 1.0–1.1 GB; whole baseline run 35 s, formula stage 23.3 s, largest process 1.7 GB (the 8.7 GB of 2026-11-08 not reproduced). University VM (baseline `--no-ocr`, temporary home, one run each): single run 81 s, formula stage 57.8 s (PP-DocLayout 3 pages 16.8 s, PP-FormulaNet 31.3 s incl. 11.9 s load), largest process 1.5 GB, memory in use 2.9 GB (idle 1.44 GB); two parallel runs 105/108 s, 4.25 GB in use |
| Narrower formula candidate pages, no cross-check in hybrid (E11, D50) | 2026-11-20 | (1) no AI: formula stage on the stored pre-formula IR of 27 documents, D45 vs D50 rule; (2) 9 Test Files routed to hybrid, `rerun --from-stage structure` of the runs of 2026-11-18, old (D45 rule, cross-check) vs new (D50), gemma-4-31B-it via uniGPT, one run each; pdfeval 1.5.0 with original, DeepSeek-V4-Flash quick, one run each; author's Mac | `tests/Technology Testing/benchmark/results/e11_formula_candidates.json`: (1) formulas identical 27/27, boxes 89/89, candidate pages 114 → 67, stage 320.8 → 259.9 s; (2) 0 role and 0 LaTeX changes, formulas identical, 2 fewer `needs_review` (GPT.pdf, PP-FormulaNet disagreements), 2 alt-text paraphrases, T identical 9/9, mean S 0.8104 → 0.8071, mean Q 0.8894 → 0.8877 (db2522 with identical IR: Q 0.8956 vs 0.8792, i.e. sampling noise), formula stage 152.0 → 88.7 s, run time 749.1 → 725.5 s, AI cost 0.0211 credits both |
| Word spaces as ActualText (E13, D52) | 2026-11-21 | 14 Test Files + `01030000000030.pdf`, stored baseline runs rerun from the text-recovery snapshot without/with `word_spaces`; no generation AI; pdfeval 1.6.0 deterministic (+ veraPDF) for all, semantic DeepSeek-V4-Flash quick one run for changed Test Files (version 1.1); ActualTexts of the final version 1.3 checked with pdfeval UND-03-D3 | `tests/Technology Testing/benchmark/results/e13_word_spaces.json`: final version: UND-03-D3 0 mismatches in 13/13 outputs with ActualText, veraPDF unchanged 15/15, T unchanged except db2516 0.9384 → 0.9458 and db2522 0.8834 → 0.8910 (UND-03-D2 fail → pass); version 1.1 semantic: mean S 0.7514 → 0.7579, Q 0.8460 → 0.8499 (12 docs); versions 1.0–1.2 produced wrong ActualTexts (margin label, table cells, icon, overprint, cid, order, nested list), all excluded |
| Narrow column gutters and chart filter (E14, D53, D54) | 2026-11-21 | layout + rule_based on stored snapshots of 52–53 documents, rule off/on, no AI; `01030000000038.pdf` semantic with the author's consent (DeepSeek-V4-Flash quick, `--semantic-when-capped`) | `tests/Technology Testing/benchmark/results/e14_columns_charts.json`: D53 identical in 50/52 (changed: the target document and one Erstsemester paragraph, both better; first version broke paper.pdf and test2.pdf, rejected); D54 identical in 52/53 (target: 2 chart Tables removed); target semantic S 0.7991 → 0.8186 with D53 alone, PER-13-S1 0/4 in both (charts as tables) |
| PER-07-S1 outline with content blocks (E18, pdfeval ADR-0018, catalogue 1.8.0) | 2026-11-21 | (1) the author's output `out/batch_2026-11-21_115242/01030000000066.pdf` with original, catalogue 1.7.0 (author's report) vs 1.8.0; (2) PER-07-S1 alone, old vs new outline, on the newest pdfa11y output per document name in `out/batch_*` (18, 15 applicable) plus fixture `good.pdf` and its `tree_reversed` mutation; judge DeepSeek-V4-Flash (uniGPT), temperature 0, one run per item | `tests/Technology Testing/benchmark/results/e18_per07_outline.json`: (1) PER-07-S1 0 → 0.75, other 16 semantic rules identical (cached), S 0.852 → 0.902, Q 0.921 → 0.946, status `baseline_not_met` → `baseline_met_with_findings` (strict status unchanged), integrity passed; (2) 8 higher, 6 equal, 3 lower of 17; passing (level ≥ 3) 8 → 14; `tree_reversed` 0 → 0; `good.pdf` (flat tree without Sect) 2 → 0, see L-EVAL-17; 0.0127 credits; single runs, not means; pdfeval tests 142 passed |
| Single running line as Pagination (D58) and PER-19-S1 with figures (E19, pdfeval ADR-0019, catalogue 1.9.0) | 2026-11-21 | (1) D58 dry run: `rule_based` (tables off) on the newest layout snapshot of 56 stored documents, rule off/on, no AI; (2) `01030000000100.pdf` `baseline` (run-877a4a76e292) vs rerun from the layout snapshot with the rule off (run-f3867e001050), pdfeval 1.9.0 with original; (3) PER-19-S1 alone, old vs new input, 26 pages with tagged figures (newest output per document in `out/batch_*`, max 3 pages each) plus `alt_removed` control; (4) the author's hybrid output of `01030000000100.pdf` with catalogue 1.9.0; judge DeepSeek-V4-Flash (uniGPT), quick, one run | `tests/Technology Testing/benchmark/results/e19_running_line_per19.json`: (1) 3 documents change (100 footer + title, 066 same title, Erstsemester 10 spread headers); a first version also hit 4 ISCED code rows and was tightened; (2) only OPE-04 changed (D2 fail → pass, S1 0 → 0.75), Q 0.829 → 0.881, still `baseline_not_met` (no VLM in `baseline`: PER-01); (3) prompt 1.1 draft 12 higher / 13 equal / 1 lower, ignored split words, replaced; prompt 1.2 10 / 14 / 2, passing 19 → 23, control without Alt 2 → 2; (4) PER-19-S1 0.5 → 1.0, only OPE-04 left; about 0.03 credits; pdfa11y and pdfeval tests see the development log |
| Outlined equations as glyph-run Figures (E20, D59) and PER-19-S1 with Formula elements (pdfeval ADR-0020, catalogue 1.10.0) | 2026-11-21 | (1) D59 dry run: `rule_based` (tables off) on the newest layout snapshot of 57 stored documents, no AI; (2) `01030000000111.pdf` `baseline` with D59 (run-da0ecaa73119) vs rerun from the layout snapshot without (run-7cc3b562e98c), pdfeval 1.9.0 and 1.10.0 with original; (3) PER-19-S1 alone, prompt 1.2 vs 1.3, 6 pages with Formula elements (GPT.pdf, arxiv_1706.03762.pdf, 01030000000030.pdf, 111); judge DeepSeek-V4-Flash (uniGPT), quick, one run | `tests/Technology Testing/benchmark/results/e20_glyph_run_formulas.json`: (1) glyph runs in 2 documents (111: 3 equations; test5: outlined logo word); (2) 3/3 equations recognised locally (PP-FormulaNet) with MathML and spoken alt, veraPDF 0 in both; with 1.10.0 PER-19-S1 0.5 → 1.0, Q 0.907 → 0.924, still `baseline_not_met` (title, UND-04); (3) 111 and GPT p. 6 2 → 4, others unchanged, real errors (arxiv '(cid:80)', 030 wrong characters) still named; 0.0067 credits |
| End markers in rule-based formula speech (E21, D60) | 2026-11-21 | (1) spoken text recomputed for 42 stored Formula elements, no AI; (2) `01030000000111.pdf` `baseline` rerun from the structure snapshot (run-da0ecaa73119 → run-110c973a6c78), pdfeval 1.10.0 with original, DeepSeek-V4-Flash (uniGPT), quick, one run | `tests/Technology Testing/benchmark/results/e21_formula_speech_end.json`: (1) 4 of 42 change (111, arxiv); (2) PER-14-S1 0.833 → 1.0 (equation (2) 2 → 4), Q 0.924 → 0.929, veraPDF 0, integrity passed |
| Shared FontDescriptor of non-embedded fonts (E22, D61) | 2026-11-21 | scan of 222 source PDFs; `01030000000038.pdf` `baseline` rerun from the structure snapshot (run-06979376b130 → run-604ea6f35134), pdfeval 1.10.0 with original, DeepSeek-V4-Flash (uniGPT), quick, one run; regression check on gesamt_mit_db2516/2522 (`baseline` rerun) | `tests/Technology Testing/benchmark/results/e22_font_descriptor_unshare.json`: 4 sources share descriptors; 038 veraPDF 3 → 0, identification added, Q 0.40 (author's report) → 0.94, no blocker; 2516/2522 no font failure |
| Running heads and GenAI title on book pages (D64, D65) | 2026-11-21 | trial run on 86 stored documents (D64, no AI); `01030000000006`–`014.pdf` with `genai_title` (gemma-4-31B-it via uniGPT, page text only, author's consent) and pdfeval with original, DeepSeek-V4-Flash, quick, one run | D64: 7 documents change, only in running heads; D65: 7/7 titled, OPE-04 title judgement 1.0, model titles fully grounded (details in D64, D65) |
| Batch of 44 documents after D66–D69 (pdfeval catalogue 1.12.0) | 2026-11-21 | author's batch `out/batch_2026-11-21_182443` (auto, gemma-4-31B-it) vs. earlier outputs; pdfeval DeepSeek-V4-Flash via uniGPT, quick, one run | `tests/Technology Testing/benchmark/results/e23_batch44/`: core requirements not met 36 / 34 → 19; mean Q 0.862 / 0.891 → 0.912; OPE-04 failing 19 → 7; OPE-07 failing 16 / 12 → 0 (first number: author's run, second: old outputs with corrected pdfeval) |
| Scanned tables with TableFormer (D72) | 2026-11-21 | `Mietvertrag.pdf`, GPT.pdf; `baseline`, no generative AI | 5/5 tables of the contract in about 15 s, ruled form p. 27 not a table; GPT.pdf p. 13 found (no result file; numbers from the run, see D72) |
| RapidOCR model size (D73) | 2026-11-21 | 4 pages of `Mietvertrag.pdf`, author's Mac; agreement with `medium`/300 dpi | `tiny`/300 dpi 5.8 s vs 62 s, 99.2 % same words; full hybrid run `run-fe451c274f90` OCR 44 s instead of about 10.5 min (no result file; see D73) |
| Struck-out text (D74) | 2026-11-21 | `Mietvertrag.pdf` (`baseline`), 98 other documents with stored runs; no AI | 340 words / 32 lines on 7 pages, about 1.3 s; no detection in the 98 others; 14 lists LowerRoman → LowerAlpha (no result file; see D74) |
| TeX math fonts and order jumps (D75) | 2026-11-22 | `01030000000029.pdf`, `030.pdf` with `baseline`; pdfeval without semantic part (`--no-verapdf`, veraPDF from the run); scan of 279 PDFs with `math_glyphs.repair` | 029/030: PER-19, PER-20, UND-03 D rules pass, no blocker, veraPDF compliant, T 0.9815 / 0.9479; 12 of 279 PDFs changed, all TeX excerpts (no result file; see D75) |
| pdfeval catalogue 1.12.0 (ADR-0021, ADR-0022) | 2026-11-21 | old outputs of the 44-document batch re-evaluated; DeepSeek-V4-Flash via uniGPT, quick, one run | `e23_batch44/`: not met 36 → 34, mean Q 0.862 → 0.891 from the measurement corrections alone; 027/028 from Q 0.40 to > 0.9 (ADR-0021) |
| pdfeval catalogue 1.14.0 (ADR-0023, ADR-0024) | 2026-11-21 | `Mietvertrag.pdf` output, pdfeval without GenAI part | PER-19-D3 p. 18 58 % → 85 % words found; OPE-04-D2 passes; T 0.95 → 0.99, no cap |
| Re-tiering to WCAG 3 core/supplemental (ADR-0027, catalogue 2.0.0) | 2026-11-22 | last Mietvertrag report recomputed, no new model calls | T 0.9945 → 0.9978, S 0.7665 → 0.7964, Q 0.8805 → 0.8971; status unchanged (core not met) |
| PER-19-S1 severities (ADR-0025, catalogue 2.1.0, scoring 1.6.0) | 2026-11-22 | `Mietvertrag.pdf` output `run-2edf413b6e9e`, DeepSeek-V4-Flash, quick, 4 new calls | three pages Minor; PER-19-S1 0.67 → 0.75; Q 0.88 → 0.89; status → core requirements met with findings; Critical not tested on a real case |
| Evaluator errors fixed (ADR-0026, catalogue 2.2.0) | 2026-11-22 | the 8 affected files of the batch re-evaluated, DeepSeek-V4-Flash via uniGPT, quick, about 0.015 credits | 010, 014, info_plagiate → met with findings; 011 now only PER-09; 016 now names the real TOC defect; Erstsemester still incomplete (truncated answer) |
| Title from a running header or footer (E17, D57) | 2026-11-21 | dry run on 68 stored final IRs (no AI); `01030000000066.pdf` and `01030000000052.pdf`: `baseline` vs rerun from the structure snapshot with `title_from_running_text: false`; pdfeval 1.7.0 with `--original`, DeepSeek-V4-Flash, `--depth quick`, one run | D57, `tests/Technology Testing/benchmark/results/e17_running_title.json`: 2 of 5 file-name titles replaced; structure, veraPDF (0) and integrity unchanged; only OPE-04-S1 changed, 0 → 1.0 on both |
| Route `figures` for captioned figures (E16, D56) | 2026-11-21 | Test Files GPT.pdf and Erstsemester, `01030000000038.pdf`, `01030000000066.pdf` (author's consent); `baseline` run, then `rerun --from-stage structure` with `figures`; generator gemma-4-31B-it, judge DeepSeek-V4-Flash, uniGPT, `--depth quick`, `--semantic-when-capped`, one run; pdfeval 1.7.0 | D56, `tests/Technology Testing/benchmark/results/e16_figures_route.json`: structure identical apart from 2 figures classified decorative; veraPDF failed rules 2 → 0 on GPT and Erstsemester, unchanged on the others; PER-01-S1 and PER-02-S1 1.0 on all four (baseline 0.25–0.875 or n/a); S differences outside the figure rules are sampling noise (different items) |
| pdfeval rules ADR-0016/0017 (catalogue 1.6.0, 1.7.0) | 2026-11-21 | 37 existing PDFs (remediated Test Files of 2026-11-18, originals, fixtures) old vs new rule; unit tests with counter-cases | pdfeval `docs/adr/0016-…`, `0017-…`: UND-03-D2 identical in 37/37; PER-13-D3 first threshold (50 %) gave 3 false alarms (template tables, TOC table), changed to 70 % / 12 cells, then none; PER-09-D3 found one real defect (lehrreich p. 17, L-SEM-28); pdfeval tests 140 passed |
| Off-page content as Artifact, operator glyphs in inline formulas (E12, D51) | 2026-11-20 | no AI, author's Mac: rule_based on 52 stored layout IRs (rule off/on); formula stage on 28 stored IRs (D24/D51 matching); `baseline` end to end on `01030000000030.pdf` | `tests/Technology Testing/benchmark/results/e12_offpage_inline_formulas.json`: structure identical in 51/52 (only the affected document); formula LaTeX identical in 27/28, GPT.pdf word-identical, arXiv one formula now with its radical; affected document veraPDF UA-1 failed rules 2 → 0, Figures 2 → 0, Formulas 2 → 3 |
| Formula stage on the university VM (E9) | 2026-11-18 | GPT.pdf, candidate pages 2, 5, 6, the 6 formula boxes of run-4d08969936d4; PP-DocLayout plus-L/L/M/S, PP-FormulaNet plus-M/plus-S/S, oneDNN on/off; fresh process each, one run | `tests/Technology Testing/benchmark/results/e9_formula_vm.json`, [technology-benchmark.md](technology-benchmark.md) §16: layout plus-L 18.7 s (M 9.2 s, S 7.2 s but inline formula below threshold or missing); FormulaNet plus-M 35.1 s, 3/5 exact vs T9 (plus-S 18.8 s, 2/5); HPI/ONNX not installable (package only on a Baidu server); not adopted |
| OCR engines for the university VM (E8) | 2026-11-17 | 4 rendered scan variants (db2518, Plagiate; clean/noisy; 4 pages) + GPT.pdf page 13; PaddleOCR 3.7.0 (PP-OCRv6 medium = current default, small, tiny; PP-OCRv5 mobile; detection limit 1600), RapidOCR 3.10.0 / onnxruntime 1.31.0 (default and full resolution), Tesseract deu+eng (serial, 4 pages parallel), EasyOCR 1.7.2; OCR only (fresh process, 300 dpi), one run each, Mac and VM (8 vCPU, no oneDNN) | `tests/Technology Testing/benchmark/results/e8_ocr_engines.json`, [technology-benchmark.md](technology-benchmark.md) §15: on the VM current PaddleOCR F1 0.994/0.993, 453 s per 4-page scan, 96 s for GPT p. 13, 7.1 GB; RapidOCR PP-OCRv5 mobile full resolution F1 0.995/0.996, umlauts 1.0, 15 s, 6 s, 2.0 GB; RapidOCR defaults F1 0.984/0.985 (umlauts 0.958); Tesseract parallel F1 0.979/0.964, 6 s; EasyOCR F1 0.993/0.990, 87 s, 4.7 GB; RapidOCR PP-OCRv6 medium F1 0.994/0.993, 63 s. Pipeline A/B (Mac, no AI, 7 inputs, `pipeline_ab` in the same file): RapidOCR PP-OCRv6 medium vs PaddleOCR equal in success, veraPDF and pdfeval T; reference score 2 wins, 1 loss (db2518 clean 0.849 → 0.805), mean 0.787 vs 0.788; PP-OCRv5 mobile split lines (mean 0.723); adopted as D47 |
| Run-to-run variance: judge, sample, generator (E7) | 2026-11-17 | Test Files `GPT`, `gesamt_mit_db2522`, `info_plagiate_prueflinge`; `auto` outputs of batch 2026-11-16 (D44 state); A: same file evaluated 3x, B: 3 byte-variants (different item sample) evaluated once each, C: `auto` (gemma-4-31B-it, no stage cache) run 3x, each evaluated once; pdfeval 1.5.0, DeepSeek-V4-Flash `quick`, empty cache per evaluation, with original; sequential on the author's Mac | `tests/Technology Testing/benchmark/results/e7_variance.json`: T identical in 27/27 evaluations; Q range per document A 0.010 / 0.011 / 0.022, B 0.020 / 0.019 / 0.009, C 0.021 / 0.007 / 0.016; pooled SD of Q 0.008 in A, B and C; 3–6 of 24–35 applicable requirements changed assessment within a condition (mostly met↔minor; e.g. PER-13 met 1×, not met 2× in A on info_plagiate); conformance status unchanged (all `baseline_not_met`); generator: structure-element sequence and all alt texts identical in 9/9 runs and to the 2026-11-16 output, output tokens identical except one run (+3); all 9 runs hybrid and veraPDF-compliant; remediation 178–183 / 98–100 / 33–57 s |
| `llm_refine` corrections only (D46, experimental) | 2026-11-17 | 5 stored hybrid runs rerun from layout, structure-only pipelines `answer` full vs changes, gemma-4-31B-it; pdfeval 1.5.0 DeepSeek quick, one run each | D46, `e5_refine_changes_only.json`: refine time −60 to −80 %, second attempts 12 → 0; mean Q 0.835 → 0.827, S 0.758 → 0.744 (not adopted) |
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
- Known blind spots: PER-13 does not detect lost tables; PER-14-D2 does not see untagged formula images. (PER-11-D2
  counted formula labels as lists until catalogue 1.4.0, R-27.)
- Small, opportunistic corpus (14 main documents), only 4 references, synthetic scans, no PAC.
