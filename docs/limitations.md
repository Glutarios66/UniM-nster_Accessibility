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
| L-SEM-04 | VLM page structure is worse than hybrid | `vlm_page_structure` | `image_first` | dev (gemma-4, before R-09/R-10/R-12): T 0.930 vs 0.946, order 0.889 vs 0.941, 134 s. 2026-11-08, 11 documents: claude-opus-5-5 T 0.958 and 10/11 compliant, gpt-5.5 T 0.957 and 9/11, against hybrid T 0.971 and 10/11; reading order on 3 reference documents better than rules and hybrid (0.941 / 0.936 vs 0.882 / 0.869), role macro F1 worse (0.28 vs 0.84 rules) | TB 5.1, TB 13 | not used by default | open (rejected) |
| L-SEM-12 | The page-region schema has no TOC role | `prompts.py` (`page-1.1`, unchanged in `page-1.2`), `regions.py` | `image_first`, documents with a table of contents | 0 TOC elements in all VLM runs vs 1 in rules/hybrid; contributes to role macro F1 0.25–0.28 on the reference documents | TB 13.3 | none; schema extension proposed | open |
| L-SEM-13 | Heading levels from page images are flat | `vlm_page_structure` | `image_first` | 147 H1 (gemma-4, gpt-5.5) and 101 H1 (Claude) vs 81 in rules on 11 documents; levels are assigned per page without document context | TB 13.3 | `normalize_heading_levels` only | open |
| L-SEM-14 | Borderless tables detected by a VLM get no cells | `regions.py` (`use_rule_tables`) | tables without ruling lines (ISCED) | detected table regions written as P with `table_without_cells`; the schema cannot return cells | TB 13.3 | none | open |
| L-SEM-15 | A wrong catalog `/Lang` is kept | `rule_semantics` (`lang.keep_existing`) | source PDFs whose `/Lang` does not match the text | Beispiel-Dokument: `/Lang en-DE`, text German (lingua `de`, confidence 1.0); only the warning `enrich.lang_conflict`. Alt texts in the page language are no longer translated to the wrong `/Lang` (D29), but the document `/Lang` stays wrong | batch 2026-11-12; D29 | Figure `/Lang` for alt texts (D29) | open |
| L-SEM-16 | Limits of the alt-text language check | `ensure_alt_language` (D29) | generated alt texts | alt texts under 4 words are not checked; a translation is checked for language and length only, not for meaning; the expected language is the document language, not the language of the surrounding passage | code, D29 | translation fallback keeps the original alt text with Figure `/Lang` | open |
| L-SEM-05 | GenAI output is not reproducible | all GenAI adapters | remote models | Variance not measured in the benchmark (one run per configuration); semantic scores of identical structure varied by up to ±0.05 on dev | TB 11 | ledger with model and prompt hash; `--depth deep` in pdfeval | design limit |
| L-SEM-06 | Formula detection runs on every document with figures | `pipeline/engine.py::_condition("maybe_formulas")` | baseline, hybrid | Baseline median 8.1 → 33.7 s on dev; formulas found only in GPT.pdf (1 of 14 documents) | TB 5.2, P2 | none | open |
| L-SEM-07 | Formula support measured on one document only | `formula_recognition` | – | VLM 5/5, PP-FormulaNet 3/5 exact on GPT.pdf | T9, TB 6 | cross-check flags disagreement | open (evidence limit) |
| L-SEM-08 | Spoken formula text from rules is literal ("open paren … close paren") | `latex_speech.py` | baseline formulas | not measured | code | `needs_review` flag | design limit |
| L-SEM-09 | Abbreviation expansions are never produced | IR `Element.expansion` (writer writes `/E`) | – | UND-04 not remediated | code | none | open |
| L-SEM-10 | Missing word spaces in the source are not repaired | layout, writer | Source PDFs that position words without a space character | UND-03-D2 0.5–3.2 % on some outputs | D23 | none (ActualText proposed in D23) | open |
| L-SEM-11 | uniGPT is the only provider used for the pipeline benchmark | `adapters/ai/*` | – | Anthropic (claude-opus-5-5), OpenAI (gpt-5.5) and Gemini (gemini-3.5-flash) ran live only in the image-first experiment of 2026-11-08 (TB 13); Gemini answered only 12 of 112 pages (free-tier quota, HTTP 429) and is not evaluated; Ollama is tested only against a stand-in | [technology-stack.md](technology-stack.md) §5 | – | evidence limit |

## 3. PDF writing and remediation

| ID | Description | Component | Conditions | Observed impact | Evidence | Mitigation | Status |
|---|---|---|---|---|---|---|---|
| L-WR-01 | Fonts that are neither embedded in the file nor installed cannot be embedded | `ua_fixups._embed_missing_fonts` | Proprietary or missing fonts | GPT.pdf keeps PDF/UA-1 7.21.4.1 in all pipelines; pdfeval blocker PER-19 caps Q at 0.40 | TB 5.1, D15 | re-export from the source | design limit |
| L-WR-02 | ToUnicode recovery by the Mac glyph order is a hypothesis | `writer/tounicode.py` | Subset fonts without cmap/post names | Accepted only with OCR agreement ≥ 0.85, otherwise an ERROR issue | D15 | OCR verification | mitigated |
| L-WR-03 | Form fields get structure elements but no labels (`/TU`) | writer | Documents with widgets | GPT.pdf keeps form-widget rules on PDF 2.0 | D24 | none | open |
| L-WR-04 | OCR on rotated scanned pages is unsupported | `adapters/ocr/*` | Rotated scans | reported as unsupported | [capabilities.md](capabilities.md) | – | design limit |
| L-WR-05 | Password-protected PDFs are rejected | parser | Encrypted with user password | explicit error | code | – | design limit |
| L-WR-07 | Glyph widths of the font dictionary that differ from the font program are not repaired | `writer/ua_fixups.py` | e.g. MnSymbol12 in Test PDFs/test2.pdf (pdfTeX): /Widths 819 vs 815.8 in the program | veraPDF 7.21.5-1 (4 checks) keeps the output non-compliant; PAC reports it as well (assumed, not checked) | 2026-11-10 analysis of test2 | none; aligning /Widths would shift glyph positions by fractions of a point | open |
| L-WR-08 | The tolerance for TOC link destinations is an own rule | `pikepdf_writer.TOC_DEST_*` | existing TOC links | PAC 2024 warns outside an unpublished tolerance; whether -2/+36 pt matches it is not checked (PAC runs only on Windows) | [PAC quality check](https://pac.pdf-accessibility.org/en/resources/quality-checks/toci-elements-are-correctly-linked-to-headings) | verify with PAC on the corrected outputs | open |
| L-WR-09 | Non-embedded standard Type 1 fonts (e.g. Helvetica in form-field appearances) are not repaired | `ua_fixups._embed_missing_fonts` (TrueType only) | GPT.pdf: Helvetica in a widget appearance on page 8 | veraPDF 7.21.4.1-1 keeps the output non-compliant | 2026-11-10 analysis of GPT.pdf | embedding a metric-compatible font with a licence that allows it would change the glyph shapes | open |
| L-WR-10 | Vector logos are recognised only in hybrid, and only single complex paths | `rule_based` `vector_logo_candidates` | baseline; logos made of many small paths over a photo; logos behind images | baseline keeps them as artifacts by design (a Figure without alt text fails 7.3); candidates over raster images are skipped (lehrreich p. 27) | D28 | – | design limit |

## 4. Operation and performance

| ID | Description | Component | Conditions | Observed impact | Evidence | Mitigation | Status |
|---|---|---|---|---|---|---|---|
| L-OPS-01 | PaddleOCR and PP-FormulaNet need 9–13 GB RAM | isolated Paddle environment | Scans; documents with formulas | Peak RSS 11–13.5 GB (scans), 8.7 GB (GPT.pdf) | TB 6.1, 10 | Tesseract fallback; Paddle disabled on the 3.8 GB server | design limit |
| L-OPS-02 | Hybrid is 2–3× slower than baseline | GenAI adapters | hybrid | +93 s per document on average | TB 8.2 | auto uses hybrid only where GenAI helps | accepted trade-off |
| L-OPS-03 | Public server runs without AI and without the heavy models | `deploy/server/` | – | Results on the server differ from local results for scans (Tesseract) and formulas | deploy/server/README.md | AI setup prepared in `deploy/server/litellm/` (D27), not deployed | design limit |
| L-OPS-04 | The public server code was not updated after the benchmark changes | deployment | – | 1&1 server lags behind the local state of 2026-11-07; the university VM runs the state of 2026-11-09 | [development-log.md](development-log.md) | `deploy/server/update.sh` | open |
| L-OPS-05 | S3 storage, PostgreSQL and Docker are provided but untested | infrastructure | – | – | [capabilities.md](capabilities.md) | – | untested |
| L-OPS-06 | Budget enforcement of the LiteLLM virtual key is not tested | `deploy/server/litellm/` | – | 2026-11-09 on the university VM: Docker Compose with Postgres runs, virtual key with budget 10 credits / 30 d created, spend of a hybrid run recorded (0.000564 credits, equal to the run's own figure); behaviour when the budget is exhausted not tested | [design-decisions.md](design-decisions.md) D27 | test on the server before opening AI to users | untested |
| L-OPS-07 | Users' own AI keys live only in the API process | `infrastructure/secrets.py`, `workers/worker.py` | API with own keys | Separate `pdfa11y worker` processes cannot run such jobs (503 at submission without embedded worker); a restart or `PDFA11Y_BYOK_TTL_S` loses queued keys and fails the runs; reruns with own keys are not supported; there is no per-user cost budget | D27, `tests/test_api_byok.py` | resubmit; per-run cap `PDFA11Y_MAX_COST_USD` | design limit |
| L-OPS-08 | The university VM is not reachable from the internet | `deploy/server/` (OpenStack project `d_pdf_accessibility`) | – | 2026-11-09 (ivv2-nat) and 2026-11-10 (cit-nat): Let's Encrypt could not contact the VM's IPv6 address; floating IPs (public IPv4) are disallowed by policy; reachable only from the university network | deploy/server/README.md | approval of "networks with publicly reachable addresses"; until then the 1&1 server stays the public instance, internal Caddy CA on the VM | open |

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
| L-EVAL-10 | Benchmark results of all region-based structure sources were measured with the table bug R-09 | benchmark configurations `s_opendataloader`, `s_docling`, `s_doclayout_yolo`, `s_paddle_layout`, `g_vlm` | Documents with ruled tables | Tables of these runs were written as P (e.g. Beispiel: 0 tables instead of 3 in `g_vlm`). Their verdict "lost against `rule_based`" (TB 5.1) is therefore biased against them for documents with tables; by how much is not measured. The same runs also predate R-12 (author artifacts in form XObjects; Erstsemester, db2516, db2518, db2522, db2632 contain such text) | 2026-11-08 analysis of `var/bench/runs/g_vlm/beispiel` | rerun of these configurations | open |
| L-EVAL-11 | Adaptive repeats leave low scores unchecked | pdfeval `--depth deep` (ADR-0010) | items whose first score is 0 or 1 | Their spread is not measured; an upward jump would go unnoticed. Validated on one document (13 items): with the top-score confirmation run, the same 2 unstable items were found as with 3 fixed runs, at 23 instead of 39 calls | `results/semantic_efficiency.json` | `--depth full` for validation runs | design limit |
| L-EVAL-12 | Semantic scores of config 1.2.0 are not directly comparable with 1.1.0 | pdfeval `quick` | – | Smaller sample (at most 3 items per rule) and prefilter; on 3 Test Files S moved by 0.000, −0.080 and +0.023, which mixes sampling and model variance (one run) | ADR-0010 | report `scoring_config_version`; compare only within one version | accepted trade-off |
| L-EVAL-13 | The deterministic prefilter is not validated on real documents | pdfeval `semantic.prefilter` | – | It did not trigger on the 3 validation documents; covered only by tests on synthetic fixtures | ADR-0010 | – | untested |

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
| R-09 | Region-based structure never matched a table region to the rule-based table cells (the `Table` element has no pages of its own), so detected tables were written as P (`table_without_cells`); after the match was fixed, cell spans outside the detector box were owned twice | page of a table taken from its cells; a matched table owns all its cell spans (`regions.py`, `stage_adapters._rule_tables`); regression test `test_image_first_table_region_gets_rule_cells` | 2026-11-08 |
| R-10 | Claude returned image boxes in pixels although 0-1000 was requested; in image-first, 26 of 44 regions on Beispiel stayed unaligned | provider attribute `bbox_units` (`pixels` for Anthropic), prompt `page-1.1` with the pixel size; values > 1050 read as pixels for other providers; after the fix 40 of 44 aligned | 2026-11-08 |
| R-11 | OpenAI gpt-5 models rejected requests (`max_tokens` unsupported); Gemini models were reported as unavailable (`models/` prefix in `/models`) | `OpenAIProvider.sampling_params`, `GeminiProvider.model_ids` (implementation.md §7) | 2026-11-08 |
| R-12 | Region-based structure gave text that the author had marked as /Artifact inside a form XObject to tagged regions; on Erstsemester every VLM run failed veraPDF 7.1-1/-2 (13 checks each), rules and hybrid did not | `regions.py`: the rule pass's artifacts for such text are taken over and reserved before regions are built (`form_artifacts_from_rules`); regression test `test_image_first_keeps_author_artifacts_in_form_xobjects`; Erstsemester rerun: Claude 0 failed rules, gemma-4 7.1 gone (TB 13.1) | 2026-11-08 |
| R-13 | A simple Type 1 font with an existing but incomplete ToUnicode kept unmappable codes (PAC: "Character in a text object cannot be mapped to Unicode"; veraPDF 7.21.7-1): wasy10 /blacksmiley in the table of Test PDFs/test2.pdf, 16 glyphs | `tounicode.repair_incomplete`: missing codes completed from glyph names present in the embedded program (AGL, `TEX_GLYPH_UNICODE`); tests in `test_fonts.py`; test2 rerun: 16 × U+263B, 7.21.7 gone | 2026-11-10 |
| R-14 | Existing TOC links of the source that missed their heading were kept unchanged (PAC 2024 quality check "TOCI elements are correctly linked to headings"): in test2 (LaTeX/hyperref) two links pointed to the bottom of the previous page, in test1 one link pointed about 100 pt above its heading; spaced TOC leaders (`. . .`) were not recognised | `navigation_links` marks them, `pikepdf_writer._retarget_toc_links` corrects destinations outside -2/+36 pt of the heading's top; leader pattern extended; test `test_existing_toc_links_are_retargeted_to_their_headings`. Reruns without AI: test2 2 of 18 corrected, test1 1 of 8, test6 0 of 20 | 2026-11-10 |
| R-15 | Path-painting operators without a current path were copied from the source (PAC: 'operator "f" not allowed in this current state', ISO 32000-2 Figure 9): WeasyPrint 68 writes "J j M f" / "... B" without a path, 393 times in Test PDFs/test5.pdf; pdfa11y wrapped each in its own Artifact sequence | `ua_fixups._fix_empty_paint` removes them and Artifact sequences that held only them (MCID sequences untouched); test `test_painting_without_path_removed`; test5 rerun: 0 state errors, all 25 pages pixel-identical to the source | 2026-11-10 |
| R-16 | File specifications of embedded files without /UF were copied from the source (PAC: "F" or "UF" key missing; veraPDF 7.11-1): GPT.pdf embeds sample_tone.wav with /F only | `ua_fixups._fix_filespecs` fills /UF from /F (or an ASCII /F from /UF) and adds /UF to /EF; test `test_embedded_file_specs_get_f_and_uf`; GPT.pdf rerun: 7.11 gone | 2026-11-10 |
| R-17 | Brochure TOCs (page number first, no leaders, linked entries) were tagged as P + Link | `rule_based` `toc_linked_entries` (D28); test `test_brochure_toc_with_leading_page_numbers`; Erstsemester 35 TOCI, GPT.pdf 11 TOCI (regression check 2026-11-11) | 2026-11-11 |
| R-18 | Logos drawn as one outlined vector path became artifacts ("unclassified vector graphic") | hybrid: VLM-confirmed vector logo candidates (D28); confirmed: university logo (Erstsemester, wissen), newspaper logo (wissen) | 2026-11-11 |
| R-19 | URLs broken at a hyphen inside a slug path were never linked (Erstsemester p. 24, PAC "Link in text does not have a Link element") | `_slug_hyphen` (D28, revises D13); tests in `test_navigation.py` | 2026-11-11 |
| R-20 | image-first alt texts were often in another language than the document (79 of 279 in stored runs) | prompt `page-1.2` names the document language; language check with translation or Figure `/Lang` (D29); info_plagiate after the change 5/5 German (before 2/2 English); corpus not re-measured | 2026-11-12 |
