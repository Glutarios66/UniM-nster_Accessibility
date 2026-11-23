# Thesis chapter 4: Conceptual Design & Implementation

LaTeX text of chapter 4 of the thesis, written on 2026-11-14 from the implementation and the documents in `docs/`,
updated on 2026-11-16 (state of the code: pdfa11y 0.1.0, IR schema 1.1.0; pdfeval 1.0.0, catalogue 1.5.0, scoring
configuration 1.4.0, report schema 1.4.0).

Update of 2026-11-16: veraPDF reuse in the validation step (D42), parallel alt-text requests (D43), plain-language
command-line output and batch progress, image inputs of the semantic rules, revised PER-08-S1 and PER-13-S1 with the
probe (pdfeval ADR-0013), evidence classes, three-level judgement per requirement and the status
`baseline_met_with_findings` (pdfeval ADR-0014), test counts (195 + 125). Figures 04, 07, 13 and 14 regenerated.

Update of 2026-11-21 (state of the code: IR schema 1.3.0, 31 adapters, 18 pipelines; pdfeval catalogue 1.13.0):
Section 4.2.2 now starts with the architecture in abstract terms (one data model; components that transform it,
decide on the order and connect it with the outside world), the five layers with their packages, a table of all
adapters per stage (`tab:adapters`) and the life of one measured run. Updated facts: routes `figures` and
`baseline_title` (R2c, R3/R4), RapidOCR with PP-OCRv6 tiny (D47, D73), TableFormer for tables on scanned pages (D72),
structure refinements from the 44-document analysis (D58, D59, D63, D68, D69), title chain and `genai_title`
(D57, D64–D66, D71), dead links (D67), word spaces (D52, D69), per-key file names (D70), pdfeval visible page area
(ADR-0021), blank scanned pages (PER-19-D2 1.1.0), parallel semantic calls, test counts.

Update of 2026-11-22 (state of the code: 32 adapters; pdfeval catalogue 2.2.0, scoring configuration 1.6.0):
- 4.2: new enrichment step `strikethrough` (struck-out text as Span with TextDecorationType LineThrough and an
  announcing ActualText; detection and measurements on the tenancy agreement and 98 other documents) and list numbering
  from all labels (both D74); adapter table, pipeline listing and writer attributes updated.
- 4.3: OCR comparison skips struck lines and uses Tesseract with German (PER-19-D3 1.3.0, ADR-0023); title equal to
  file name passes as visible main heading (OPE-04-D2 1.1.0, ADR-0024); tiers aligned with WCAG 3, 28 core /
  15 supplemental (catalogue 2.0.0, author's decision); severity rubric Minor/Major/Critical for PER-19-S1, critical
  items, blockers strict only for deterministic failures (catalogue 2.1.0, configuration 1.6.0, ADR-0025); retry of
  truncated answers (configuration 1.5.0); checker fixes OPE-08-S1, PER-08-S1, PER-10-S1, PER-10-D1, PER-17-D1 and
  `resolved_by` with the re-evaluation of eight documents (catalogue 2.2.0, ADR-0026).
- 4.1: test counts and register range D1–D74.

Update of 2026-11-22 (evening): D75 (Unicode of TeX math fonts from glyph shapes in the parse step, Latin Modern
Math as reference; word-space spans split at stream-order jumps) and D76 (robust availability check of remote model
services) in 4.2 (capability check, Parsing, Enrichment) and 5.4; test count 277; register D1–D76.

**Still open for this chapter:**
- `docs/design-decisions.md` contains D1–D61 only; D62–D76 are cited here but their entries and register rows are
  still to be written (the author asked to document after the fixes). The same holds for pdfeval ADR-0021 to
  ADR-0026 (cited in 4.3, files not yet written), the blank-page rule and `docs/evaluation.md`.
- Chapter 5 updated on 2026-11-22: second summative measurement on the extended corpus of 44 documents (new
  Section 5.2 "Second Measurement on the Extended Corpus", Table `tab:ch5-extended`; result sets E23 and E24 in
  `tests/Technology Testing/benchmark/results/`), corpus and procedure, refinements D47/D73, D55/D63, D66–D69, D72,
  D74 and pdfeval ADR-0021 to ADR-0026 plus the tier change, answers E1, limits of the evaluator. The first
  measurement (16–17 November, catalogue 1.5.0, 37 core requirements) is kept and labelled as such; its numbers are
  not comparable with catalogue 2.x.
- The critical level of PER-19-S1 has only been tested with scripted judgements; no real document with a wrong amount
  has been evaluated yet.
- Figures regenerated on 2026-11-22 from `Architektur Grafiken/_build/build_figures.py` (00, 01, 03a, 03b, 04, 07,
  08, 11, 12, 13, 14, 15 updated: routes `figures`/`baseline_title`, RapidOCR tiny, TableFormer, footnotes and list
  numbering, `genai_title`, `strikethrough`, `word_spaces`, IR 1.3.0, pdfeval catalogue 2.2.0 / scoring 1.6.0) and
  copied to `figures/`.
- Citation for Docling/TableFormer: `\citeNEW{Docling, TableFormer}` needs a bibliography entry.

## Files

| File | Content |
|---|---|
| `chapter4.tex` | `\chapter`, introduction, macros, `\input` of the three sections |
| `ch4_environment.tex` | 4.1 Environment Technologies: development environment, deployment (university VM, Docker container, D41), REST API and CLI, planned vs implemented technology stack |
| `ch4_remediation.tex` | 4.2 Artifact 1 (pdfa11y): design requirements, architecture (planned → implemented, principles, job/run model, GenAI models and use cases), document variants and pipelines, IR, the seven processing steps |
| `ch4_evaluation.tex` | 4.3 Artifact 2 (pdfeval): objectives, architecture, methods, scoring, evaluation steps |
| `figures/*.pdf` | Copies of the figures from `Architektur Grafiken/pdf/` (source: `Architektur Grafiken/_build/build_figures.py`) |
| `figures/initial_architecture.png` | The author's planned architecture (sent on 2026-11-14, 1227 px wide); a PDF export with the same name is used instead if present |

## Using it in the thesis

- Copy the folder content next to the main document (or adjust the `\input` and `figures/` paths).
- Packages: `graphicx`, `booktabs`, `tabularx`, `xcolor`, `amsmath`, `listings`.
- The planned architecture is included as PNG. A vector export saved as `figures/initial_architecture.pdf` would print
  sharper and is used automatically.
- The files were not compiled here (no LaTeX installation on the development machine). A script checked braces,
  environments, special characters and non-ASCII characters.
- Estimated length: about 11,000 words including tables and listings, plus 18 figures. That is more than
  35 pages. If it is too long, the stage figures 01–06 can move to the appendix.

## Citations

The bibliography keys are not in the repository, so citations are placeholders:

- `\citeTBD{Author, Year}`, printed in red: the work is already in the draft bibliography (Cockburn 2005; Nair 2019;
  Mittelbach et al. 2024; PDF Association PDF/UA Technical Working Group 2021a; veraPDF Consortium 2026;
  Kumar et al. 2025; World Wide Web Consortium 2014, 2023b, 2026).
- `\citeNEW{...}`, printed in orange: a bibliography entry is still needed (uv by Astral, LiteLLM by BerriAI, FastAPI,
  Typer).

## Points the author must check

- **Table `tab:dr` (DR1–DR12).** The draft refers to DR1–DR12 and groups them, but its table was missing. The table is
  reconstructed from the draft text and the implementation. Check the wording and numbering against the original list.
- **Section and figure references to other chapters** (Table 3, Table 4, Figure 2, Sections 2.2.4, 2.2.5, 2.4, 2.5.1)
  follow the numbering of the draft version 58 (checked 2026-11-14).
- **Section 2.2.4 of the draft** says that evaluation criteria, scales and aggregation are defined in Chapter 5; in this
  text they are in Section 4.3.4 (Scoring System).
- **Version control:** the draft outline names GitLab; the repository's remote is GitHub, and the text says GitHub.
- **Planned vs implemented (Table `tab:planned-actual`):** reasons come from the technology tests T1–T9, the pipeline
  benchmark and the decision register. For PAVE and Donut no decision is recorded; the table says so.
- The Docker container was tested on macOS only (D41, L-OPS-12). The text says so.

# Thesis chapter 5: System Evaluation

LaTeX text of chapter 5, written on 2026-11-17 from the result files of this repository and the scratch measurements of
that day (state of the code: pdfa11y 0.1.0; pdfeval 1.0.0, catalogue 1.5.0, scoring configuration 1.4.0).

## Files

| File | Content |
|---|---|
| `chapter5.tex` | `\chapter{System Evaluation}` with `\label{ch05:System Evaluation}`, introduction, `\input` of the five sections |
| `ch5_design.tex` | 5.1 Evaluation Design: evaluation questions E1–E8, corpus, instruments, procedure (comparison rule, statistics, repetitions) |
| `ch5_remediation.tex` | 5.2 Evaluation of Artifact 1: technology per step, GenAI contribution, routing, comparison with document-analysis tools (E6), final pipeline, robustness, efficiency, run-to-run variance, design requirements DR1–DR12 |
| `ch5_evaluation.tex` | 5.3 Evaluation of Artifact 2: deterministic checks (fixtures, mutations, veraPDF agreement, false alarms, blind spots), semantic judgements (two-model agreement, probes, repeatability), discrimination and cost, limits |
| `ch5_refinement.tex` | 5.4 Evaluation-Driven Refinement: the loop and its rules, refinements of both artifacts (adopted, reverted, rejected), risks |
| `ch5_findings.tex` | 5.5 Findings: answers to E1–E8, six main findings, threats to validity |

## Sources of the numbers

- Pipeline benchmark and technology tests: `docs/technology-benchmark.md`, `tests/Technology Testing/`.
- Tool comparison (5.2.4, 5.3.3): `tests/Technology Testing/benchmark/results/e6_tools_vs_pdfa11y.json`.
- Run-to-run variance (5.2.8, 5.3.2, table `tab:ch5-variance`): `tests/Technology Testing/benchmark/results/e7_variance.json`.
- Final pipeline (5.2.5): pdfeval reports of the `auto` batch of 2026-11-16 (summarised in the same JSON, config `auto`).
- Evaluator validation: `pdfeval/docs/evaluation-report.md`, `pdfeval/docs/validation/`, pdfeval ADR-0010 to 0015.
- Refinements: `docs/design-decisions.md` (D17, D28–D46), `docs/limitations.md`.

## Points the author must check

- Section 5.4 opens with design science research and cites `\citeNEW{Hevner et al., 2004}`; drop the sentence if the
  thesis does not use that framing.
- Table and section numbers of chapters 2 and 4 are referenced by `\ref` (chapter 4 labels) or by number (Table 3).
- 5.3.2 gives an estimated standard error of a mean difference (0.003 / 0.005) from the pooled SD of three documents;
  drop it if you prefer to report only measured spreads.
- The text was not compiled here (no LaTeX installation). Packages: as chapter 4 plus `multirow` (not used yet).

# Thesis chapter 6 (draft section): Operation and Scalability

Section written on 2026-11-20 for a chapter 6 whose title and other sections are not yet defined. There is no
`chapter6.tex` yet; the file is meant to be included with `\input{ch6_scalability}`.

| File | Content |
|---|---|
| `ch6_scalability.tex` | Operation and Scalability: current operating model on the university VM (one run at a time, order of arrival, key limits, shared GenAI budget), memory per run as the reason, common scaling approaches of online services, table `tab:ch6-scaling` with their state, ordered path towards larger-scale operation |

## Sources of the numbers

- VM settings (`PDFA11Y_WORKER_CONCURRENCY=1`, `PDFA11Y_RUN_TIMEOUT_S=1800`, 8 vCPU, 15 GB RAM): read on the VM
  2026-11-20; L-OPS-18.
- Queue order: `src/pdfa11y/infrastructure/db.py` (oldest queued run first). Key defaults: `src/pdfa11y/api/auth.py`.
- Memory per run: L-OPS-01, evaluation E8. Run times: evaluation E10, L-OPS-14. Shared GenAI budget: L-OPS-17, D27.

## Points the author must check

- The subsection on how online services scale describes general practice; it is not measured in this work and has
  three `\citeTBD` placeholders for sources.
- The memory of the permanent services ($M_{\text{base}}$) and parallel runs with RapidOCR were not measured; the text
  says so.

## Changes after the chapters were written (check before submission)

Chapters 4 and 5 describe the state of 2026-11-16/17. Since then (development log 2026-11-18 to 2026-11-21):
pdfeval catalogue 1.6.0 (UND-03-D2 honours ActualText, ADR-0016) and 1.7.0 (three new deterministic rules PER-09-D3,
PER-13-D3, UND-03-D3, 116 rules, ADR-0017); pdfa11y IR schema 1.2.0, 29 registered adapters (`word_spaces`), design
decisions D47–D54. Results in chapter 5 were measured with catalogue 1.5.0 and stay valid as such; counts in chapter 4
(113 rules, 27 adapters, IR 1.1.0, register D1–D46 in `ch4_environment.tex` now D1–D54) would need an update if the
chapter is meant to show the final state.
