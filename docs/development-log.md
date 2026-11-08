# Development log

Chronological record of significant development activities. Newest entries at the end.

**Sources for entries before 2026-11-08** (this log was started on 2026-11-08):
- dated entries in [design-decisions.md](design-decisions.md);
- [verification.md](verification.md);
- `pdfeval/docs/evaluation-report.md`;
- the technology test protocol;
- the benchmark protocol;
- git commits (`10db5bb` 2026-11-04, `96550bf` 2026-11-05);
- file modification times.

Where a date comes only from file times, it is marked "(file time)". Items without a recorded test result say so.

Entry format: changes · affected modules · purpose · implementation · decisions · tests · results · new limitations ·
thesis relevance.

---

## 2026-11-03 Initial implementation of pdfa11y

- **Changes.**
  - Modular monolith with stage ports and adapters, declarative YAML pipelines, engine with conditions, fallbacks,
    caching and snapshots.
  - Typed IR (schema 1.0.0).
  - Grounded extraction (pikepdf operators driving pdfminer).
  - Rule-based structure, existing-tag preservation, rule semantics.
  - Grounded writer with glyph-level splitting.
  - Independent structural checker, veraPDF integration, evidence-gated conformance gate.
  - GenAI adapters (alt text, LLM refinement, VLM page structure, semantic judge) with Anthropic and Ollama
    providers.
  - REST API, workers, SQLite, synthetic fixtures, experiment matrix.
- **Modules:** whole `src/pdfa11y/`.
- **Decisions:** D1–D12.
- **Tests and results:**
  - README commands run from a clean state on 2026-11-03/04, all exit codes 0;
  - 39 tests passed;
  - held-out fixture split and arXiv 1706.03762 processed ([verification.md](verification.md)).
- **Limitations noted then:** no live AI model; Tesseract `eng` only; formulas, TOC and PDF/UA-2 writing unsupported
  ([capabilities.md](capabilities.md)).
- **Thesis relevance:** design chapter (architecture, grounding invariant).

## 2026-11-04 Evaluation framework pdfeval, uniGPT, navigation, first real batch

- **Changes.**
  - Separate package `pdfeval` 1.0.0: 43 requirements from thesis Table 3, rules in ACT style, T/S/Q scoring,
    integrity check, HTML/JSON reports, mutation tests, validator comparison.
  - uniGPT provider (pdfeval ADR-0007; pdfa11y `unigpt_provider.py`).
  - Navigation links beyond conformance (D13, ADR-0008).
  - LiteLLM proxy as optional provider (D14, ADR-0009).
  - Deterministic PDF/UA-1 repairs after the first batch over the Test Files (D15).
- **Consent:** the author consented to sending Test Files to uniGPT (2026-11-04).
- **Tests and results:**
  - pdfeval 94/94 tests;
  - 42/43 mutations detected;
  - two models agree exactly on 32/37 items (`pdfeval/docs/evaluation-report.md`);
  - batch over Test Files: 2/13 without veraPDF UA-1 failures before D15 (D15 context).
- **New limitations:** semantic validity unknown without human reference (L-EVAL-06).
- **Commit:** `10db5bb` "accessibility + evaluation".

## 2026-11-05 Structural repairs, PDF/UA-2, footnotes, technology test

- **Changes.**
  - Caption placement, single Document root, PUA mapping, orphan MCIDs in forms (D16).
  - Standard by PDF version and PDF/UA-2 output (`ua2.py`, D17).
  - pdfeval `--depth quick|deep` (D18).
  - Footnote Lbl and Link + Ref, triggered by PAC findings on PerEpi (D19).
  - Technology test T1–T8 and the `response_format` fallback for uniGPT models (D20).
- **Results:**
  - 13 Test Files as PDF 2.0 copies: 6 fully PDF/UA-2 compliant, 7 fail only on missing figure alt (D17);
  - PerEpi footnotes: 21 notes, 20 with Lbl, 18 marks linked (D19).
- **Commit:** `96550bf` "evaluation".
- **Thesis relevance:** implementation (repairs), evaluation methodology (standard selection changes comparability
  of scores, D17).

## 2026-11-06 Technology pool, OCR alternatives, formulas, guide, public API

- **Changes.**
  - Region-based structure from external tools (OpenDataLoader, Docling, DocLayout-YOLO) in isolated environments;
    GPT/Gemini providers (D21).
  - EasyOCR, PaddleOCR, PP-DocLayout and the shared OCR text layer (D22).
  - lingua for language detection; correction of the T6b reading-order reference; Tika rejected; new pdfeval rule
    UND-03-D2 (D23).
  - Formula recognition (D24).
  - User guide in German (`ANLEITUNG.md`).
  - CLI copies remediated PDFs to `out/`.
  - Fix after the PAC 2024 error "Operator BDC not allowed in this current state": footnote isolation had opened
    a marked-content sequence inside a clipping path object (`re W* BDC n`). Regression test in `tests/test_footnotes.py`; the writer now
    checks the marked-content state before saving (`_check_content_state`, status `partial` on errors). No decision
    entry; the date comes from file times.
  - Public REST API with API keys (`api/auth.py`, file time 2026-11-06), deployed to a 1&1 server
    (`deploy/server/README.md`).
- **Results:** T9: VLM 5/5, PP-FormulaNet 4/5, PP-DocLayout 5/5 detection; D22 OCR: PaddleOCR CER 0.8 %.
- **New limitations:** L-LAY-01, L-LAY-02 (T6b).

## 2026-11-07 Pipeline benchmark (development phase and frozen final configuration)

- **Changes.**
  - Pre-registered protocol (`tests/Technology Testing/benchmark/PROTOCOL.md`), corpus definition, run, evaluation
    and analysis scripts.
  - Dev ablation over 21 configurations.
  - Code fixes from dev findings (protocol deviation 4):
    - Tesseract writes pdfa11y's own text layer from TSV;
    - default languages `deu+eng`, missing languages dropped;
    - engine falls back when an adapter crashes;
    - TOC/TOCI detection in rebuild mode;
    - empty P → artifact and TH promotion in preserve;
    - TH gets `Scope Column` in the writer.
  - Router revision:
    - R2 = uncaptioned figures or math-font characters, requiring LLM and VLM;
    - R2b; columns and tables no longer trigger hybrid.
  - OCR default PaddleOCR → Tesseract → none in `baseline`, `hybrid`, `auto`. Optional formula step in the baseline
    (`maybe_formulas`).
  - `execution_report.json`.
  - pdfeval default depth `quick` (author's request: one run by default, three only for an explicit deep analysis).
- **Tests:** 118 passed (pdfa11y) after freezing the configuration.
- **Results (dev):** see [technology-benchmark.md](technology-benchmark.md) sections 5.1–5.2, for example
  preserve T 0.926 → 0.973 and baseline role F1 0.597 → 0.839 after the fixes.

## 2026-11-08 Benchmark evaluation and report; documentation restructuring

- **Changes.**
  - Holdout, control, variant and extended runs evaluated.
  - `final_analysis.py` (router oracle and regret, control self-reference, paired statistics).
  - Report [technology-benchmark.md](technology-benchmark.md).
  - Decision D25 and proposals P1–P3.
  - Protocol deviation 5.
- **Results:** `hybrid` 13/14 compliant vs `baseline` 4/14; router hit rate 12/14; `llm_refine` not confirmed on the
  holdout.
- **Tests:** pdfa11y 118 passed; pdfeval 109 passed.
- **Documentation:**
  - New: `README.md` (index), `technology-stack.md`, `processing-pipeline.md`, `implementation.md`,
    `accessibility-requirements.md`, `limitations.md`, `development-log.md`, `research-notes.md`.
  - Rewritten: `architecture.md`, `evaluation.md`.
  - Renamed: `decisions.md` → `design-decisions.md`, with a register.
  - Added `CLAUDE.md` with the documentation maintenance rule.
- **New findings:** identifier collision between internal and thesis catalogues (L-EVAL-04); abbreviation expansion
  only infrastructure (L-SEM-09); public server lags behind (L-OPS-04).
- **Thesis relevance:** results and discussion chapters.
