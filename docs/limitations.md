# Known limitations

Status: 2026-11-08. Each entry has an identifier so that the thesis, issues and later entries can refer to it.
**Observed** means seen in a run, test or measurement, with the evidence given. **Design limit** means a scope boundary
of the implementation that follows from the code, not from a failure. Hypotheses are marked as such. Resolved entries
are kept for the development history.

Evidence abbreviations:
- **TB** = [technology-benchmark.md](technology-benchmark.md);
- **Dn** = entry in [design-decisions.md](design-decisions.md);
- **T1–T9** = technology tests in `tests/Technology Testing/`.

## 1. Layout and structure analysis

| ID | Description | Component | Conditions | Observed impact | Evidence | Mitigation | Status |
|---|---|---|---|---|---|---|---|
| L-LAY-01 | Line building joins words across a narrow column gutter, so XY-cut finds no vertical cut | `layout/pdfminer_layout.py`, `xycut.py` | Gutter < 1.2 em (`col_gap_em`) | Erstsemester page 8: reading-order score 0.76 (Docling 0.91) | T6b, D23 | none | open |
| L-LAY-02 | Vertical text is read backwards as single letters | layout | Text rotated 90° within an upright page | Erstsemester page 32 | T6b | none | open |
| L-STR-01 | Borderless tables are not detected | `structure/rule_based.py` (pdfplumber lines strategy) | Tables without ruling lines | Tables become paragraphs; ISCED (rebuild): 4 tables written as 70 P | TB 7.2 | `preserve` keeps existing tables; external detectors exist but lost overall | open |
| L-STR-02 | Complex table headers (`/Headers` IDs, multi-level headers) are not produced | `rule_based._table`, writer | Tables with spanning or multi-row headers | not measured | code | Scope attributes only | design limit |
| L-STR-03 | Heading levels are offset by one against third-party references (document title as H1, chapters as H2) | `rule_based.classify`, `tree_ops.normalize_heading_levels` | Documents whose reference tags chapters as H1 | Heading-level accuracy 0.0 against Beispiel and PerEpi references; heading F1 not affected | TB 7.2 | none; consistent convention | open (convention) |
| L-STR-04 | Rebuild drops structure that heuristics cannot see: notes, bibliography entries, asides | rule-based structure | Already tagged documents rebuilt from scratch | Control PerEpi rebuilt: not veraPDF-compliant (2 rules; pdfeval PER-01 fails), role F1 0.94 vs 0.97 with preserve | TB 7.1 | Router R1 routes usable tags to `preserve` | mitigated |
| L-STR-05 | `preserve` does not repair defective lists or tables inside a usable tree | `existing_tags`, writer preserve mode | Usable tree with list defects | Fixtures `tagged_memo`/`tagged_partial`: preserve T 0.909/0.939 vs rebuild 0.979/0.985 | TB 7.3 | proposal P3 | open |
| L-STR-06 | Preserve refuses documents whose tree is not usable (any untagged visible glyph, dangling MCIDs, non-standard roles, < 99 % tagged pages) | `pikepdf_parser._check_parent_tree` | Typical Office exports with partial tags | 11 of 14 main documents refused | TB 7.2 | auto routes them to rebuild | design limit |
| L-STR-07 | Text inside Form XObjects and text with non-identity CMaps cannot be split per glyph | `content_tagger._split_text_op` | Shared operators in forms or CJK-style CMaps | Majority owner receives the operator; affected element may be dropped (warning) | D3; arXiv run, [verification.md](verification.md) | warning in `write_mapping.json` | design limit |

## 2. Semantic enrichment and GenAI

| ID | Description | Component | Conditions | Observed impact | Evidence | Mitigation | Status |
|---|---|---|---|---|---|---|---|
| L-SEM-01 | Without a VLM, figures without caption get no alternative text | `rule_semantics` | baseline, or no consent | Most frequent remaining veraPDF failure (7.3); holdout baseline non-compliant on 6/8 for this reason | TB 8.1 | hybrid / preserve with VLM | design limit |
| L-SEM-02 | LLM reading-order proposals are mostly rejected | `ai/stage_adapters.py::LLMStructureRefiner` | Every hybrid run | 98 of 110 proposals rejected as non-permutations in `fh_hybrid`; `llm_refine` brings no measurable gain on the holdout (3 : 3 : 2) at +68 s per document | TB 8.2, 8.3 | proposal P1. **Hypothesis (untested):** the prompt lists only P/Caption/heading blocks of a chunk, but asks for an order of all top-level blocks of the page | open |
| L-SEM-03 | LLM role change can be wrong | `llm_refine` | Single-paragraph documents | Titel: the only paragraph became a heading, role F1 1.0 → 0.0 | TB 8.2 | confidence threshold 0.7 | open |
| L-SEM-04 | VLM page structure is worse than rules | `vlm_page_structure` | `image_first` | dev: T 0.930 vs 0.946, order 0.889 vs 0.941, 134 s | TB 5.1 | not used by default | open (rejected) |
| L-SEM-05 | GenAI output is not reproducible | all GenAI adapters | remote models | Variance not measured in the benchmark (one run per configuration); semantic scores of identical structure varied by up to ±0.05 on dev | TB 11 | ledger with model and prompt hash; `--depth deep` in pdfeval | design limit |
| L-SEM-06 | Formula detection runs on every document with figures | `pipeline/engine.py::_condition("maybe_formulas")` | baseline, hybrid | Baseline median 8.1 → 33.7 s on dev; formulas found only in GPT.pdf (1 of 14 documents) | TB 5.2, P2 | none | open |
| L-SEM-07 | Formula support measured on one document only | `formula_recognition` | – | VLM 5/5, PP-FormulaNet 3/5 exact on GPT.pdf | T9, TB 6 | cross-check flags disagreement | open (evidence limit) |
| L-SEM-08 | Spoken formula text from rules is literal ("open paren … close paren") | `latex_speech.py` | baseline formulas | not measured | code | `needs_review` flag | design limit |
| L-SEM-09 | Abbreviation expansions are never produced | IR `Element.expansion` (writer writes `/E`) | – | UND-04 not remediated | code | none | open |
| L-SEM-10 | Missing word spaces in the source are not repaired | layout, writer | Source PDFs that position words without a space character | UND-03-D2 0.5–3.2 % on some outputs | D23 | none (ActualText proposed in D23) | open |
| L-SEM-11 | uniGPT is the only provider used for remediation results | `adapters/ai/*` | – | Anthropic, OpenAI, Gemini, Ollama paths are tested only against stand-ins | [technology-stack.md](technology-stack.md) §5 | – | evidence limit |

## 3. PDF writing and remediation

| ID | Description | Component | Conditions | Observed impact | Evidence | Mitigation | Status |
|---|---|---|---|---|---|---|---|
| L-WR-01 | Fonts that are neither embedded in the file nor installed cannot be embedded | `ua_fixups._embed_missing_fonts` | Proprietary or missing fonts | GPT.pdf keeps PDF/UA-1 7.21.4.1 in all pipelines; pdfeval blocker PER-19 caps Q at 0.40 | TB 5.1, D15 | re-export from the source | design limit |
| L-WR-02 | ToUnicode recovery by the Mac glyph order is a hypothesis | `writer/tounicode.py` | Subset fonts without cmap/post names | Accepted only with OCR agreement ≥ 0.85, otherwise an ERROR issue | D15 | OCR verification | mitigated |
| L-WR-03 | Form fields get structure elements but no labels (`/TU`) | writer | Documents with widgets | GPT.pdf keeps form-widget rules on PDF 2.0 | D24 | none | open |
| L-WR-04 | OCR on rotated scanned pages is unsupported | `adapters/ocr/*` | Rotated scans | reported as unsupported | [capabilities.md](capabilities.md) | – | design limit |
| L-WR-05 | Password-protected PDFs are rejected | parser | Encrypted with user password | explicit error | code | – | design limit |

## 4. Operation and performance

| ID | Description | Component | Conditions | Observed impact | Evidence | Mitigation | Status |
|---|---|---|---|---|---|---|---|
| L-OPS-01 | PaddleOCR and PP-FormulaNet need 9–13 GB RAM | isolated Paddle environment | Scans; documents with formulas | Peak RSS 11–13.5 GB (scans), 8.7 GB (GPT.pdf) | TB 6.1, 10 | Tesseract fallback; Paddle disabled on the 3.8 GB server | design limit |
| L-OPS-02 | Hybrid is 2–3× slower than baseline | GenAI adapters | hybrid | +93 s per document on average | TB 8.2 | auto uses hybrid only where GenAI helps | accepted trade-off |
| L-OPS-03 | Public server runs without AI and without the heavy models | `deploy/server/` | – | Results on the server differ from local results for scans (Tesseract) and formulas | deploy/server/README.md | – | design limit |
| L-OPS-04 | The public server code was not updated after the benchmark changes | deployment | – | Server lags behind the local state of 2026-11-07 | [development-log.md](development-log.md) | `deploy/server/update.sh` | open |
| L-OPS-05 | S3 storage, PostgreSQL and Docker are provided but untested | infrastructure | – | – | [capabilities.md](capabilities.md) | – | untested |

## 5. Evaluation

| ID | Description | Component | Conditions | Observed impact | Evidence | Mitigation | Status |
|---|---|---|---|---|---|---|---|
| L-EVAL-01 | pdfeval PER-13 does not detect tables that disappeared | pdfeval | Rebuild of documents with tables | ISCED: rebuild scores higher T than preserve although 4 tables are lost | TB 7.2, protocol deviation 3 | Reported both views | open |
| L-EVAL-02 | PER-11-D2 counts formula labels "(1) …" as visual lists | pdfeval | Documents with numbered equations | Lowers hybrid T on GPT.pdf | TB 11 | none (pdfeval frozen during benchmark) | open |
| L-EVAL-03 | PER-14-D2 does not see untagged formula images | pdfeval | Formulas as images | Baseline without formula step gets "not applicable" instead of "fail" | D24 | none | open |
| L-EVAL-04 | Internal and thesis catalogues use the same IDs with different meanings | `config/requirements.yaml` vs pdfeval catalogue | Any comparison of `evaluation_report.json` with pdfeval | Risk of mis-citation (e.g. ROB-01, PER-20) | [accessibility-requirements.md](accessibility-requirements.md) §1 | Cite only the thesis catalogue | open |
| L-EVAL-05 | pdfeval and pdfa11y have the same author | – | – | Not an independent evaluation; independent are veraPDF, references and ground truth | TB 11 | – | design limit |
| L-EVAL-06 | Semantic scores are model judgements without human reference | pdfeval S | – | Agreement of two models 32/37 items; validity unknown | `pdfeval/docs/evaluation-report.md` | – | design limit |
| L-EVAL-07 | Small, opportunistic corpus; few references; synthetic scans; no PAC | benchmark | – | 14 main documents, 4 references | TB 11 | protocol, holdout | evidence limit |
| L-EVAL-08 | Fixture ground truth was not used in the benchmark | `run_matrix.py` | extended set | Only veraPDF and T for fixtures | protocol deviation 5 | – | open |
| L-EVAL-09 | Heading-level accuracy is not in the decision rule because of L-STR-03 | benchmark | – | – | TB 11 | – | design limit |

## 6. Documentation

| ID | Description | Status |
|---|---|---|
| L-DOC-01 | Several documents describe earlier states and are kept for history: [verification.md](verification.md) (39 tests, no AI), [capabilities.md](capabilities.md) (rows on Ollama, formulas, PDF/UA-2 and font embedding are outdated). The current state is in [technology-stack.md](technology-stack.md) and [processing-pipeline.md](processing-pipeline.md). | open |
| L-DOC-02 | The internal catalogue (`config/requirements.yaml`) still carries the note "reconstructed; align with thesis Table 3/4". | open |
| L-DOC-03 | Some project documents are in German (ANLEITUNG.md, technology-benchmark.md, the benchmark protocol, pdfeval docs); the rest is in English. | accepted |

## 7. Resolved limitations

| ID | Description | Resolved by | Date |
|---|---|---|---|
| R-01 | `vlm_page_structure` aborted the whole run when one page failed | per-page fallback to rules (D21) | 2026-11-06 |
| R-02 | Tesseract `deu` language data missing: `deu+eng` pipelines produced no OCR text | language data in `var/models/tessdata`; missing languages are dropped with a warning | 2026-11-07 |
| R-03 | OCR text layer without spaces between words | real space after every word (D23) | 2026-11-06 |
| R-04 | A crash of the primary OCR engine aborted the run despite a fallback | engine falls back on crash (`adapter_crashed`, D25) | 2026-11-07 |
| R-05 | PDF 1.7 files were scored with PDF/UA-2 in pdfeval (always failing 8.2.5.2-2) | standard by PDF version (D17) | 2026-11-05 |
| R-06 | URLs broken at a hyphen were linked with truncated targets | not linked, reported (D13) | 2026-11-04 |
| R-07 | Columns and tables routed to hybrid without measurable benefit | router R2 revised (D25) | 2026-11-07 |
| R-08 | No table of contents structure in rebuild mode (TOC F1 0) | TOC/TOCI detection; TOC F1 0.99 on Beispiel (TB 5.2) | 2026-11-07 |
