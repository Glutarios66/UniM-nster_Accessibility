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
  - Architecture figures in `Architektur Grafiken/`: 12 figures (overview, stages 1–7 with 3a/3b and 5/5b,
    routing, GenAI integration), generated by `_build/build_figures.py` (standard library; Chrome headless for
    PDF/PNG). Content comes from the docs and was checked against the code (writer order, gate, router, gateway).
  - `GenAI Analyse.md` (German): GenAI compared with other technologies per sub-task of remediation and evaluation;
    compiled from TB, the pdfeval evaluation report and the decisions. No new measurements.
- **New findings:** identifier collision between internal and thesis catalogues (L-EVAL-04); abbreviation expansion
  only infrastructure (L-SEM-09); public server lags behind (L-OPS-04).
- **Thesis relevance:** results and discussion chapters.

## 2026-11-08 Image-first experiment with four VLMs

- **Changes.**
  - Live provider checks for OpenAI (gpt-5.5), Anthropic (claude-opus-5-5) and Gemini (gemini-3.5-flash), with the
    author's consent for Test Files in this experiment only.
  - Provider fixes: `OpenAIProvider.sampling_params` (`max_completion_tokens`, no temperature for reasoning models),
    `GeminiProvider.model_ids` (`models/` prefix), output-token floor for reasoning/thinking models (R-11).
  - Bounding-box convention per provider (`bbox_units`, prompt `page-1.1`, pixel guard; D26, R-10).
  - Region-based structure: table regions matched to rule tables and span-level single ownership (R-09); author
    artifacts in form XObjects taken over from the rule pass (R-12).
  - Benchmark tooling: `run_matrix.py` phase `vision` (configurations `v_gemma`, `v_openai`, `v_anthropic`,
    `v_gemini`), `vision_analysis.py` (excludes configurations with < 95 % VLM pages).
- **Results:** [technology-benchmark.md](technology-benchmark.md) section 13. Claude 10/11 compliant, T 0.958,
  3.70 USD; gpt-5.5 9/11, T 0.957, about 8.77 USD (estimate); hybrid 10/11, T 0.971. Gemini not evaluated (free-tier
  quota, 12 of 112 pages). Superseded runs moved to `var/bench/superseded/`.
- **Tests:** pdfa11y 122 passed (new: `test_image_first_table_region_gets_rule_cells`,
  `test_image_first_reads_unexpected_pixel_boxes`, `test_openai_and_gemini_request_parameters`,
  `test_image_first_keeps_author_artifacts_in_form_xobjects`).
- **Documentation:** technology-benchmark §13, GenAI Analyse §5, limitations (L-SEM-04, L-SEM-11, new L-SEM-12–14,
  L-EVAL-10, R-09–R-12), D26, implementation §5/§7/§15, processing-pipeline §3.4, evaluation §3.6/§6,
  technology-stack, research notes.
- **Thesis relevance:** discussion of GenAI for structure recognition; integration errors as a source of bias in
  model comparisons.

## 2026-11-08 AI keys for the public API (D27)

- **Decision of the author:** one uniGPT key for all users on the server; OpenAI, Anthropic and Gemini keys only as
  users' own keys, never on the server.
- **Changes.**
  - REST API: header `X-AI-Key` with `options.ai_provider` / `ai_model` on remediation, batch and compare jobs
    (`api/app.py::_byok`); `/capabilities` reports `own_ai_keys`.
  - `infrastructure/secrets.py` (in-memory vault, redaction); worker hands the key to the run's child process only
    (`workers/worker.py`); `AIGateway.call` redacts AI error texts; `gateway.BYOK_PROVIDERS`, `byok_env`.
  - Server setup for uniGPT behind LiteLLM: `deploy/server/litellm/` (Compose with Postgres, uniGPT-only config,
    `create_key.sh`, env templates); server README section.
  - `docs/api.md`, `openapi.json` regenerated; CLAUDE.md secret rule adapted.
- **Checks.** Local LiteLLM 1.105.3 with the server config, without Postgres: model info read, one uniGPT call
  without document content (77 tokens, 0.000077 credits). Budgets not tested (no Docker locally).
- **Tests:** pdfa11y 126 passed (new `test_api_byok.py`, 4 tests). One test first corrupted the shared test database
  by reading the SQLite file in-process (POSIX locks released on close); the scan now runs in a subprocess.
- **Documentation:** D27, architecture §2/§6/§7, implementation §12–15, api.md, limitations L-OPS-03/06/07,
  technology-stack, evaluation §3.6.

## 2026-11-09 University OpenStack VM

- **Changes (server, with the author's authorisation).**
  - OpenStack project `d_pdf_accessibility`: key pair `pdfa11y-deploy`, security group `pdfa11y-api`, volumes
    `pdfa11y-root` (45 GB gold) and `pdfa11y-data` (100 GB bronze), VM `pdfa11y-api` (`xlarge`, Ubuntu 24.04) on
    `ivv2-nat`. Own networks, routers and floating IPs are disallowed by the project's policy.
  - VM setup as on the 1&1 server, stricter: no root SSH, SSH only from the university network (OpenStack and ufw),
    fail2ban, unattended upgrades, additional systemd hardening, code read-only for the service, heavy models enabled
    (16 GB RAM).
  - `deploy/server/update.sh`: allowlist of transferred files, non-root user via sudo, default host `pdfa11y-uni`.
- **Checks.** Test run (`german.pdf`, `auto` → baseline, veraPDF compliant); 401 without key; only 22/80/443 exposed.
- **Finding.** The VM is not reachable from the internet (Let's Encrypt failed over IPv6; no public IPv4). The old
  1&1 server therefore stays in operation (L-OPS-08). Caddy uses its internal CA until the university approves
  public addresses.
- **AI (after the author's confirmation, same day).** Docker (Ubuntu packages), LiteLLM 1.105.3 and Postgres 16.4
  from `deploy/server/litellm/`; secrets generated on the VM, uniGPT key transferred over SSH stdin into
  `/etc/pdfa11y/litellm.env` (root, 600); virtual key `pdfa11y-api` (10 credits / 30 d, 60 rpm, uniGPT models only);
  per-run caps 0.25 credits / 2 USD. Live: `hybrid` on the Test File Beispiel_PDF-mit-Titel succeeded and was
  compliant, one gemma-4 call, 0.000564 credits in the run and in the proxy spend. Own-key validation 422 as expected.

## 2026-11-10 VM network change requested by university IT

- Project renamed to `u_pdf_accessibility` (supervisor as owner); the application credential kept working (same
  project ID).
- VM moved from `ivv2-nat` to `cit-nat` without downtime: new port `pdfa11y-cit` (security group `pdfa11y-api`)
  attached, configured by MAC in `/etc/netplan/60-cit-nat.yaml`, tested (SSH, HTTPS, outbound IPv4/IPv6, uniGPT),
  then the `ivv2-nat` port detached. New addresses `2001:4cf0:8:8010::3af` / `10.0.242.81`, host name
  `2001-4cf0-8-8010--3af.sslip.io`. Reboot test: network, volumes, API, Caddy, LiteLLM and Postgres came back.
- Public reachability tested again with Let's Encrypt over `cit-nat`: still not reachable from the internet
  (L-OPS-08); Caddy back on its internal CA.

## 2026-11-10 Cheaper semantic evaluation in pdfeval (scoring config 1.2.0, ADR-0010)

- **Motivation (measured):** the semantic evaluation cost a median of 30 calls and 0.046 credits per document in the
  benchmark, about three times the `hybrid` remediation (0.017).
- **Changes (pdfeval).**
  - Adaptive repeats for `--depth deep`: further runs only for scores at the pass boundary (2, 3) or confidence
    below 0.6; a top score 4 gets one confirmation run. `--depth full` keeps 3 fixed runs.
  - Runner in phases: deterministic rules and integrity first; GenAI skipped when a cap fixes Q (α·T ≥ cap),
    `q_status: capped`, override `--semantic-when-capped`.
  - Deterministic prefilter where a rubric names the case as level 0 (placeholder alt text in PER-01-S1/PER-02-S1,
    number-only heading in OPE-06-S1).
  - `quick` samples at most 3 items per rule.
  - Report: item `method`, `runs`, `borderline`; `scores.S_basis`; report schema 1.2.0; two new limitations on the
    compensatory Q and instance counting in T.
  - Optional `reasoning_effort` for OpenAI-compatible providers (off by default).
- **Validation:** 3 remediated Test Files, DeepSeek-V4-Flash, ≈ 0.24 credits (ADR-0010, `semantic_efficiency.py`).
  quick: db2516 79 → 51 calls; deep vs full: 23 vs 39 calls with the same 2 unstable items found; skipping would
  have saved 12 % of the benchmark's semantic calls; `reasoning_effort: low` saved 7 % credits at 87 % exact item
  agreement and stays off. The first adaptive rule (without confirmation of 4s) missed both unstable items; the
  confirmation run was added because of this.
- **Tests:** pdfeval 116 passed, pdfa11y 126 passed.
- **Documentation:** pdfeval ADR-0010 and README; evaluation.md §3.2/§3.6/§6; limitations L-EVAL-11 to L-EVAL-13;
  research notes.

## 2026-11-10 Incomplete ToUnicode of Type 1 fonts (PAC finding on test2)

- **Trigger:** PAC reported "Character in a text object cannot be mapped to Unicode" for the emojis in a table of
  `Test PDFs/test2.pdf` after `pdfa11y batch "Test PDFs/" -p auto`.
- **Cause:** pdfTeX wrote a ToUnicode CMap for `wasy10` (wasysym) without code 45 `/blacksmiley`, a name outside the
  Adobe Glyph List; 16 glyphs on page 7, already so in the source. None of the existing repairs applied (they only
  handle fonts without ToUnicode or PUA values). veraPDF showed the same as 7.21.7-1 (16 checks).
- **Change:** `tounicode.repair_incomplete` (called from `ua_fixups`). A first version also mapped 18 codes of a
  MnSymbol12 subset from its StandardEncoding names, although those glyphs are not in the subset; the repair now maps
  only codes whose glyph exists in the embedded Type 1 program (fontTools `t1Lib`) and skips fonts without a readable
  program.
- **Result (test2, `auto`, external AI off):** 16 × U+263B, no unmappable characters (pdfminer), 7.21.7 gone.
  Remaining veraPDF failures: 7.21.5-1 (MnSymbol12 widths, new L-WR-07), 7.3 (two figures without alt text, because
  the rerun had no AI), 5-1 (consequence).
- **Tests:** 3 new tests in `test_fonts.py`; pdfa11y 129 passed.
- **Documentation:** processing-pipeline (`tounicode.py` row), implementation, limitations (R-13, L-WR-07), figure 06.

## 2026-11-10 Existing TOC links that miss their heading (PAC "TOCI" warning)

- **Trigger:** PAC 2024 warned often that "TOCI" elements link to an incorrect destination.
- **Analysis (PAC documentation and own measurement):** PAC matches a TOCI to the heading with the same text and warns
  for whole-page destinations or coordinates outside a tolerance; it skips links without a GoTo action. pdfa11y's own
  TOC links already pointed 6 pt above the heading, but existing source links were kept as they were. test2
  (hyperref): two links on the bottom of the previous page; test1: one link about 100 pt above its heading; test6:
  all within a few points. LaTeX's spaced leaders (`. . .`) were not recognised as TOC lines.
- **Change:** `navigation_links` marks existing TOC links with their heading (`nav_kind = "toc_existing"`, also for
  links the structure stage already placed under a TOCI); `pikepdf_writer._retarget_toc_links` resolves the
  destination (explicit or named) and corrects it when it misses the heading (other page, whole page, outside
  -2/+36 pt); a corrected link gets a GoTo action and a structure destination. `_structure_destinations` now
  resolves named destinations (a first version crashed on them). TOC leader pattern accepts `. . .`.
- **Result (reruns without AI):** test2 18 checked, 2 corrected; test1 8 checked, 1 corrected; test6 20 checked,
  none changed. test1 and test6 stay veraPDF-compliant. PAC itself was not rerun (Windows only).
- **Tests:** new navigation test; pdfa11y 130 passed.
- **Documentation:** processing-pipeline, implementation, limitations (R-14, L-WR-08), figure 04.

## 2026-11-10 Painting operators without a path (PAC parsing error on test5)

- **Trigger:** PAC reported 'Error while parsing the document: operator "f" not allowed in this current state' for
  `Test PDFs/test5.pdf` (no AI for this file).
- **Cause:** the source (WeasyPrint 68.0, creator "ChatGPT") contains 393 path-painting operators without a path
  (`J j M f`, `J j M B`); pdfa11y copied them and wrapped each in an Artifact sequence. Not caused by pdfa11y.
- **Change:** `ua_fixups._fix_empty_paint` removes painting operators that have no current path (they paint nothing)
  and Artifact/BMC sequences without MCID whose whole content was such an operator; MCID sequences keep their markers.
- **Result (test5, `auto`, external AI off):** 393 operators and 393 empty Artifact sequences removed, no state errors
  left, all 25 pages pixel-identical to the source. Remaining veraPDF failures: 7.3 (one figure without alt text,
  no AI) and 5-1 (consequence).
- **Tests:** new test in `test_ua_fixups.py`; pdfa11y 131 passed.
- **Documentation:** processing-pipeline (`ua_fixups.py` row), implementation, limitations (R-15), figure 06.

## 2026-11-10 Embedded-file names (PAC finding on GPT.pdf)

- **Trigger:** PAC reported '"F" or "UF" key missing in file specification' for embedded files in GPT.pdf after
  `pdfa11y batch "Test Files/" -p auto`.
- **Cause:** the source embeds `sample_tone.wav` in the EmbeddedFiles name tree with /F only; pdfa11y copied it.
  veraPDF: 7.11-1 (2 checks).
- **Change:** `ua_fixups._fix_filespecs` completes /F and /UF of every file specification with /EF (direct or
  indirect, name tree, annotations, /AF) from each other and adds /UF to the /EF dictionary.
- **Result (GPT.pdf, `auto`, external AI off):** /UF = "sample_tone.wav", 7.11 gone. Remaining: 7.21.4.1 (Helvetica,
  a non-embedded Type 1 font in a form-field appearance; new L-WR-09) and 5-1.
- **Tests:** new test in `test_ua_fixups.py`; pdfa11y 132 passed.

## 2026-11-11/12 Brochure structure: TOC, logos, wrapped URLs (D28)

- **Trigger:** Erstsemester (brochure): logo on p. 1 not a Figure, TOC on p. 3 not a TOC, `www.asta.ms/...` on p. 24
  without a Link (PAC). The author asked for more GenAI where it cannot make results worse.
- **Changes.**
  - `rule_based`: TOC from lines with a leading page number and an internal source link (`toc_linked_entries`);
    vector logo candidates (`vector_logo_candidates`, set by `llm_refine`), no text, no caption, not over photos.
  - `genai_alt_text`: candidates kept only with a VLM alt text (confidence >= 0.7, not decorative); otherwise
    `revert_candidate`; writer safety net `_revert_unconfirmed_candidates`.
  - `navigation_links`: slug-hyphen URLs (`url_slug_hyphen`); TOCI entries with the page number first are matched by
    title for the existing-link check.
  - Benchmark: phase `regress` (`xb_off/xb_on/xh_off/xh_on`, generated off-variants of baseline/hybrid),
    `regress_analysis.py`.
- **Bugs found on the way:** (1) the new candidate branch had moved the reservation of vector-cluster graphics and
  label text out of the cluster branch; IR validation failed on Erstsemester and lehrreich in both variants (the
  first measurement was discarded, `var/bench/superseded/regress_reservation-bug/`); fixed, test added that fails on
  the old code. (2) A decorative shape behind photos was "confirmed" with an alt text describing the photos
  (lehrreich p. 27); candidates over raster images are excluded, test added; three runs repeated
  (`var/bench/superseded/regress_logo-over-photo/`).
- **Result:** no document worse in compliance, failed veraPDF rules or T (14 documents, baseline and hybrid);
  details in D28 and `results/regress.json`.
- **Tests:** pdfa11y 141 passed.
- **Documentation:** D28, D13 note, processing-pipeline, implementation, evaluation, limitations (R-17-R-19,
  L-WR-10), figures 03a/04.


## 2026-11-12 Alt text in the document language (D29)

- **Trigger:** question of the author in which language alt texts are generated. A scan of the stored runs showed
  that image-first alt texts were often in English in German documents; `genai_alt_text` was not affected.
- **Changes.**
  - `vlm_page_structure`: document language in the user text (`page-1.2`, `prompt_language`, Decision
    `vlm.prompt_language`).
  - `genai_alt_text` and `vlm_page_structure`: `ensure_alt_language` checks every generated alt text with lingua
    (`alt_language_mismatch`); clearly another language → one text-only translation (`alt-lang-1.0`), used only if
    verified; otherwise Figure `/Lang`. No translation when the alt text matches the page text and only the catalog
    `/Lang` differs (Beispiel-Dokument, `/Lang en-DE` over German text).
  - Benchmark: `alt_language_scan.py` → `results/alt_language.json` (no AI calls).
- **Result:** see D29 and evaluation.md.
- **Tests:** pdfa11y 146 passed.
- **Documentation:** D29, processing-pipeline, implementation, technology-stack (prompt versions), evaluation,
  limitations (L-SEM-15, L-SEM-16, R-20), research-notes.

## 2026-11-12 Standard fonts: Liberation substitute (D30)

- **Trigger:** GPT.pdf failed PDF/UA-1 only because of a non-embedded Helvetica in a form-field appearance
  (7.21.4.1). The author asked for a general fix.
- **Changes.**
  - New `adapters/writer/std_fonts.py`; bundled Liberation Fonts 2.1.5 (`src/pdfa11y/resources/fonts`, SIL OFL
    1.1, README with source and SHA-256).
  - `ua_fixups._embed_missing_fonts`: standard Type 1 fonts → `_embed_standard`; TrueType Arial/Times New
    Roman/Courier New fall back to Liberation when no installed font matches; AcroForm `/DR` fonts are copied
    before the change (`_dr_font_objgens`).
  - Requirement ID of `write.font_not_embedded` corrected from ROB-05 (conformance identification) to ROB-04 (fonts
    embedded) in the internal catalogue.
  - `services._rerun_inputs`: stage names with an underscore (`text_recovery`) were parsed as `text`; every
    `pdfa11y rerun` of a run with a text-recovery snapshot failed with `'text' is not a valid Stage`. Fixed.
  - Tests: three in `test_fonts.py`, one in `test_pipelines.py`; the evidence-gated claim test now disables the
    substitutes; the navigation rendering test disables them as well (it checks links, not fonts).
- **Result:** GPT.pdf compliant in `baseline`; no Test File worse (D30).
- **Documentation:** D30, licensing, technology-stack, processing-pipeline, implementation, evaluation, limitations
  (R-21, L-WR-11, L-WR-01), accessibility-requirements (PER-19), research-notes.

## 2026-11-12 Table experiment on GPT.pdf (TB 14)

- **Trigger:** PAC showed two tables on p. 4 of GPT.pdf as single P. The author asked for a comparison of the
  document-analysis tools and of uniGPT models, on GPT.pdf only.
- **Added (experiment only, no pipeline change):** `tests/Technology Testing/benchmark/tables/` with the reference
  (`gt_gpt.json`), `docling_tables_runner.py`, `paddle_tables_runner.py` and `table_bench.py`; outputs in
  `var/bench/tables/`, result `results/tables_gpt.json`.
- **Result:** rules/pdfplumber/OpenDataLoader 1-2 of 5 tables; PaddleOCR 4/5; Docling TableFormer 5/5 (no merged
  cells); gemma-4-31B-it and DeepSeek-V4-Flash 5/5 with cell accuracy 1.0, header F1 1.0, merged cells 2/2; one
  false positive (p. 7) for all of them. Details in TB 14.
- **Notes:** uniGPT exposes only 7 models to the API key (Qwen, Muse-Glimmer, mistral-small-4, medgemma and the
  external models: HTTP 403; Apertus-8B listed but HTTP 400). Running the scripts surfaced: PDFium segfaults when
  pages are rendered from several threads (renders now done first); `settings` read `.env` from the current
  directory only.
- **Documentation:** technology-benchmark §14, technology-stack, evaluation, limitations (L-SEM-17, L-EVAL-14),
  research-notes.

## 2026-11-12 LLM tables in hybrid and a pdfeval check for untagged tables (D31)

- **pdfa11y:** new optional step `genai_tables` (`adapters/ai/tables.py`, prompt `tables-1.0`) in `hybrid` after
  `llm_refine`; checks and drawn cue as in processing-pipeline §3.3a; registry entry; pipeline YAML; 4 tests in
  `test_genai.py`.
- **pdfeval:** rule PER-13-S2, task `tables_tagged` (page selection by side-by-side text outside Table elements,
  bundles of 4 pages), catalogue 1.2.0, ADR-0011; fixture builder `table(as_paragraphs=True)`; 3 tests.
- **Benchmark:** configs `tt_off`/`tt_on`, phase `regress_tables`, `pipelines/x_tab_off.yaml`;
  `regress_analysis.py --set tables`.
- **Result:** GPT.pdf 5/5 tables (cell accuracy 1.0), veraPDF compliant; PER-13-S2 0.125 → 0.5. Regression: 11 of 14
  documents comparable, GPT.pdf better, 10 identical. lehrreich `tt_on`, wissen and plagiate pending (benchmark
  total cap of 2.0 credits reached; see D31).
- **Also fixed:** stale documentation of the pdfeval catalogue (111 → 113 rules; scoring config 1.2.0), figure 09
  (prompt `page-1.2`, two rows of adapters).
- **Tests:** pdfa11y 154 passed, pdfeval 119 passed.
- **Documentation:** D31, ADR-0011, processing-pipeline §3.3a, pipelines, architecture, implementation,
  accessibility-requirements (PER-13), evaluation, limitations (L-SEM-17, L-EVAL-15, R-22), research-notes,
  technology-stack, pdfeval README; figures 00, 03a, 03b, 04, 09 regenerated.
- **Addendum 2026-11-13:** benchmark total cap raised 2.0 → 2.3 credits by the author; lehrreich `tt_on` repeated
  (valid, identical to `tt_off` in all compared measures); wissen `tt_on` again budget-limited and moved to
  `superseded`; plagiate not run. 12 of 14 documents comparable, none worse. Cost finding: `genai_tables` raised the
  AI cost of the 12 documents from 0.177 to 0.407 credits (L-OPS-09); a cue-first page filter would cut the calls
  from 99 to 35 (simulation, not implemented).
- **Addendum 2026-11-13 (cue first):** `genai_tables` sends a side-by-side page only if a ruling line or fill spans
  ≥ 60 % of one of its bands (`cue_first`, `_band_has_cue`); the first `tt_on` series was superseded; final series:
  14 of 14 documents comparable, none worse, GPT.pdf better; AI cost +58 % instead of +130 % (L-OPS-09 mitigated).
  `regress_analysis.py` now excludes runs whose AI budget ran out (`budget_limited`). Benchmark cap: author approved
  about 0.4 credits more (`run_matrix.py` TOTAL_CAP 2.39 counted). Tests: pdfa11y 155 passed.

## 2026-11-13 Long descriptions of complex figures (D32)

- **Trigger:** pdfeval judged the alt text of the Gantt chart in the Abschlussbericht PerEpi (p. 9) as too general;
  the author asked for structured text alternatives for complex figures.
- **Changes:** new optional step `genai_long_description` (`adapters/ai/long_description.py`, prompts
  `LONGDESC_*`, `longdesc-1.2`) in `hybrid` and `preserve`; registry; figures 00, 04, 09; 2 tests in
  `test_genai.py`; the hybrid pipeline test's scripted provider answers the new classification prompt.
- **Measured:** whole image vs. strips vs. agreement vs. majority on the Gantt chart (D32); end to end: 23 work
  packages, 20 period values all correct, 7 connections correct; pdfeval PER-01-S1 0.75 → 1.0, PER-02-S1 unchanged
  at 0.5.
- **Operational note:** the laptop slept several times on battery (caffeinate -s only holds on AC power), which
  stalled runs and tests; no effect on results, only on duration.
- **Tests:** pdfa11y 157 passed.
- **Documentation:** D32, processing-pipeline, pipelines, architecture, implementation, technology-stack,
  accessibility-requirements (PER-02), evaluation, limitations (L-SEM-18), research-notes.

## 2026-11-13 Mixed-language paragraphs (D33) and contrast repair (D34)

- **Trigger:** pdfeval findings on GPT.pdf: p. 2 German passage without `/Lang` (the whole paragraph was `tr`);
  p. 9 low contrast and colour-only meaning.
- **D33:** `rule_semantics._split_languages` (line-wise lingua, confirmed runs → Span with `/Lang`); test in
  `test_langdetect.py`; dry run over 14 Test Files: 5 splits.
- **D34:** new `contrast_repair` (`adapters/enrich/contrast.py`) in baseline, hybrid, image_first; IR
  `TextSpan.fill_override`; writer `_color_overrides`, `tag_page(color_overrides=…)`; 4 tests in `test_contrast.py`.
  A first version moved white text towards black on mid-tone fills (wrong direction, found in the corpus run);
  fixed to move only away from the background. GPT.pdf: PER-18-D1 fail → pass, integrity passed.
- **Not done:** colour-only meaning (PER-17) cannot be repaired without inventing meaning.
- **Tests:** pdfa11y 162 passed.
- **Documentation:** D33, D34 (D13 revised), processing-pipeline, pipelines, architecture, ir, implementation,
  accessibility-requirements (UND-01, PER-17, PER-18), evaluation, limitations (L-SEM-19, L-WR-12), research-notes.

## 2026-11-13 pdfeval integrity without colour-only changes (ADR-0012)

- pdfeval `integrity.colour_only_split` (ink masks per 16-px block, 1-px neighbourhood); per page
  `colour_only_ratio`, `shape_change_ratio`; switch `ignore_colour_only_changes`; scoring config 1.3.0.
- Reason: contrast repair (D34) changes pixels but not content; a recoloured block would have capped Q at 0.40.
- Not done (deliberately): recolouring white text on mid-tone fills to dark; it changes the design and its effect is
  not provably better.
- Tests: pdfeval 120 passed (1 new).

## 2026-11-13 Document title from the cover (D35)

- **Trigger:** lehrreich had the title "Geowissenschaften LEHR- Wirtschaftswissen- schaftliche Fakultät" (hybrid;
  "Vorwort" in baseline).
- **Change:** `rule_semantics.cover_title` (display type on page 1 + adjacent subtitle) before the first H1;
  `_coherent_heading` rejects an H1 that mixes very different sizes; test in `test_langdetect.py`.
- **Result:** lehrreich "LEHRREICH – Einblicke in die 16 Fachbereiche"; wissen "wissen – leben"; the other 12 Test
  Files unchanged (dry run).
- **Tests:** pdfa11y 163 passed.
- **Documentation:** D35, processing-pipeline, implementation, accessibility-requirements (OPE-04), evaluation.

## 2026-11-13 PAC abort on wissen: `/Tabs` values outside the PDF version (D36)

- **Trigger:** PAC 2024 aborted on the wissen output with "The given key was not present in the dictionary"; the other
  outputs opened.
- **Analysis:** scripts checking structure references, ParentTree/MCIDs, resource names, fonts, destinations, XMP and
  annotations found nothing; the only property unique to wissen among the 14 Test Files is `/Tabs /W` (PDF 2.0
  value) in a PDF 1.7 file. The writer replaced it only on the 7 pages with annotations; 4 pages kept `/W`.
- **Change:** `pikepdf_writer._document_level` also sets `/S` on pages whose `/Tabs` value is not defined for the
  file's PDF version; counter `tabs_invalid_for_version_fixed`; `tests/test_writer_tabs.py` (2).
- **Open:** cause confirmed only by PAC (L-WR-13); test copy with only `/Tabs` changed:
  `out/pac_test/wissen_leben_10_2026_tabsS.pdf`.
- **Tests:** pdfa11y 165 passed.
- **Documentation:** D36, processing-pipeline, implementation, accessibility-requirements (OPE-08), evaluation,
  limitations (L-WR-13), research-notes.

## 2026-11-13 PAC abort on wissen: `/Tabs` hypothesis falsified

- PAC aborted with the same message on `out/pac_test/wissen_leben_10_2026_tabsS.pdf` (only `/Tabs` changed) and on a
  new baseline output with D36. D36 stays as a validity fix; the PAC abort is tracked in L-WR-13.
- Stack trace (obfuscated): `Dictionary.get_Item` below two mutually recursive methods with a Boolean argument, i.e.
  during a tree traversal.
- Further checks without finding: MCIDs referenced by the structure tree vs. MCIDs in the content (both directions),
  `/P` pointers, duplicate elements. Features unique to wissen among the 14 outputs: `/Metadata /MC1 BDC` (property
  list with an XMP stream) and `/TextClip BMC`, nested in `/PlacedPDF` around the Figure on p. 11.
- PAC bisection variants (render pixel-identical on p. 11): `out/pac_test/A_ohne_Metadata-BDC.pdf`,
  `B_ohne_TextClip.pdf`, `C_ohne_Metadata_TextClip_PlacedPDF.pdf`, `D_Original_unveraendert.pdf`.
- **Result (2026-11-13):** PAC aborted on all four variants, including the unmodified, untagged original. The abort
  is caused by the input as PAC reads it, not by pdfa11y. Author's decision: no change to the structure or content to
  work around it; L-WR-13 marked external. D36 (`/Tabs` validity) stays.

## 2026-11-14 Contradicted catalog language corrected (D37)

- **Trigger:** batch_2026-11-13_231434: Beispiel-Dokument_Rev1.pdf kept `/Lang en-DE` (Word editing language) although
  the text is German (lingua `de`, confidence 1.0; Word's own marked content says `de-DE`).
- **Change:** `langdetect.overrides_catalog` (other primary language, lingua ≥ 0.9, ≥ 50 words of running text);
  `rule_semantics` replaces the catalog `/Lang` then (Decision `lang.catalog_corrected`, issue
  `enrich.lang_catalog_corrected`; params `correct_catalog_lang`, `catalog_lang_min_conf`, `catalog_lang_min_words`);
  `prompt_language` follows the same rule. 3 tests in `test_langdetect.py`.
- **Results:** dry run over the stored IRs of the 14 Test Files: only Beispiel-Dokument changes. End to end `auto`
  (→ preserve, run-39f5c63b4b88): `/Lang de`, XMP `dc:language de`.
- **Tests:** pdfa11y 168 passed.
- **Documentation:** D37, processing-pipeline, pipelines, implementation, accessibility-requirements (UND-01),
  evaluation, limitations (L-SEM-15 → R-23), research-notes.

## 2026-11-14 Consistent heading levels and grounded bookmarks (D38)

- **Trigger:** review of gesamt_mit_db2516.pdf (reported under Beispiel-Dokument, but the bookmarks belong to
  gesamt_mit_db2516): bookmarks "Inhalt16", "Gesamt", … from Acrobat's merge; § headings as H2, H3, H4.
- **Change:** `tree_ops.consistent_levels` (used by `rule_based` and `normalize_heading_levels`);
  `pikepdf_writer._outline_items`, `outline_grounding`, `_bookmarks` replaces outlines with < 50 % grounded items;
  `tests/test_outline.py` (4 functions, 9 cases).
- **Results:** baseline A/B over 14 Test Files (`results/d38_levels_outline.json`): 4 outlines replaced (2516,
  2522, 2518, wissen), 6 kept; levels changed in 8 documents, heading counts equal; pdfeval T unchanged in all 8.
- **Tests:** pdfa11y 177 passed.
- **Documentation:** D38, processing-pipeline, implementation, accessibility-requirements (PER-08, OPE-05),
  evaluation, limitations (L-SEM-21, L-EVAL-16), research-notes.

## 2026-11-14 University VM updated to the current code

- **Change (server, at the author's request):** `deploy/server/update.sh` to `pdfa11y-uni`. Dry run before: 41 entries
  (new: `long_description.py`, `tables.py`, `contrast.py`, `std_fonts.py` with `resources/fonts/`; changed: writer,
  structure, enrich, pipeline YAMLs); `pyproject.toml` and `uv.lock` unchanged. API `active`, `/health` ok.
- **Check:** `POST /jobs/batch` with `pipeline=auto` and two Test Files (job-8c92d2b1d0d3):
  gesamtmitdb2518 → hybrid (`llm_refine`, `genai_alt_text` over LiteLLM/uniGPT gemma-4-31B-it, `genai_tables`,
  `contrast_repair`, `genai_long_description` ran), veraPDF ua1 0 failed rules, status `partial`;
  Beispiel-Dokument_Rev1 → preserve, `succeeded`, 0 failed rules.
- **Findings:** `formula_recognition` failed on the VM (`libGL.so.1` missing). The writer's `partial` for
  gesamtmitdb2518 is the same as locally (batch job-d14c2f86299c) and not server-specific.
- **Paddle on the VM (author's request: `auto` must run as locally):** `libgl1` installed (apt). Then oneDNN, Paddle's
  default on x86 CPUs, failed for PP-DocLayout (formula boxes) and PP-OCRv5 (`ConvertPirAttribute2RuntimeAttribute not
  support [pir::ArrayAttribute<pir::DoubleAttribute>]`); PP-FormulaNet ran with and without it (same LaTeX). Reproduced
  directly on the VM with the runner, with and without `enable_mkldnn=False`. Fix: `paddle_runner.py`
  (`ENABLE_ONEDNN = False` for `ocr` and `layout`); on the Mac the layout JSON (gesamtmitdb2518) and the OCR JSON
  (GPT.pdf p. 13) are byte-identical with and without the option. VM: PaddleOCR on GPT.pdf p. 13, 23 words as locally,
  97 s, 6.7 GB RSS.
- **Comparison with the local batch (job-d14c2f86299c), VM job-a89489e03a6e:** `formula_recognition` on GPT.pdf
  boxes=7, formulas=6, agree=4, disagree=2 as locally; gesamt_mit_db2522 and gesamtmitdb2518 0 boxes as locally.
  `genai_tables` on GPT.pdf accepted 2 tables (locally 6); the LLM answers differ between runs (not evaluated further).
- **Remaining differences:** per-run cap `PDFA11Y_MAX_CREDITS` 0.25 on the VM, 0.5 locally (highest local hybrid run
  0.19 credits, wissen); 1 run at a time on the VM, 2 locally; Tesseract 5.3.4 with deu+eng on the VM.
- **Regression found (L-SEM-22):** GPT.pdf `auto` locally with the current code (run-f14d842f3302) gives the same
  result as the VM: `llm_refine` 0 role changes (before D38: 21), table header cells stay H3/H4, `genai_tables`
  accepts 2 of 7 proposals (before: 6). Side effect of D38, whose A/B covered only `baseline`.
- **Not changed:** the 1&1 server (L-OPS-04).

## 2026-11-14 D38 level rule reverted (R-25, L-SEM-23)

- **Trigger:** GPT.pdf from the VM (run-585302c3f8d8) compared with `out/batch_2026-11-13_231434/GPT.pdf`: tables
  7 → 3, pdfeval T 0.941 → 0.935. Cause: D38's consistent levels stopped `llm_refine` from turning table header
  cells back into paragraphs (21 → 0 role changes), and `genai_tables` rejected tables whose text belongs to headings.
  Author's decision: undo the change that caused it.
- **Change:** `tree_ops.consistent_levels` removed; `normalize_heading_levels` and the normalisation in `rule_based`
  back to "first heading H1, at most previous level + 1" (code of 2026-11-13). D38 outline grounding kept.
  `tests/test_outline.py`: the 6 `consistent_levels` cases removed.
- **Check:** GPT.pdf `auto` locally (run-1d964ff08ff6, uniGPT gemma-4-31B-it, one run): `llm_refine` 21 role
  changes, `genai_tables` 6 accepted; output with 7 tables (5, 5, 3, 5, 29, 14, 4 rows), 51 headings, 12 bookmarks,
  3 figures and the same role counts as the batch of 2026-11-13.
- **Tests:** pdfa11y 171 passed.
- **Open again:** staircase levels (L-SEM-23), e.g. gesamt_mit_db2516 § 1 H2, § 2 H3, § 3 H4.
- **VM:** updated with `deploy/server/update.sh` (no file differs afterwards); GPT.pdf `auto` on the VM
  (run-61293dfda1fb): PaddleOCR 23 words, `llm_refine` 21 role changes, `genai_tables` 6 accepted, formulas 7 boxes /
  6 formulas, veraPDF ua1 compliant; the same stage results as locally.
- **Documentation:** D38 (revert section, register row), limitations (R-25, L-SEM-23), processing-pipeline,
  implementation, accessibility-requirements (PER-08), evaluation, research-notes.

## 2026-11-14 Bookmark titles from the heading's spans (D39)

- **Trigger:** the author's review of bookmarks per layout type; graphic brochures (lehrreich) with garbled word
  order and newspapers (wissen_leben) with mixed titles.
- **Diagnosis:** the bookmark used the heading text; in graphic layouts it interleaves tilted lines (sorted by x),
  repeats overprinted text, contains smaller text, splits letter-spaced capitals, drop caps and hyphenated words.
- **Change:** `adapters/writer/outline_titles.py` (`bookmark_title`, `heading_spans`); `pikepdf_writer._bookmarks`
  uses it and records `writer.bookmark_titles`. The structure tree is not changed; no AI.
- **Results:** `results/d39_bookmark_titles.json`: 586 bookmarks, word order found in the PDFium text 542 → 566,
  exact 517 → 561, 0 worse; lehrreich 112 → 123, wissen 103 → 113. Three intermediate regressions found and fixed
  before the result ("4Institute|51Professuren", closing quote without space, text on a curve).
  `baseline` end to end: structure tree identical with and without D39 (wissen_leben, Abschlussbericht).
- **Tests:** `tests/test_outline_titles.py` (9); pdfa11y 180 passed.
- **Not changed:** which headings become bookmarks and their levels (L-SEM-23); the garbled order inside the
  tagged headings (L-SEM-24).
- **Documentation:** D39, processing-pipeline, implementation, accessibility-requirements (OPE-05), evaluation,
  limitations (L-SEM-24), research-notes.

## 2026-11-14 Documentation check against the code

- Regenerated `docs/openapi.json` and `docs/requirements_mapping.md` (`scripts/gen_docs.py`).
- `ANLEITUNG.md`: `batch` copies the remediated PDFs to `out/batch_<date>_<time>/` (`PDFA11Y_AUTO_OUT`); new part on
  using the university VM (single PDF, batch, status, download with `-f`, `curl: (26)`).
- `limitations.md`: L-OPS-03 (only the 1&1 server lacks AI and Paddle; the VM gives the local `auto` results),
  L-OPS-04 (VM code state after R-25, D39 not deployed), L-EVAL-16 (D38 revert, D39).
- `architecture.md`: writer module row with `std_fonts` and `outline_titles`. `technology-stack.md`: pypdfium2 as
  the reference extractor of the D39 check. `deploy/server/README.md`: last code update of the VM.
- Checked without change: test counts (156 functions, 180 cases), pipeline table against the YAML files, figure text
  of the heading rule (matches the reverted rule), docs index.

## 2026-11-14 University VM updated with D39

- `deploy/server/update.sh`: `outline_titles.py` (new), `pikepdf_writer.py`, `deploy/server/README.md`; no file differs
  afterwards.
- Check: wissen_leben `baseline` on the VM (run-50a0d52dfdcf): `writer.bookmark_titles` "24 of 117 titles repaired";
  the 117 bookmarks are identical to the local `baseline` run (run-bde0bc9b1ba1).


## 2026-11-14 pdfeval after every run; internal GenAI judge removed (D40)

- **Trigger:** the author asked why the internal GenAI judge uses 0–3 and pdfeval 0–4 (rationale undocumented), and
  decided: the deterministic part of pdfeval after every pdfa11y run, the semantic part not.
- **Finding:** the internal judge was never run (0 of 1,020 local runs with `semantic_eval`; no `evaluator_vlm`
  model configured).
- **Change:** `adapters/validation/pdfeval_runner.py` (`run_pdfeval`, `summarize`, `command`, `STRIP_ENV`); hook in
  `services.execute_run` (`metrics.pdfeval`, artifacts `pdfeval_report`, `pdfeval_report_html`, compare row
  `pdfeval_T`, `pdfeval_status`), execution report `independent_evaluation`, CLI line and copied reports; settings
  `PDFA11Y_PDFEVAL`, `PDFA11Y_PDFEVAL_CMD`, `PDFA11Y_PDFEVAL_TIMEOUT_S`; capability `pdfeval`; API artifact kinds
  (HTML served as `text/html`). Removed: `GenAISemanticEvaluator`, `EVAL_*` prompt (`eval-1.0`), option
  `semantic_eval` / `semantic_repeats` (CLI, API), roles `evaluator_llm` / `evaluator_vlm`, the `genai:` checks of
  the internal catalogue, metrics `semantic_mean_score_0_3` / `semantic_evaluated`, `RequirementResult.semantic_score`
  (`evaluation_report` 1.1). `deploy/server/update.sh` transfers pdfeval's `src/`, `pyproject.toml`, `uv.lock`,
  `.python-version`, `README.md` and runs `uv sync` there.
- **Checks:** pdfeval duration 21 s (GPT.pdf) and 117 s (wissen_leben); CLI `baseline` on gesamtmitdb2518:
  `pdfeval … T=0.9385 status=baseline_not_met integrity=passed failing=PER-01,UND-04 (11.7s)`, reports copied.
- **Tests:** `tests/test_pdfeval_hook.py` (3); `test_genai.py` without the judge (roles with a priced model so the
  cost check still measures); pdfa11y 183 passed.
- **Documentation:** D40, architecture, processing-pipeline, pipelines, implementation, evaluation, technology-stack,
  api, adapters, experiments, limitations (L-OPS-11), research-notes, README, ANLEITUNG, GenAI Analyse,
  deploy/server/README; `openapi.json` regenerated.
- **VM:** not yet updated.

## 2026-11-14 Local container as the second way to the API (D41)

- **Trigger:** the author wants the API either on the university VM or locally, the local way in a uniform Ubuntu
  environment (WSL 2 on Windows) with a project `.venv`.
- **Change:** new `Dockerfile` (Ubuntu 24.04, VM toolchain, veraPDF 1.30.3 with GPG check,
  `deploy/docker/verapdf-auto-install.xml`), new `docker-compose.yml` (127.0.0.1:8000, auth off, volume `/data`,
  folder `./work` for CLI runs), `.dockerignore` (allowlist), `.gitattributes` (LF). Source of the veraPDF URL, the
  signature, the key fingerprint and the unattended install: docs.verapdf.org/install and
  software.verapdf.org/releases/1.30/ (read 2026-11-14).
- **Build and test (Docker Desktop 4.93.0 on the Mac, started for this):** three fixes before it worked: Docker's
  credential helper not on `PATH`; the veraPDF zip contains `verapdf-install` (not `vera-install`), so the image now
  runs the installer JAR directly; the arm64 image could not install PaddlePaddle 3.3.1 (no Linux ARM wheels), so
  `platform: linux/amd64`. Then GPT.pdf `auto` over the local API (run-e2881c26846d) gave the same stage results as
  locally and on the VM (21 role changes, 6 tables, 7/6 formulas, PaddleOCR 23 words, veraPDF compliant, pdfeval T
  0.9409), 494 s under emulation; CLI batch via `work/` worked (pdfeval T 0.9385).
- **Second run** (models already in the volume, run-079d0b857871): same results, 419 s + 56 s pdfeval; `paddleocr` 127 s
  and `formula_recognition` 147 s under emulation (native 55 s and 48 s).
- **Not tested:** Windows/WSL and Linux hosts.
- **Documentation:** D41, ANLEITUNG section 12, README, technology-stack, limitations (L-OPS-05, L-OPS-12, R-26);
  afterwards also architecture §7 (new section on the two deployment variants with a diagram), implementation §14.1
  (container files and settings), licensing (Ubuntu base image, OpenJDK, uv, Docker Engine, Docker Desktop), security
  (local container), evaluation (recorded evaluation, reproducibility), docs index, capabilities note,
  deploy/server/README.


## 2026-11-14 Thesis chapter 4 written from the documentation; figures updated

- **Trigger:** the author asked for chapter 4 of the thesis (Conceptual Design & Implementation) in simple academic
  English, with figures, written from the documentation and the code only.
- **Sources:** `docs/`, `pdfeval/README.md` and ADRs, the code, `tests/Technology Testing/results/T6_structure.json`,
  and the author's thesis draft of 2026-11-08 (structure, Table 3/4, planned architecture and technology stack). The
  draft was read locally only.
- **Result:** `docs/thesis/` with `chapter4.tex`, `ch4_environment.tex`, `ch4_remediation.tex`, `ch4_evaluation.tex`,
  `figures/` (17 PDFs) and a README. Citations are placeholders (`\citeTBD`, `\citeNEW`). The DR1–DR12 table is
  reconstructed, because the draft's table was missing; the author has to check it. Not compiled (no LaTeX on the
  machine); checked by script for braces, environments and special characters.
- **Figures:** five new figures in `Architektur Grafiken/_build/build_figures.py`: 10 deployment, 11 layered
  architecture with the planned components, 12 IR, 13 pdfeval process, 14 pdfeval scoring. Updated: 00, 07, 09 (D40:
  internal GenAI judge and evaluator roles removed, pdfeval after every run, 113 rules), 00 (contrast repair), 04
  (D35, D37), 05 (D38, D39 bookmarks), 06 (D30), 09 (`longdesc-1.2`). All figures were regenerated: the PNG/PDF
  files of 01–09 were still from 2026-11-08, although the script had been changed on 2026-11-13.
- **Documentation fixes found on the way:** `architecture.md` still listed `GenAISemanticEvaluator`; rule counts
  111/76/35 replaced by the current 113 (59 D, 18 V, 36 S) in evaluation.md, processing-pipeline.md and
  pdfeval/README.md; prompt `eval-1.0` removed from technology-stack.md; scoring configuration 1.3.0 in evaluation.md;
  deploy/server/README.md claimed pdfeval after every run on the VM, but D40 is not deployed there.
- **Tests:** pdfeval 120 passed (2026-11-14). No pdfa11y code changed.
- **Follow-up (same day):** the author sent the planned architecture (figure) and draft version 58. The figure is
  included as `docs/thesis/figures/initial_architecture.png`; the text describes it and a new table compares each planned
  component with the implementation and the evidence (T1–T9, benchmark, D-numbers). Figure 11 now names the planned
  components of this figure (Redis batch manager, IR service, LiteLLM for every call, PyMuPDF/Tika/iText,
  Donut/Nougat/iTagPDF/PAVE). Environment section: AI coding assistants (Claude, Codex) as named in the draft outline.

## 2026-11-15 Runtime analysis; veraPDF reuse in the validation step (D42)

- **Trigger:** the author observed that external tools such as OpenDataLoader run much faster than the `auto`
  pipeline and asked for proposals to make the project more efficient and effective, then asked to start with
  changes that alter little structure, to test them well and to keep only measurable improvements.
- **Analysis (no code change):** stage durations of 361 stored runs since 2026-11-09. Shares of the total time:
  `llm_refine` 43 %, `genai_alt_text` 19 %, `genai_tables` 7 %, `paddleocr` 5 %, `formula_recognition` 4 %. In
  133 `auto` runs the median was 5.2 s for the baseline route, 7.7 s for preserve and 135 s for hybrid
  (OpenDataLoader in the benchmark: 8.9 s). No GenAI call ran in parallel. PaddleOCR measured on one GPT.pdf page:
  import 3.7 s, model load 2.1 s, recognition 58 s at 300 dpi (57 s again), about 28 s at 150 dpi or with a 1600 px
  detector limit (different line count, so not adopted); layout detection 1.8 s per page. Side finding: PaddleOCR
  3.7.0 loads `PP-OCRv6_medium_det`/`_rec`, while the documentation names PP-OCRv5; which model T3 measured is to be
  checked.
- **Change (D42):** `verapdf` reuses the conformance gate's run for byte-identical output (same profile, veraPDF
  version, failure limit); parameter `reuse_gate_run`. New test
  `test_verapdf_reuses_gate_run_only_for_identical_file`.
- **Check:** 14 Test Files × `baseline`/`preserve` before and after, no AI: 0 outcome differences in 17 runs, 8/8
  reused reports equal to a fresh veraPDF run, `verapdf` step 25.1 s → 14.6 s in total
  (`results/e5_verapdf_reuse.json`). The Mac slept during the before set (pmset log, 18:43 local time); wall times
  of that set are therefore not comparable, `duration_s` (monotonic clock) is.
- **Tests:** pdfa11y 184 passed.
- **Documentation:** D42 (entry and register), processing-pipeline §7, implementation §10, architecture §4.3,
  evaluation (recorded evaluation).
- **Second change (D43):** `genai_alt_text` builds all requests first and sends them with at most
  `PDFA11Y_AI_CONCURRENCY` (default 2) parallel calls through the new `adapters/ai/parallel.py`; answers applied in
  document order; budget stop and unavailability cancel requests not yet started. New tests `tests/test_parallel_ai.py`
  (order, stop behaviour, setting, sequential = parallel IR with a scripted gateway, budget stop, unavailable provider).
- **Check:** reruns from `structure` of three stored hybrid runs, concurrency 1 vs 2, gemma-4-31B-it via uniGPT, one
  run each: `genai_alt_text` 351.8 → 223.1 s (−37 %), all 127 requests byte-identical, 5615 of 5616 Figure/Artifact
  elements identical (two words differ in one alt text with identical requests), pdfeval T equal
  (`results/e2_parallel_alt_text.json`). Parallel readings in `genai_long_description` gave no gain
  (112.3 → 111.8 s) and were reverted.
- **Tests:** pdfa11y 190 passed.
- **Documentation:** D43, processing-pipeline (`genai_alt_text`), implementation (gateway, configuration, test count),
  limitations L-OPS-13, evaluation (recorded evaluation, test count).

## 2026-11-15 pdfeval: evidence classes, false headings, header references in tables (pdfeval ADR-0013)

- **Trigger:** the author asked whether pdfeval checks aspects that can only be seen (alt text against the image,
  whether a text really is a heading, bookmarks, multi-level table headers, reading order) and whether results separate
  confirmed errors, plausible risks and unchecked properties. A comparison with the input builders found that 20 of 30
  semantic tasks already send a crop or page image, and three small gaps; the author chose to close them.
- **Change (catalogue 1.3.0, report schema 1.3.0):** `RuleResult.evidence_class` (`confirmed`, `plausible_risk`,
  `unverified`) and `Report.evidence_summary`, shown in the HTML report, no effect on scores; PER-08-S1 1.2.0 (text
  tagged as a heading that is none is an error); PER-13-S1 1.1.0 (grid with `/ID`, `/Headers` from the Table attribute
  object, RowSpan, ColSpan; missing `Headers` with `Scope` is no defect). Developed in a separate git worktree so that
  the running pdfa11y comparisons used the unchanged pdfeval.
- **Check:** 28 reports with catalogue 1.2.0 vs 1.3.0, no AI: equal T, Q, status, digest. Probe with DeepSeek-V4-Flash
  via uniGPT, one run, only the affected item: PER-08-S1 mutants (13 short paragraphs with a digit retagged as H2) below
  the pass mark 13/13 (old 9/13), controls passed 7/13 in both, the rationale names the retagged text 13/13 (old
  11/13); PER-13-S1 on 3 tables with shifted `/Headers`: clean control 4 → 2 (old 4 → 4), two tables with spans mixed.
  A first table run was invalid (mutation wrote `/Headers` outside the attribute object; wording demanded `Headers`
  also for simple tables) and is kept as superseded. About 0.05 credits in total.
- **Tests:** pdfeval 123 passed (new: evidence classes, table grid attributes, PER-08-S1 rubric; the catalogue version
  test updated to 1.3.0); pdfa11y 190 passed with the changed pdfeval.
- **End-to-end check (one PDF):** `pdfeval evaluate` of GPT.pdf (`baseline` output, original given), report schema and
  catalogue 1.3.0. Without AI: T 0.9337, classes 6 confirmed / 0 plausible risk / 31 unverified, HTML shows the summary
  row and the labels. With DeepSeek-V4-Flash via uniGPT (`--depth quick`, 71 calls, 0.025 credits): same T, S 0.7533,
  Q 0.8435, classes 6 / 8 / 4; PER-08-S1 1.2.0 pass (pages 1 and 6: 4, page 10: 1); PER-13-S1 1.1.0 fail (1 of 4,
  rationale names scope of the row headers and the missing spans of Pre-test/Post-test).
- **Documentation:** pdfeval ADR-0013, `pdfeval/docs/evaluation-report.md` §2.6, `pdfeval/README.md`,
  `pdfeval/docs/report.schema.json` (regenerated), `pdfeval/docs/validation/semantic-probe-2026-11-15/`; evaluation,
  accessibility-requirements, technology-stack (catalogue 1.3.0), implementation (test count).
- **Not changed:** the thesis chapter (`docs/thesis/`) still describes catalogue 1.2.0 and report schema 1.2.0 (state of
  2026-11-14).

## 2026-11-15 Progress messages for `pdfa11y batch`; pdfeval hook off locally

- **Trigger:** the author wanted to see in the terminal which PDF a batch is working on ("1/10, 2/10"), and asked to
  switch off the automatic pdfeval evaluation for normal local pdfa11y runs.
- **Change:** `cli.py::_drain_with_progress`: `[start k/n]`, `[done k/n]` with status and duration, a heartbeat every
  60 s with the running files and their last finished stage (from the snapshot file names); messages on stderr. A demo
  batch with three Test Files showed that the embedded worker of a running `pdfa11y serve` takes runs from the same
  queue; `batch` ended with `status=running` and an incomplete summary (also before this change). The command now
  waits for such runs. New test `test_batch_progress_messages`.
- **Configuration (local only):** `PDFA11Y_PDFEVAL=off` in the git-ignored `.env`; D40 and its default are unchanged.
  pdfeval is run on demand (`pdfeval evaluate …`).
- **VM comparison (no change to the server):** lehrreich `auto` through the API of the university VM (code of
  2026-11-14 without D40–D43, run-1e2e69f30d35): 825 s, hybrid, veraPDF ua1 compliant. Locally (run-70f856fe1944, with
  D42/D43): 514 s pipeline + 198 s pdfeval. The GenAI stages took the same time on both (`llm_refine` 213/211 s);
  CPU-bound stages were 2–3 times slower on the VM (`formula_recognition` 118/42 s, `contrast_repair` 54/24 s),
  `genai_alt_text` 168/85 s (sequential on the VM).
- **Tests:** pdfa11y 191 passed.
- **Documentation:** ANLEITUNG §8, implementation §13 and §15, evaluation (test count).

## 2026-11-15 Plain-language terminal output (pdfa11y and pdfeval)

- **Trigger:** the author found the terminal output hard to understand: it did not say what the result is and what it
  means, and showed figures a user does not need.
- **Change (pdfa11y, `cli_text.py`):** `process`, `fix`, `evaluate` and `batch` print a German summary: result in words
  (`fertig`, `fertig, mit Hinweisen` with the reason, `fehlgeschlagen` with the error), the veraPDF result with the
  failed rules in plain words (the withheld PDF/UA identification is explained, not listed as a defect), the pdfeval
  result with requirement titles, the chosen pipeline with the routing reason, GenAI use, output path. A partial writer
  is explained from `write_mapping.json` (text operators without an owner written as artifacts, conflicts). Batch:
  a table per file and progress messages in German. Wording avoids claiming accessibility ("überarbeitet", not
  "barrierefrei"). The previous technical output stays available with `--details`; `--json` is unchanged.
- **Change (pdfeval, `report/summary.py`):** `pdfeval evaluate` prints the result in words with its meaning, Q/T/S,
  integrity, findings grouped by evidence class (Fehler, KI-Hinweise, Offen) with requirement titles, the model used and
  the disclaimer; without a model the open requirements are summarised in one line. `--details` shows the former
  lines; `pdfeval batch` prints one line per file.
- **Tests:** new `tests/test_cli_text.py` (4) and `pdfeval/tests/test_reports.py::test_terminal_summary_is_plain_language`;
  the batch progress test now checks the German messages. pdfa11y 195 passed, pdfeval 124 passed.
- **Documentation:** ANLEITUNG §1 (output example), §8, pdfeval section; implementation §13; pdfeval README.

## 2026-11-16 pdfeval: three-level judgement per core requirement (pdfeval ADR-0014)

- **Trigger:** the author found the status too strict (one failing instance makes a document `baseline_not_met`) and
  asked for an adjustment without changing the system as a whole. The WCAG 3 draft of 10 September 2026 was read
  first: it keeps a single conformance level (all core requirements), Bronze/Silver/Gold are reporting tiers with open
  thresholds; only its idea of grading failures by severity was taken up, not its levels.
- **Change (scoring configuration 1.4.0, report schema 1.4.0):** `scoring.assess` judges each requirement `met`,
  `minor` or `not_met` by its worst rule (D ≥ 0.95 tolerated, 0.80–0.95 minor; S below 0.75 minor down to 0.50;
  blockers strict); new status `baseline_met_with_findings`; the former status as `conformance_status_strict`;
  `RequirementResult.assessment`; HTML and terminal show "weitgehend erfüllt" and mark minor findings; pdfa11y's
  terminal text knows the new status.
- **Check (no new AI calls):** 128 stored reports recomputed (with AI: 1 of 13 changes, PerEpi; without AI: 8 of 115
  `baseline_not_met` → `baseline_incomplete`); status and Q concordant in 12 of 12 pairs; thresholds varied (18 of 27
  settings without change, PerEpi depends on `s_minor`); mutations on the remediated Beispiel-Dokument: 0 of 23
  improve the status, 19 lower it. Data: `pdfeval/docs/validation/conformance-levels-2026-11-15/`.
- **Tests:** pdfeval 125 passed (new `test_three_level_assessment`; `test_conformance_levels` adapted), pdfa11y 195 passed.
- **Documentation:** pdfeval ADR-0014 (and a note in ADR-0005), README, evaluation-report §2.7, report schema;
  evaluation.md; thesis chapter 4.3.4 (status paragraph), figures 13 and 14 (regenerated, copied to `docs/thesis/figures`),
  figure README; thesis README and chapter header (catalogue 1.3.0, scoring 1.4.0).

## 2026-11-16 Thesis chapter 4 and figures updated to the state of 2026-11-16

- **Trigger:** the author asked to adapt the thesis text and the figures to the changes of 2026-11-15/16.
- **Text (`docs/thesis/`):** state of the code 16 November 2026; 4.1 test counts (195 + 125), register D1–D43,
  plain-language command-line output and batch progress; 4.2 parallel alt-text requests with the measured effect (D43)
  and the reuse of the gate's veraPDF run (D42); 4.3 catalogue 1.3.0, image inputs of the semantic rules (20 of 30
  builders), revised PER-08-S1/PER-13-S1 with the probe and its limits (ADR-0013), evidence classes, three-level
  judgement in the score calculation (status paragraph already updated for ADR-0014), terminal summary. Checked by script
  (braces, environments, `$`, underscores): no errors.
- **Figures:** 04 (`genai_alt_text`: parallel requests), 07 (`verapdf`: reuse of the gate run; pdfeval status list),
  13 (catalogue 1.3.0, scoring 1.4.0, report with judgement and evidence classes), 14 (scoring 1.4.0, three-level
  judgement, new status) regenerated and copied to `docs/thesis/figures/`; figure README updated.

## 2026-11-16 Caption pairing: nearest pair first (GPT.pdf p. 5)

- **Trigger:** the author confirmed a finding of the semantic evaluation: on GPT.pdf p. 5 a decorative dot strip was
  tagged as Figure with the alt text "Figure 2. Illustrative bar chart: Parsing 67 % …", the caption of the chart.
- **Cause:** `rule_based.associate_captions` took captions in reading order and gave each the nearest *free* object.
  The bold title "Figure 2. Example detection coverage" above the chart (29 pt) came first and took the chart; the real
  caption 8 pt below the chart then went to the dot strip 27 pt below it. `rule_semantics` used the caption as
  provisional alt text. gemma-4 rated the strip decorative with confidence 1.0, but "decorative only without caption"
  blocked it and the empty alt text of the decorative answer was rejected, so the caption text stayed.
- **Change:** all caption–object pairs within the existing distance limit are assigned nearest first. New test
  `test_captions_are_paired_nearest_first`.
- **Check:** deterministic, old and new pairing on 14 Test Files and 13 fixtures: only GPT.pdf changes (p. 5: chart and
  Figure 1 get their captions below; the strip gets none). GPT.pdf `auto` (run-afd999822988, gemma-4) + pdfeval with
  DeepSeek-V4-Flash, one run: the strip is an artifact; PER-02 s 0.67 → 1.0 (pass), PER-03 s 0.33 → 0.67 (only the OCR
  page 13 item remains, a known limit of the rule); PER-04-D2 1 → 2 fails, because the two bold "Figure N." titles are
  now tagged P. Q 0.85 → 0.90, S 0.75 → 0.85, status still `baseline_not_met` (lists PER-11, form hints UND-09,
  PER-04). Changes of PER-08, OPE-05, PER-10 come from a different `llm_refine` result and a single judge run and are
  not attributed to the fix. `results/caption_pairing_gpt_2026-11-16.json`.
- **Tests:** pdfa11y 196 passed.
- **Documentation:** processing-pipeline §3 (captions).

## 2026-11-16 pdfeval: fewer false positives (pdfeval ADR-0015)

- **Trigger:** a second AI model listed possible false positives in nine rules; the author asked to check them and to
  change only what does not make the evaluation worse.
- **Check of the claims:** confirmed for PER-11-D2 (equation numbers), PER-04-D2 (second "Figure N." line), UND-04-D1
  (requirement IDs, positions, capitalised words), UND-08-S1 (rubric demands format/required for every field),
  PER-03-S1 (scanned page with OCR); partly for UND-09-D1 (one false failure, two real contradictions), PER-17-S1 (sample
  misses the colour signals on p. 9), OPE-05-S1 (rubric wording); not for UND-06-S1 (applicability already checked).
- **Change (catalogue 1.4.0):** PER-11-D2 1.2.0, PER-04-D2 1.1.0, UND-09-D1 1.1.0, PER-03-S1 1.1.0; injection pattern
  narrowed for decimal numbers. New `pdfeval/tests/test_false_positives.py` (each with a case that must still fail) and
  an injection test (11 instructions caught, 7 harmless texts not).
- **Check:** 55 PDFs old vs new: no other D rule changed, 15 + 4 false failures removed, UND-09 keeps its real failures;
  GPT.pdf with DeepSeek: Q 0.896 → 0.915, PER-03 and PER-04 pass; PerEpi unchanged. First semantic after-run showed the
  page-13 item `inconclusive` (injection pattern hit "rate: 76.4%"), which led to change 5.
- **Tests:** pdfeval 129 passed.
- **Documentation:** pdfeval ADR-0015, evaluation-report §2.8; limitations (L-EVAL-02 → R-27); evaluation,
  accessibility-requirements, technology-stack, implementation; thesis 4.3 (one paragraph, catalogue 1.4.0).
- **Open:** UND-08-S1, OPE-05-S1, UND-04-D1, PER-17-S1 sampling, evidence class for heuristic D rules.

## 2026-11-16 Thesis chapter 4: caption pairing and test counts

- 4.1 test counts 196 + 129; 4.2 structure analysis: captions paired nearest pair first; figure 13 shows catalogue 1.4.0
  (regenerated, copied to `docs/thesis/figures/`). The ADR-0015 paragraph and catalogue 1.4.0 in 4.3 were already in place.

## 2026-11-16 Fixing the most frequent failures of the 14 Test Files (D44, pdfeval PER-11-D2 1.3.0)

- **Trigger:** the author's remediated files kept failing in pdfeval; the task was to find the largest and most
  important failures and fix them in pdfa11y, without making anything worse.
- **Analysis:** pdfeval with DeepSeek on the author's batch `out/batch_2026-11-16_155232` (14/14 runs): most frequent
  failing core requirements PER-07, PER-08, OPE-04, PER-10, PER-11. Causes: split multi-line titles, wrapped lines
  taken for list items, one pdfeval false positive (numbered headings in PER-11-D2); OPE-04 titles are the documents'
  own titles and were left alone.
- **Changes:** D44 in `rule_based.py`; pdfeval PER-11-D2 1.3.0 (catalogue 1.5.0). Each with old/new comparisons
  without AI (27 and 55 files) and tests; two first drafts were corrected because the comparison showed a wrong merge
  (lehrreich info box) and lost real failures (db2522 list items tagged as headings), one because a continued list
  (GPT.pdf p. 3) lost an item.
- **Result (with AI, one run):** mean Q 0.879 → 0.891, S 0.783 → 0.807; PER-07 not met 5 → 3, PER-08 5 → 3, PER-11
  2 → 1; status counts unchanged (13 × `baseline_not_met`, 1 × `baseline_met_with_findings`).
- **Tests:** pdfa11y 198 passed, pdfeval 131 passed.
- **Documentation:** D44, pdfeval ADR-0015 addendum, processing-pipeline, limitations (L-SEM-21 partly, R-28),
  evaluation, accessibility-requirements, technology-stack, implementation, thesis 4.1/4.2/4.3, figure 13.

## 2026-11-16 University VM updated; orphaned OCR process after a run timeout (L-OPS-14)

- **Observation:** on the VM, `Mietvertrag.pdf` (34 pages, `auto`) ran into the 1800 s run limit while PaddleOCR was still
  working. The run was marked failed, but its PaddleOCR subprocess kept running beside the next run (load 8.4 on
  8 vCPU). It was ended by hand after checking that it belonged to the failed run. Recorded as L-OPS-14 (open).
- **Run on the VM before the update (old code, 2026-11-14 state):** GPT.pdf `auto` → `hybrid` (rule R2), 321 s,
  `partial` (one table page failed at the provider, one formula box unmatched), veraPDF UA-1 compliant, 28 AI calls,
  0.026 credits. Longest stages: `formula_recognition` 102 s, `paddleocr` 98 s (one scanned page), `genai_tables` 48 s,
  `llm_refine` 39 s.
- **Update:** `deploy/server/update.sh` after the queue was empty; the code on the VM matches the local working tree
  (`rsync -n --checksum`: no content differences); pdfeval installed on the VM for the first time (D40 now active
  there). Smoke test `fixtures/pilot/german.pdf` with `baseline`: `succeeded`, 6 s, veraPDF compliant, pdfeval ran
  (15 s, `baseline_incomplete`, failing UND-04).

## 2026-11-16 Automatic pdfeval switched off on the university VM

- **Decision (author):** pdfeval is not to run automatically after each run on the server either (locally already off
  via `.env`).
- **Change:** `PDFA11Y_PDFEVAL=off` added to `/etc/pdfa11y/env` (backup `env.bak-2026-11-16`, rights unchanged
  root:pdfa11y 640), `pdfa11y-api` restarted with an empty queue; the service environment shows the value.
- **Measured before the switch-off:** GPT.pdf `auto` on the VM with the new code: `hybrid`, 333 s pipeline + 36 s
  pdfeval (deterministic, `baseline_not_met`, failing PER-08, UND-04, UND-09), veraPDF UA-1 compliant, 27 AI calls,
  0.022 credits; the earlier run with the old code took 321 s (difference mainly `llm_refine` 39 → 56 s, provider latency).
- **Check:** `fixtures/pilot/german.pdf` with `baseline`: `succeeded`, 7 s, pdfeval `ran: false` (disabled), no
  pdfeval artefacts. pdfeval stays installed; it runs again only with `PDFA11Y_PDFEVAL=on` (the per-run option `pdfeval` can
  only switch it off, `services.py`).

## 2026-11-16 Where the time of a GPT.pdf run on the VM goes (measurement, no code change)

- **Question (author):** why OCR and AI take minutes although each looks like "one call".
- **AI calls** (run `run-c75a2b7f3250`, `ai_calls` artefact, gemma-4-31B-it via uniGPT): 27 calls, 95 s summed latency.
  `table_structure` 10 calls one after another, 45 s (longest 16.3 s for 1,748 output tokens; one invalid JSON);
  `structure_refine` 2 calls, 35 s (the first needed a second attempt because the answer was an object instead of a
  list, 25.7 s for 2,782 output tokens); formula, alt text and long description 15 calls, 13 s (0.5–2 s each). Long
  calls scale with the output length (about 100–110 output tokens per second).
- **PaddleOCR on the VM** (GPT.pdf p. 13, 300 dpi = 2481 × 3508 px, 8 vCPU, `enable_mkldnn=False`): uv/Python start
  0.4 s, import 1.3 s, model load 2.2 s, rendering 0.2 s, recognition 90.1 s (second call on the warm model 90.5 s).
  Models: `PP-OCRv6_medium_det`/`_rec`. With oneDNN the same error as in R-24 remains. At 200 dpi recognition took
  45.7 s; 23 lines, one difference ("ß éñ" read as "ßéñ"). Not adopted; only one page measured.
- **Formula stage** (`formula_recognition`, 99 s): PP-DocLayout_plus-L layout detection over all 13 pages in its own
  Paddle process (about 60 s before the first VLM call), 6 VLM calls (5 s), then PP-FormulaNet_plus-M as cross-check
  in another Paddle process (about 30 s); times from the call timestamps, not measured separately.
- **Possible improvements (not implemented):** run table calls in parallel as for alt text (D43); avoid the
  `structure_refine` retry; detect formula boxes only on candidate pages or reuse the layout regions; lower OCR
  resolution after a corpus check.

## 2026-11-16 Shorter runs (D45): parallel structure calls, formula search on candidate pages

- **Trigger:** the author asked to implement the four proposals from the run-time analysis, first locally, then on
  the server, keeping only what does not make results worse.
- **Adopted:** (1) parallel requests for `llm_refine` chunks and `genai_tables` pages; (2) PP-DocLayout only on
  formula candidate pages; plus a ledger fix (both attempts of a corrected call are counted).
- **Not adopted:** (3) accepting the first refine answer after converting its object form: a replay with the stored
  answers of GPT.pdf showed different, worse heading levels; (4) OCR at 200 dpi: equal word accuracy on 18 rendered
  pages, but the bullets of a real scan (`scanned_memo.pdf`) were lost and the list became paragraphs.
- **Measured:** stages after layout 147 → 117 s (GPT.pdf), 453 → 327 s (wissen_leben), 556 → 382 s (lehrreich) with
  byte-identical requests; formulas identical on 12 documents, formula stage e.g. PerEpi 60 → 8 s on the Mac.
- **Found on the way:** `pdfa11y rerun` after OCR writes into the source PDF (L-OPS-16, open); about half of the
  refine calls need a corrective second request (L-OPS-15, open).
- **Tests:** pdfa11y 205 passed (new: tables/refine parallel equivalence, budget/unavailable, gateway ledger,
  formula candidate pages; mutation checks for the application order). pdfeval unchanged.
- **Documentation:** D45, processing-pipeline (3.3, 3.3a, formula row), implementation, limitations (L-SEM-25,
  L-OPS-15, L-OPS-16), evaluation; results `e3_parallel_structure_tables.json`, `e4_ocr_dpi.json`.

## 2026-11-16 D45 on the university VM

- **Update:** `deploy/server/update.sh` with an empty queue; API active, `PDFA11Y_PDFEVAL=off` kept.
- **GPT.pdf `auto` → `hybrid` on the VM, one run each:** before D45 (run-c75a2b7f3250) 333.2 s pipeline, after D45
  (run-759b79f1515d) 263.8 s (−21 %); `formula_recognition` 99.1 → 56.7 s (PP-DocLayout on 3 of 13 pages),
  `genai_tables` 47.8 → 33.1 s, `llm_refine` 56.3 → 48.3 s, `paddleocr` 100.1 → 96.7 s. Same results in the stage
  counts (6 formulas, 6 accepted and 1 replaced table, 27 AI calls), veraPDF UA-1 compliant in both. The earlier run
  also spent 36 s in pdfeval, which is now switched off on the VM.

## 2026-11-16 Rerun after OCR fixed (R-29, was L-OPS-16)

- **Cause:** `engine._snapshot` stored `stage_state.working_pdf` with `setdefault` after saving the snapshot, so every
  snapshot named the source PDF; `pdfa11y rerun` after an OCR stage therefore wrote into the source PDF and the writer
  refused (`GroundingError`).
- **Fix:** the current working PDF is recorded in every snapshot before it is saved.
- **Test:** `test_rerun_after_ocr_continues_on_the_ocr_pdf` (baseline on `fixtures/pilot/scanned.pdf`, rerun from
  layout, writer ok); it fails with the old code.

## 2026-11-17 `llm_refine` with corrections only: tried, kept experimental (D46)

- **Trigger:** the author asked whether resources could be sent once instead of with every call. Measured: call time
  ≈ 0.5 s + 9 s per 1,000 output tokens, so the output length, not the repeated input, costs the time; a shorter
  `llm_refine` answer (corrections only) was tried instead.
- **Change:** `RefineParams.answer` (`full` default, `changes` = refine-1.1, `REFINE_CHANGES_SYSTEM`).
- **Result (5 documents, one run each):** refine step −60 to −80 %, no second attempts; pdfeval mean Q 0.835 → 0.827,
  S 0.758 → 0.744. Not adopted as the default (D46); `e5_refine_changes_only.json`.
- **Tests:** pdfa11y 206 passed (with the R-29 rerun test).

## 2026-11-17 University VM updated (R-29, D46 option)

- After the author's confirmation, `deploy/server/update.sh` with an empty queue; API active, `PDFA11Y_PDFEVAL=off`
  kept; code on the VM matches the local tree (`rsync -n --checksum`: no content differences). The D46 option stays
  off (default `answer: full`).

## 2026-11-17 Thesis: `\code` replaced by `\texttt`

- At the author's request, the chapter 4 files use `\texttt{...}` directly (107 occurrences); chapter 5 will do the
  same. The `\providecommand{\code}` in `chapter4.tex` is now unused but harmless.

## 2026-11-17 External document-analysis tools vs pdfa11y, judged by pdfeval (E6)

- **Trigger:** the author asked whether the pure document-analysis tools (OpenDataLoader etc.) or pdfa11y perform
  better when judged by pdfeval.
- **Setup:** 14 Test Files; configurations `opendataloader_tagged`, `opendataloader`, `docling`, `paddle_layout`,
  `baseline` (each one run, `--no-cache`, sequential, author's Mac) and `auto` from the batch of 2026-11-16; pdfeval
  catalogue 1.5.0 with DeepSeek-V4-Flash (`quick`, one run, with original); `score_reference.py` (no AI) against the 4
  third-party references. DocLayout-YOLO not run (no weights). The tool configurations use Tesseract and have no
  contrast or formula step, so they differ from `baseline` in more than the structure source.
- **Result:** mean Q 0.453 / 0.776 / 0.783 / 0.828 / 0.864 / 0.891 (order as above); veraPDF ua1 compliant 1 / 3 / 3 /
  7 / 4 / 14 of 14; integrity passed on all 84 outputs; role macro-F1 against the references 0.35 / 0.34 / 0.34 / 0.47
  / 0.87 / 0.89, reading order better for ODL (0.946) and Paddle (0.932) than for the rules (0.902). Details and
  per-document values: `tests/Technology Testing/benchmark/results/e6_tools_vs_pdfa11y.json`; row in
  [evaluation.md](evaluation.md) section 6.
- **Observations:** ODL's own tagged output is capped on 12 of 14 files (mostly non-embedded fonts); via the pdfa11y
  writer, ODL and Docling fail PER-06-D4 (empty structure element) on two files each, cause not analysed; without AI the
  most frequent remaining veraPDF failure is PDF/UA-1 7.3 (figure without alt text).
- **Tests:** no code changed.

## 2026-11-17 Thesis chapter 5 "System Evaluation" (draft)

- New files `docs/thesis/chapter5.tex`, `ch5_design.tex`, `ch5_remediation.tex`, `ch5_evaluation.tex`,
  `ch5_refinement.tex`, `ch5_findings.tex`, with the sections named by the author (5.1 Evaluation Design, 5.2/5.3
  evaluation of the two MuensterPDF artifacts, 5.4 Evaluation-Driven Refinement, 5.5 Findings). Every number is taken
  from the result files and documents named in the comment header of each file; `\texttt` throughout.
- The paragraphs on run-to-run variance were filled in from the E7 measurement (next entry); no red placeholders remain
  except the citation macros.

## 2026-11-17 Run-to-run variance of judge, item sample and generator (E7)

- **Trigger:** chapter 5 needed the variance hidden by single GenAI and pdfeval runs (`--depth quick`).
- **Setup:** 3 Test Files (`GPT`, `gesamt_mit_db2522`, `info_plagiate_prueflinge`), `auto` outputs of the
  2026-11-16 batch. A: same file, pdfeval 3x with an empty cache; B: 3 byte-variants (Info `/PdfevalProbe`), so the
  hash-seeded item sample differs; C: `auto` run 3x without stage cache (gemma-4-31B-it), each output evaluated once.
  pdfeval 1.5.0, DeepSeek-V4-Flash `quick`, with original. 27 evaluations, 9 remediation runs, sequential.
- **Result:** T identical in all 27; pooled SD of Q 0.008 in A, B and C, Q range per document up to 0.022; 3–6
  requirements per document changed assessment; status unchanged. The generator was reproducible: structure-element
  sequence and alt texts identical in 9/9 runs and to the 2026-11-16 output, despite real model calls. Variance of a
  single result is therefore judge variance. Details: `tests/Technology Testing/benchmark/results/e7_variance.json`,
  [evaluation.md](evaluation.md) section 6, L-SEM-05.
- **Thesis:** filled in chapter 5 (5.2 Run-to-Run Variance, 5.3 Repeatability with table `tab:ch5-variance`, E5/E7
  answers, threats to validity) and replaced the unsupported "noise about 0.02" wording in 5.4 by the measured values
  and an estimated standard error of a mean difference (0.003 over 14, 0.005 over 5 documents; assumption: independent
  noise of similar size).
- **Tests:** no code changed.

## 2026-11-17 OCR engines for the university VM (E8, measurement, no code change)

- **Trigger:** the author asked which OCR is faster and at least as effective, to speed up scans on the university
  VM. VM run records showed 92–112 s of PaddleOCR for the single scanned page of GPT.pdf.
- **Setup:** OCR-only benchmark (`tests/Technology Testing/scripts/ocr_engines/`) on the 4 rendered scan variants and
  GPT.pdf p. 13; PaddleOCR 3.7.0 model sizes, RapidOCR 3.10.0 (ONNX Runtime) with default and full-resolution
  settings, Tesseract deu+eng serial and 4 pages in parallel. Run on the Mac and, with the author's consent, on the VM
  in `~/ocrbench` (service untouched; folder deleted afterwards, 1.9 GB).
- **Result (VM):** current PaddleOCR (PP-OCRv6 medium) F1 0.994/0.993, 453 s per 4-page scan, 7.1 GB; RapidOCR
  PP-OCRv5 mobile at full resolution F1 0.995/0.996, umlaut recall 1.0, 15 s, 2.0 GB; with RapidOCR defaults F1
  0.984/0.985. Details: [technology-benchmark.md](technology-benchmark.md) §15, `results/e8_ocr_engines.json`,
  [evaluation.md](evaluation.md) section 6, row in [technology-stack.md](technology-stack.md).
- **Follow-up:** integrated and adopted as the default the same evening (next entry).

## 2026-11-17 RapidOCR as the default OCR (D47)

- **Trigger:** after E8 the author asked whether it is safe to integrate RapidOCR and agreed to integrate it if a
  pipeline comparison shows it is not worse.
- **Code:** new adapter `rapidocr` (`adapters/ocr/external_ocr.py::RapidOCRText`, `RapidOCRParams.model_size`) and
  runner `adapters/external/rapidocr_runner.py` (rapidocr 3.10.0, onnxruntime 1.31.0, isolated uv environment,
  `PDFA11Y_RAPIDOCR_CMD`); capability `rapidocr`; pipeline `rapidocr`; `baseline`, `hybrid`, `auto` use
  `rapidocr` (`model_size: medium`) with fallbacks `paddleocr` → `tesseract_ocr` → `none`. Test
  `test_rapidocr_command_language_and_pins`.
- **Pipeline A/B** (Mac, no AI, 7 inputs; [technology-benchmark.md](technology-benchmark.md) §15.4): the first runner
  version with PP-OCRv5 mobile split lines and lost headings and a list (rejected); with PP-OCRv6 medium success,
  veraPDF and pdfeval T equal, reference score 2 wins / 1 loss / 4 ties (decided by runtime), OCR 4–5 times faster on
  the Mac and about 7 times on the VM. Copying PaddleOCR's detection thresholds did not help and was reverted.
- **EasyOCR** measured afterwards at the author's question (VM: F1 0.993/0.990, 87 s per scan, 4.7 GB); not better
  than RapidOCR v6 medium.
- **VM:** benchmark folder `~/ocrbench` used twice with the author's consent and deleted (1.9 GB, 5.8 GB). After the
  author's confirmation deployed with `deploy/server/update.sh` (dry run first: only the D47 files differed; backup of
  `src` and `/etc/pdfa11y/env`). Check on the VM: `fixtures/pilot/scanned.pdf` and GPT.pdf with `baseline`
  succeeded, `rapidocr` without fallback; GPT.pdf uncached 17 s for the scanned page (before 92–112 s), 23 lines,
  run 85 s, peak RSS 208 MB; veraPDF 2 failed rules (7.3 figures without alt text, as expected without AI, and the
  withheld identification). Models 133 MB downloaded on the first run. Temporary copy of GPT.pdf deleted.
- **Docs:** D47, technology-benchmark §15, technology-stack, licensing (RapidOCR, ONNX Runtime), processing-pipeline,
  architecture, implementation, accessibility-requirements, limitations (L-OPS-01, new L-STR-08), research notes,
  evaluation E8, deploy/server/README; figures 00, 01 and 10 regenerated.
- **Tests:** `uv run pytest -q`: 207 passed (2026-11-17, 5 min 15 s). pdfeval unchanged.

## 2026-11-18 OCR engine per machine (`PDFA11Y_OCR_ENGINE`)

- **Trigger:** the author wants the previous OCR (PaddleOCR) on the local machine while the VM keeps RapidOCR (D47).
  Changing the shared pipeline YAML would have been reverted on the VM by the next `update.sh`.
- **Change:** setting `PDFA11Y_OCR_ENGINE` (`Settings.ocr_engine`) and `pipeline/config.py::apply_ocr_engine`, applied in
  `load_pipeline`: the named engine goes first in the default OCR chains of `baseline`, `hybrid`, `auto`; the others
  stay as fallbacks; single-engine comparison pipelines unchanged. `RapidOCRParams.model_size` default `tiny` →
  `medium` (also the runner default), so RapidOCR as a fallback uses the D47 models. Local `.env`:
  `PDFA11Y_OCR_ENGINE=paddleocr` (effective chain `paddleocr` → `rapidocr` → `tesseract_ocr` → `none`; before D47 it was
  `paddleocr` → `tesseract_ocr` → `none`). `.env.example` documents the variable. VM unchanged (variable unset).
- **Tests:** new `test_ocr_engine_setting_reorders_only_default_chains`; `uv run pytest -q`: 208 passed (2026-11-18,
  5 min 27 s).

## 2026-11-18 RapidOCR regression on GPT.pdf p. 13 fixed (box expansion 1.5)

- **Trigger:** the author's AI review compared two GPT.pdf outputs: with RapidOCR (VM) p. 13 had no table (PER-13), its
  cells as H3/H4 (PER-08) and "ßéñ" instead of "ß éñ" (PER-19); with PaddleOCR not. The author asked to test on the VM
  only and leave the local setup unchanged (local OCR stays PaddleOCR).
- **Analysis** (local run records run-c384f61ec227 RapidOCR vs run-a2473325b877 PaddleOCR): `genai_tables` proposed the
  4x3 table in both runs; with RapidOCR it was rejected ("text belongs to ['H3', 'H4']") because the cells were headings
  after the rules and `llm_refine`; the line boxes and grouping on the page differed slightly. A probe of RapidOCR
  settings on the page: `Det.unclip_ratio` 1.5 (PaddleOCR's value) restores "ß éñ"; batch size had no effect.
- **Change:** `rapidocr_runner.py` `Det.unclip_ratio` 1.5. Deployed to the VM (backup
  `/opt/pdfa11y/backup/app-src-D47-2026-11-18.tgz`; also carries the `PDFA11Y_OCR_ENGINE` code, unset there).
- **Check on the VM:** `auto` on GPT.pdf (run-955464c93cb4, gemma-4-31B-it via uniGPT, one run): table accepted, no
  headings in it, "ß éñ", veraPDF-compliant, 177 s. Rule-only `rapidocr` on 7 inputs: word F1 as PaddleOCR, veraPDF
  unchanged, mean reference score 0.784 (PaddleOCR 0.788). Temporary input copies deleted.
- **Tests:** conftest now also disables RapidOCR (`PDFA11Y_RAPIDOCR_CMD=false`) and empties `PDFA11Y_OCR_ENGINE` in unit
  tests (since D47 they had started the real RapidOCR). New `test_rapidocr_runner_settings_match_paddleocr` and opt-in
  `test_rapidocr_gpt_page13_lines` (`PDFA11Y_TEST_REAL_OCR=1`; passed locally with real RapidOCR). PER-13/PER-08 depend on
  the LLM steps and are covered by the VM end-to-end check, not by a unit test. `uv run pytest -q`: 209 passed,
  1 skipped (4 min 29 s).
- **Open:** the chain rules → `llm_refine` → table guard remains sensitive to small box differences (L-STR-08); a
  general fix in the table guard (rule-made headings inside a proposed table may become cells) is possible but not done.

## 2026-11-18 Short run status by default (`GET /runs/{id}`)

- **Trigger:** the author found the status response far too long for polling.
- **Change:** `GET /runs/{id}` returns `api/app.py::run_summary` by default: `run_id`, `status`, `pipeline`, `route`,
  `duration_s`, `verapdf_compliant`, `error`, `incomplete_steps` (adapters with status partial/failed/unavailable, only if
  any), `output_pdf` (download path, if an output exists) and `details`. The previous full record (stages, decisions,
  metrics, artifacts, …) with `?details=true`. `GET /jobs/{id}` unchanged.
- **Compatibility:** clients that read `status` or `error` keep working; clients that read `stages`, `metrics` or
  `route.pipeline` need `?details=true` (the repository's own clients only read `status`; `scripts/verify_readme.sh`
  unchanged).
- **Docs:** api.md, ANLEITUNG.md, deploy/server/README.md, thesis ch4_environment.tex (listing comment), openapi.json
  regenerated. Test `test_api.py` checks the summary fields and `?details=true`.
- **University VM:** deployed on 2026-11-18 after the author confirmed it, as a single-file update of `api/app.py`
  (the rest of the VM tree, without D48, unchanged; backup `/opt/pdfa11y/backup/app.py.before-run-summary-2026-11-18`),
  after the running job had finished; service restarted, `/health` ok, summary checked on run-d900d53f6348.

## 2026-11-18 Formula stage on the VM measured (E9, no code change)

- **Trigger:** the author asked why GPT.pdf takes as long on the VM (RapidOCR) as locally (PaddleOCR). Stage
  comparison: AI steps ~88 s on both (remote), CPU steps about twice as slow on the VM; `formula_recognition` 60 s vs
  29–34 s.
- **Measured on the VM** (scratch folder `/tmp/fxbench`, deleted; service unchanged): layout ~18 s, VLM ~5 s,
  PP-FormulaNet cross-check ~37 s. Smaller layout models lose the inline formula; smaller FormulaNet models match fewer
  T9 formulas (2/5 instead of 3/5); oneDNN does not help; PaddleOCR's ONNX mode cannot be installed (package only on a
  Baidu server, timeouts). Details: [technology-benchmark.md](technology-benchmark.md) §16, `results/e9_formula_vm.json`.
- **Not adopted.** Proposed instead (not implemented): run the formula stage's local models in the background while
  the AI structure steps wait for uniGPT.

## 2026-11-18 Local vs VM run on GPT.pdf compared with pdfeval (E10, no code change)

- One `auto` run of `GPT.pdf` on the Mac (PaddleOCR, per-machine setting) and one on the university VM (RapidOCR, D47),
  both without cache; both outputs judged on the Mac with pdfeval (DeepSeek-V4-Flash, `--depth quick`, `--original`).
- Result: both veraPDF UA-1 compliant, T 0.960 each; Q 0.902 (local) vs 0.939 (VM). The structure trees differ only in
  two headings on the scanned p. 13, where the VM outline is the more consistent one. The S/Q gap is mostly sampling:
  the quick sample is seeded with the file hash, so the two files were judged on different items. Run time 184 s vs
  186 s. Details: [evaluation.md](evaluation.md) (E10), `results/e10_local_vs_vm.json`.
- The local output is not new: its structure tree (roles, texts, alt texts) is identical to every local `auto` run of
  `GPT.pdf` since 2026-11-16 12:13 (run-afd999822988 … run-669ed5a5fb04). The pdfeval findings on it (PER-08, PER-10,
  OPE-06) concern pages that are the same in both outputs; E7 already reported PER-08 and OPE-06 as minor or not met for
  this state, depending on the sampled items.
- History of the p. 13 headings in all stored local runs: the rules tag *Research note: sample observations* as H1
  (font-size cluster, ratio 2.27). Up to 2026-11-15 `llm_refine` (gemma-4) mostly corrected it to H2, though not in every
  run (H1 e.g. in run-74ad56003002, run-9cc15fd6c9aa). Since the caption-pairing fix of 2026-11-16 (157 instead of 156
  blocks sent) gemma-4 no longer makes this correction (run-afd999822988 onwards). *Scanned table* was P in every
  PaddleOCR run since 2026-11-07. Over the whole document PER-08 did not get worse with that change (s 0.25 → 0.75,
  `results/caption_pairing_gpt_2026-11-16.json`); the p. 13 heading level depended on the AI answer, not on a rule.

## 2026-11-18 Subheadings below headings larger than the first heading (D48)

- **Trigger:** the author asked why GPT.pdf p. 13 now had two H1 ("SCANNED DOCUMENT PAGE", "Research note"). The
  rules always produced two H1 there, because heading styles larger than the first heading's were all floored to H1;
  `llm_refine` used to correct it, but stopped after the caption-pairing fix of 2026-11-16 (E10 entry above).
- **Change:** `rule_based` level normalisation: in a run of consecutive headings larger than the first heading, a
  clearly smaller one (≤ 0.9 × font size) becomes H2 (`SUBHEADING_FIX`, `SUBHEADING_SIZE_RATIO`). Two drafts were
  dropped because the comparison showed wrong hits (OCR line instead of "Research note"; second story on the
  wissen_leben front page); see D48.
- **Check:** old/new without AI on 28 inputs: 26 unchanged, GPT.pdf p. 13 as intended, one false heading in
  wissen_leben H1 → H2. GPT.pdf `auto` with AI (run-21fc3d62b6bb): only "Research note" H1 → H2, veraPDF compliant,
  176.9 s. `results/d48_subheadings.json`.
- **pdfeval** (DeepSeek-V4-Flash, quick, one run): Q 0.915, S 0.870 (before 0.902 / 0.845). Because the quick sample
  differs per file, only the p. 13 item is attributable: PER-08-S1 judged H1/H2 there as correct and flagged only that
  *Scanned table* is not a heading (2/4; the VM output with RapidOCR, which tags it H2, got 4/4 in E10).
- **Tests:** new `test_larger_headings_than_the_first_keep_their_order`; `uv run pytest -q`: 210 passed, 1 skipped.
- **Documentation:** D48, processing-pipeline §3, implementation §5, accessibility-requirements (PER-08), evaluation,
  figure 03a. Not deployed to the university VM.

## 2026-11-19 New API keys get GenAI by default (D49)

- **Trigger:** the author wants every key they issue to have the AI functions without setting an option.
- **State before:** `allow_ai` defaulted to `False`; `hybrid` was not among the default pipelines. On the university
  VM all three user keys already had `ai=True` (`pdfa11y keys list`, 2026-11-19); the admin key has `ai=False`, which
  does not matter because admin keys skip the check.
- **Change:** `KeyStore.create(allow_ai=True)`, column default `True`, CLI `--allow-ai/--no-ai` (default on),
  `hybrid` added to `DEFAULT_PIPELINES`. Tests that need a key without GenAI now pass `allow_ai=False`; the pipeline
  test uses `image_first` as the pipeline outside the allowed list.
- **Tests:** new `test_new_keys_get_genai_by_default`; `uv run pytest -q`: 211 passed, 1 skipped.
- **Documentation:** D49, L-OPS-17 (no per-key budget), implementation §12, api, architecture, ANLEITUNG §11/12,
  `deploy/server/README.md`. Not deployed to the university VM.

## 2026-11-19 Compact architecture figure (figure 15, no code change)

- **Trigger:** the author sent the SciA11y overview (extractors → intermediate representation service → HTML) as the
  intended style and asked for the current architecture in the same style.
- **Change:** `fig15` in `Architektur Grafiken/_build/build_figures.py` draws `15_architecture_compact`
  (SVG/PDF/PNG): stage outputs (OCR → grounded layout, rule-based structure → LLM refine and tables, existing tags,
  language/title/formulas → VLM alt text) meet in the DocumentIR hexagon; the grounded writer with UA fixups produces
  the PDF/UA output, validated by veraPDF and pdfeval. Content taken from figure 00; the fan-in simplifies the
  sequential stages, which all read and extend the same IR.

## 2026-11-20 Thesis section on operation and scalability (no code change)

- **Trigger:** the author asked whether several users on the server are processed one after another, how online
  services handle more users, and asked for a text for chapter 6.
- **Finding:** on the university VM `PDFA11Y_WORKER_CONCURRENCY=1` (read-only check of `/etc/pdfa11y/env`,
  2026-11-20; 8 vCPU, 15 GB RAM); the worker claims the oldest queued run (`db.py`), so runs of different users are
  processed strictly in order of arrival. Recorded as L-OPS-18; architecture §deployment table updated.
- **Change:** new `docs/thesis/ch6_scalability.tex` (operating model, memory per run, common scaling approaches with
  `\citeTBD`, state table, ordered path towards larger-scale operation); thesis README section for chapter 6.
- **Not evaluated:** memory of the permanent services; whether two runs with RapidOCR fit on the VM. No change to
  the VM.

## 2026-11-20 Correction: Docling CodeFormula time in D24 (documentation only)

*Superseded by the T9b entry below: the re-measurement showed that the 397 s were inference time, not download.*

- **Trigger:** the author asked why CodeFormula took 397 s, since other projects use it without such delays.
- **Finding:** `tests/Technology Testing/scripts/bench_formula_docling_pdf.py` starts the timer before
  `DocumentConverter.convert`, which loads (and on first use downloads) the layout and CodeFormula models; the
  protocol note in `results/T9_formula.json` says "397 s/Seite inkl. Modell-Download". It was a single cold run on the
  Mac CPU. D24 had shortened this to "397 s per page".
- **Change:** D24 now states that the time includes download and loading and that the warm inference time was not
  measured. No code change; no new measurement.

## 2026-11-20 Formula recognition re-measured cold vs warm, with memory (T9b)

- **Trigger:** the author asked why Docling CodeFormula took 397 s and whether formula recognition can move to GenAI;
  the memory per run limits parallel runs on the VM (L-OPS-18).
- **Change:** new script `tests/Technology Testing/scripts/bench_formula_warm.py` (load and inference timed
  separately, peak RSS, fresh process per configuration); results in
  `tests/Technology Testing/results/T9b_formula_warm.json`. No code change in pdfa11y.
- **Results (Mac, GPT.pdf p. 6):** CodeFormula warm 398–406 s per page (automatic device) and 443–465 s (CPU), load
  4 s, 2.0 GB: the 397 s of T9 were inference, so the earlier correction (download) was wrong and D24 now states the
  measured times. PP-FormulaNet 5 s for 5 formulas, 1.5 GB, exact 3/5; gemma-4 via uniGPT 4.7 s, exact 5/5, 0.0011
  credits (one run). PP-DocLayout 1.0–1.1 GB. Whole `baseline --no-ocr` run: largest process 1.7 GB, so the 8.7 GB
  of 2026-11-08 were not reproduced (cause undocumented).
- **Documentation:** D24, technology-benchmark §(Kosten der Korrekturen) Nachtrag, L-OPS-01, evaluation.md row T9b,
  thesis `ch6_scalability.tex`.
- **University VM (same day, author's go-ahead):** baseline `--no-ocr` on GPT.pdf as user `pdfa11y` with a
  temporary `PDFA11Y_HOME` (no entry in the production database, temporary directory deleted afterwards). Single run
  81 s, formula stage 57.8 s, largest process 1.5 GB, memory in use 2.9 GB; two runs in parallel 105/108 s, 4.25 GB.
  Formula stage on the VM: PP-DocLayout 16.8 s for 3 candidate pages, PP-FormulaNet 31.3 s (11.9 s load, 17–19 s for
  5 formulas). Run database (read only): no fallback from RapidOCR to PaddleOCR. Recorded in L-OPS-01, L-OPS-18,
  evaluation.md T9b, `ch6_scalability.tex`. No setting changed on the VM.

## 2026-11-20 Narrower formula candidate pages, no cross-check in hybrid (D50)

- **Trigger:** the author asked to make the formula stage more efficient without breaking what works, and to check
  it with the semantic evaluation.
- **Change:** `formula_recognition` 1.1: `formula_candidate_pages` gets `photo_white_min` (0.5; Figure counts only
  if its rendered box is mostly white, `figure_white_share` via pypdfium2 at 72 dpi) and `skip_arrow_only` (true);
  candidate pages are computed once per run. `hybrid.yaml`: `cross_check: false`. Old behaviour via
  `photo_white_min: 0`, `skip_arrow_only: false`, `cross_check: true`.
- **Checks:** see D50 and `tests/Technology Testing/benchmark/results/e11_formula_candidates.json`.
  - No AI, 27 documents: formulas identical 27/27, boxes 89/89, candidate pages 114 → 67, stage 320.8 → 259.9 s.
  - GenAI, 9 Test Files (rerun from structure, gemma-4-31B-it, one run each; pdfeval DeepSeek-V4-Flash quick, one
    run each): 0 role and 0 LaTeX changes, 2 fewer `needs_review` (GPT.pdf), 2 alt-text paraphrases, T identical
    9/9, mean Q 0.8894 → 0.8877 (within sampling noise; db2522 with identical IR differs by 0.016), formula stage
    152.0 → 88.7 s.
- **Tests:** 2 new tests in `tests/test_formulas.py`; `uv run pytest -q`: 213 passed, 1 skipped. pdfeval unchanged.
- **Documentation:** D50 (register + entry, D24 note), processing-pipeline, implementation (§ formula, tests, count),
  technology-stack (PP-FormulaNet), limitations (L-SEM-07, new L-SEM-26), evaluation (E11), ANLEITUNG, technology
  benchmark note, research notes, thesis ch4 (table, listing, text, register D1–D50) and ch5 (technology table),
  figure 04 text in `build_figures.py` (all figures regenerated).
- **Not done:** deployment to the university VM (needs the author's confirmation); measurement of the effect on the
  VM after the change.

## 2026-11-20 University VM: two parallel runs (server change, author's confirmation)

- **Trigger:** the author confirmed "Punkt 1": run two remediations at the same time on the VM.
- **Basis:** T9b on the VM (two parallel baseline runs of GPT.pdf: 4.25 GB in use of 15.6 GB, 105/108 s instead of
  81 s each); no fallback from RapidOCR to PaddleOCR in the VM's run database.
- **Change:** `/etc/pdfa11y/env` `PDFA11Y_WORKER_CONCURRENCY=1` → `2` (backup
  `/etc/pdfa11y/env.bak-2026-11-20-concurrency`); no run was active; `systemctl restart pdfa11y-api`; `/health` ok.
  No code deployed (D48–D50 are still local only).
- **Check:** two baseline runs (GPT.pdf, info_plagiate_prueflinge.pdf; Test Files, no AI) queued together as
  job-accfcbe8da7f: claimed by workers `pdfa11y-api:3644884/1` and `/0` within 0.1 s, ran side by side, 105.7 s
  (succeeded) and 45.8 s (partial, as usual for this document); memory in use 4.6 GB during the runs. Temporary files
  removed.
- **Open risk:** two runs that both need the PaddleOCR fallback could exceed `MemoryMax=14G` (L-OPS-18); the API now
  sends up to 2 × `PDFA11Y_AI_CONCURRENCY` (2) = 4 parallel requests to uniGPT, the per-key limit (D43).
- **Documentation:** L-OPS-18, architecture (deployment table), `deploy/server/README.md`, thesis `ch6_scalability.tex`.

## 2026-11-20 Fix: Figures outside the visible page crashed the formula and alt-text stages

- **Trigger:** the author's local run run-87f33163a938 (`01030000000030.pdf`, 1 page, auto → hybrid): `formula_recognition`
  and `genai_alt_text` failed with `ValueError: Coordinate 'right' is less than 'left'`. Both Figures of the page lie
  completely outside the visible page (x from −419 to −93 pt; page 510 × 737 pt).
- **Cause:** formula stage: the new D50 white-share crop (`figure_white_share`) clamped only the left/top edge, so a
  box left of the page became inverted — a regression of D50 (the D45 rule did not crop). Alt text: `render.crop_png`
  had the same problem before D50; there the whole step failed and was rolled back, so no Figure of such a page got an
  alt text.
- **Change:** `figure_white_share` clamps the box to the rendered page and gives a Figure without visible area the
  share 1.0 (kept, D45 rule). `render.visible_on_page` and a clamped `crop_png`; `genai_alt_text` skips Figures that
  are not visible, counts them (`offpage_skipped`) and adds the warning `enrich.figure_outside_page` (PER-02). Their
  tagging is unchanged (still Figure without alt text); turning invisible images into artifacts was not decided.
- **Check:** formula and alt-text stages on the stored IR of run-87f33163a938 without AI (document is not a Test File,
  so nothing was sent): formula stage ok, 2 inline formulas found (PP-FormulaNet, as the VLM was switched off for the
  check); alt text ok, 2 Figures skipped, 0 AI calls. New test
  `test_figure_outside_the_page_does_not_break_formulas_or_alt_text`; `uv run pytest -q`: 214 passed, 1 skipped.
- **Documentation:** D50 (point 4), processing-pipeline (`genai_alt_text`), implementation (`render.py`, tests, count).

## 2026-11-20 Invisible off-page content and operator glyphs in inline formulas (D51)

- **Trigger:** the author's PAC check of run-87f33163a938 (`01030000000030.pdf`): white-block Figures without alt
  text, nonsense paragraphs, text without spaces, equation (10) not recognised.
- **Findings:** the page still draws the other half of a two-page spread outside the page (x < 0); equation (10)
  failed matching because the "=" glyph boxes reach 7 pt below the detected box; the "+" of (11)/(12) were left in
  the paragraph; the formula stage would not have run on the corrected IR (`maybe_formulas` did not know
  `TeXCMMaths*`); missing spaces (L-SEM-10) and wrong glyph names (new L-SEM-27) come from the source.
- **Change:** `rule_based` `detect_offpage` / `visible_box` (`offpage_artifacts`); `formula_recognition`
  `inline_tolerant` with `OPERATOR_FONT`; engine condition `maybe_formulas` counts fonts named *Math*.
- **Checks:** see D51 and `e12_offpage_inline_formulas.json` (structure 51/52 identical, formulas 27/28 identical
  LaTeX, end to end veraPDF 2 → 0 failed rules). New `tests/test_offpage.py` (2 tests) and one formula test;
  `uv run pytest -q`: 217 passed, 1 skipped. An empty `tests/test_rule_based.py` created by mistake during the work
  was removed.
- **Documentation:** D51, processing-pipeline, implementation, limitations (L-SEM-10 example, new L-SEM-27),
  evaluation E12, figure 03a text (figures regenerated).
- **Not done:** VM deployment; missing spaces (ActualText, L-SEM-10) — a separate decision.

## 2026-11-20/21 Word spaces, columns, charts, URL join, off-page fixes; pdfeval coherence rules (D52–D54, ADR-0016/0017)

- **Trigger:** the author's runs and PAC checks of `01030000000030.pdf` (no space characters, link cut at "10.") and
  `01030000000038.pdf` (interleaved columns, charts as tables, font errors), a review of GPT.pdf p. 10 (wrong
  ActualText), and the request to check that pdfeval finds what was found by hand (semantic evaluation of
  `01030000000038.pdf` with the author's consent).
- **pdfa11y changes:**
  - D52 `word_spaces` 1.3 (new enrich step in baseline and hybrid; layout records `space_char_after/_before`, IR
    schema 1.2.0 with migration; `ua_fixups` drops an ActualText on an LBody that receives a nested list).
  - D53 narrow column gutters in XY-cut (`narrow_col_gap_em` 0.6).
  - D54 chart grids are not tables; their figures keep their labels.
  - `navigation_links`: a URL split into touching runs on one line is joined (`url_same_line`); punctuation stays out.
- **pdfeval changes:** catalogue 1.6.0 (UND-03-D2 honours ActualText/Alt, ADR-0016) and 1.7.0 (PER-09-D3, PER-13-D3,
  UND-03-D3, 116 rules, ADR-0017).
- **Checks:** E13 (`e13_word_spaces.json`), E14 (`e14_columns_charts.json`), pdfeval validation on 37 PDFs; several
  first versions failed their check and were changed before adoption (see D52–D54 and ADR-0017). The font errors of
  `01030000000038.pdf` are not caused by pdfa11y (L-WR-14).
- **Tests:** pdfa11y 229 passed, 1 skipped (new: `test_word_spaces.py` 9, `test_xycut_narrow.py` 3, more in
  `test_offpage.py`, `test_navigation.py`; IR migration); pdfeval 140 passed (new: `test_actualtext_spaces.py`,
  `test_coherence_checks.py`, rule cases).
- **Documentation:** D52–D54 + register, ADR-0016/0017, limitations (L-LAY-01 and L-SEM-10 partly mitigated, new
  L-SEM-28, L-WR-14), processing-pipeline, pipelines, implementation, ir.md, evaluation (E13, E14, pdfeval rules),
  accessibility-requirements (PER-09, PER-13, UND-03), technology-stack, research notes, thesis README (state after the
  chapters), pdfeval README.
- **Not done:** deployment to the university VM (needs confirmation); thesis chapters 4/5 keep their dated state.

## 2026-11-21 Gap documented: no footnote detection in baseline/hybrid (L-SEM-29)

- **Trigger:** the author's run run-520c2d1238bb (`01030000000066.pdf`): footnotes at the bottom were tagged as P.
- **Finding:** `rule_based` has no footnote rule; `footnotes.py` (D19) adds Lbl and Link/Ref only for existing Note
  tags (preserve). The gap was not listed as a limitation; now L-SEM-29. No code change.

## 2026-11-21 Footnotes in rebuild (D55)

- **Trigger:** L-SEM-29 on the author's run run-520c2d1238bb (`01030000000066.pdf`); the author agreed to implement it
  and to send the document to uniGPT for pdfeval.
- **Change:** `rule_based.detect_footnotes` (Note + Lbl, split per footnote), `navigation_links` footnote links with
  `ref_ids`, writer `_set_refs` (/Ref both ways), `ua_fixups._fix_note_ids` (PDF/UA-1 7.9-1).
- **Checks:** E15 (`e15_footnotes.json`): structure identical in 47/55 documents, the 8 changed ones only P → Note
  (all real footnotes); end to end veraPDF and T unchanged, S +0.004 to +0.035 (one run each). The first version
  failed veraPDF 7.9-1 (Note without ID) and was fixed before adoption.
- **Tests:** new `tests/test_footnotes_rebuild.py` (2); `uv run pytest -q`: 231 passed, 1 skipped.
- **Documentation:** D55, L-SEM-29 (partly mitigated), processing-pipeline, implementation, ua_fixups table.
- **Process note:** a documentation script was first run through an unquoted shell heredoc; the shell tried to run
  the Markdown backticks as commands (all "command not found"); nothing was written, and the step was repeated with a
  quoted heredoc.

## 2026-11-21 Captioned figures get VLM alt text (D56)

- **Trigger:** the author's run run-59c5355415fd (`01030000000066.pdf`, route R4): the figure kept the caption as alt
  text; the author judged this insufficient and agreed to send the figures of `01030000000038.pdf` and
  `01030000000066.pdf` to uniGPT.
- **Change:** pipeline `figures.yaml` (baseline + `genai_alt_text` + `genai_long_description`), router rule R2c and
  `RouterConfig.captioned_figures_genai`, route `figures` in `auto.yaml`; routing figure 08 (and 00, 15) regenerated.
- **Checks:** E16 (`e16_figures_route.json`): figure rules 1.0 on all four documents, veraPDF 2 → 0 on two Test
  Files, structure otherwise identical; S differences outside figure rules are sampling noise. New limitation
  L-SEM-30 (unverified decorative decisions).
- **Tests:** new `tests/test_router_figures.py` (6), `figures` in the built-in pipeline test; `uv run pytest -q`:
  237 passed, 1 skipped.
- **Documentation:** D56 + register, architecture (router table), pipelines, processing-pipeline, implementation,
  limitations (L-SEM-01, L-SEM-30), evaluation (E16), accessibility-requirements, research notes, thesis register.
- **Not done:** deployment to the university VM (needs confirmation).

## 2026-11-21 Title from a running header or footer (D57)

- **Trigger:** review of the author's pdfeval run on run-59c5355415fd (`01030000000066.pdf`): OPE-04-D2/S1 failed
  because the title was the file name. The author declined the page-number fix ("18" tagged as P does not hurt
  understanding) and asked for the title fix.
- **Change:** `rule_semantics.running_title` and param `title_from_running_text` (before the file-name fallback);
  figure 04 regenerated.
- **Checks:** E17 (`e17_running_title.json`): 2 of 5 file-name titles replaced over 68 stored documents; end to end
  only OPE-04-S1 changed (0 → 1.0 on 066 and 052); structure, veraPDF and integrity unchanged.
- **Consent:** the author allowed pdfeval semantic evaluation (uniGPT) for all documents in all future tasks
  (2026-11-21); `01030000000052.pdf` was therefore also judged semantically.
- **Tests:** new `tests/test_running_title.py` (4); `uv run pytest -q`: 241 passed, 1 skipped.
- **Documentation:** D57 + register, processing-pipeline, accessibility-requirements (OPE-04), implementation,
  evaluation (E17), thesis register.
- **Not done:** deployment to the university VM (needs confirmation).

## 2026-11-21 pdfeval: PER-07-S1 outline with content blocks (ADR-0018, catalogue 1.8.0)

- **Trigger:** the author's pdfeval run on `out/batch_2026-11-21_115242/01030000000066.pdf` (after D57) still gave
  `baseline_not_met`; the only cause was PER-07-S1 = 0. The judge saw no paragraphs because `_outline` listed only
  groups, headings and L/Table/Figure/TOC. The author asked for this fix (proposal 1).
- **Change:** `pdfeval/semantic/inputs.py::_outline`: content blocks (P, Note, Caption, …) with text start, lists,
  tables and figures as one block (entry count, figure Alt), runs of more than 3 equal blocks shortened, visible
  truncation note; PER-07-S1 1.1.0 / prompt 1.1; catalogue 1.8.0.
- **Checks:** E18 (`e18_per07_outline.json`): 066 PER-07-S1 0 → 0.75, status `baseline_met_with_findings`, other
  semantic rules identical; over 17 applicable documents 8 higher, 6 equal, 3 lower; reversed-order control stays 0;
  the flat fixture `good.pdf` fell 2 → 0 (new L-EVAL-17). R-30 resolved.
- **Tests:** two new tests in `pdfeval/tests/test_semantic.py`, catalogue version assertion 1.8.0;
  `cd pdfeval && uv run pytest -q`: 142 passed; `uv run pytest -q`: 241 passed, 1 skipped.
- **Documentation:** pdfeval ADR-0018 and README, accessibility-requirements, evaluation (E18), limitations
  (R-30, L-EVAL-17), technology-stack, research notes.
- **Not done:** PER-07-S1 rubric for flat trees (L-EVAL-17, needs a decision); VM deployment (needs confirmation).

## 2026-11-21 Single running line as Pagination (D58); pdfeval PER-19-S1 with figures (ADR-0019, catalogue 1.9.0)

- **Trigger:** the author's pdfeval run on `out/batch_2026-11-21_122203/01030000000100.pdf` (hybrid,
  run-c672122c314e): `baseline_not_met` because of OPE-04 (file-name title) and PER-19-S1 = 0.5 (chart labels in a
  raster image). The author agreed to both proposed fixes (pdfeval input for PER-19-S1, D58 variant without AI).
- **pdfa11y change (D58):** `rule_based._running_line`, `RUNNING_PNUM_RE`, param `running_line_artifacts`;
  `running_title` from three words; figures 03a and 04 regenerated.
- **pdfeval change:** `semantic/inputs.py::_figures_on_page` and `text_image` (figures with position and Alt, rules
  (a)–(d) in the note); PER-19-S1 1.1.0, prompt 1.2 (1.1 was a draft that turned out too lenient); catalogue 1.9.0.
- **Checks:** E19 (`e19_running_line_per19.json`): D58 first version hit ISCED code rows and was tightened; end to end
  only OPE-04 changed; PER-19-S1 prompt 1.2 passing pages 19 → 23 of 26, control without Alt stays 2. R-31, R-32
  resolved; new L-EVAL-18.
- **Tests:** new `tests/test_running_line.py` (4), one new pdfeval test, catalogue assertion 1.9.0;
  `uv run pytest -q`: 245 passed, 1 skipped; `cd pdfeval && uv run pytest -q`: 143 passed.
- **Not done:** a new hybrid run of `01030000000100.pdf` with D58 (would send the page to uniGPT generation again);
  VM deployment (needs confirmation).

## 2026-11-21 Outlined equations as glyph-run Figures (D59); pdfeval PER-19-S1 with Formula elements (ADR-0020, catalogue 1.10.0)

- **Trigger:** the author's run on `01030000000111.pdf` (auto → `figures`, run-54d8563bd8a1): the three display
  equations were not recognised and not included; they are outlined glyphs and became 34 Layout artifacts.
- **pdfa11y change (D59):** `rule_based._glyph_runs`, param `vector_glyph_runs`; figure 03a regenerated.
- **pdfeval change:** `_figures_on_page` also lists Formula elements; PER-19-S1 1.2.0, prompt 1.3; catalogue 1.10.0.
- **Checks:** E20 (`e20_glyph_run_formulas.json`): glyph runs in 2 of 57 stored documents; on 111 3/3 equations
  recognised locally with MathML and spoken alt, veraPDF 0; PER-19-S1 0.5 → 1.0 with catalogue 1.10.0; the formula
  A/B on 6 pages changed only pages with formulas lacking extractable text. R-33, R-34 resolved; new L-EVAL-19.
- **Tests:** new `tests/test_glyph_runs.py` (2), one new pdfeval test, catalogue assertion 1.10.0;
  `uv run pytest -q`: 247 passed, 1 skipped; `cd pdfeval && uv run pytest -q`: 144 passed.
- **Not done:** a new routed (`figures`) run of 111 (would send the page to uniGPT again); VM deployment.

## 2026-11-21 End markers in rule-based formula speech (D60)

- **Trigger:** review of the author's pdfeval run on the D59 output of `01030000000111.pdf`: PER-14-S1 = 2 for
  equation (2), whose spoken text was ambiguous. Status `baseline_not_met` only because of the title "7. THEORY"
  (OPE-04-S1 0.25); minor findings PER-02 (photo alt without labels), OPE-06 (heading "THEORY", source content),
  UND-04 "P6238" (supplemental, source content).
- **Change:** `latex_speech._Reader._end`, `WORDS` keys `end_frac`, `end_root`; double-comma cleanup.
- **Checks:** E21 (`e21_formula_speech_end.json`): 4 of 42 stored formulas change; PER-14-S1 0.833 → 1.0 on 111. R-35.
- **Tests:** one new test in `tests/test_formulas.py`; `uv run pytest -q`: 248 passed, 1 skipped (pdfeval unchanged).

## 2026-11-21 One FontDescriptor per embedded font subset (D61)

- **Trigger:** the author's pdfeval run on `out/batch_2026-11-21_133503/01030000000038.pdf`: Q capped at 0.40 by the
  blocker PER-19 (veraPDF 7.21.4.1-2, 7.21.5-1); all failed checks on `/TT1 ArialMT`.
- **Cause:** `/TT0` and `/TT1` share one non-embedded FontDescriptor; the subset embedded for `/TT0` served `/TT1`.
  L-WR-14 had named the wrong fonts (Univers); corrected (R-36).
- **Change:** `ua_fixups._unshare_descriptors` (called in `_embed_missing_fonts`).
- **Checks:** E22 (`e22_font_descriptor_unshare.json`): 038 veraPDF 3 → 0, Q 0.40 → 0.94; 2516/2522 without font
  failures. Remaining on 038: PER-20-D1 counts chart labels in a Figure as running text (pdfeval, not changed).
- **Tests:** new `tests/test_font_descriptor_unshare.py` (2); `uv run pytest -q`: see below.

## 2026-11-25 Documentation of D62–D77 in `docs/`

- **Trigger:** the documents under `docs/` ended at D61 (2026-11-21); D62–D77 existed in the code and partly in the
  thesis chapters only. The author had asked to fix first and document afterwards.
- **Changes (documentation only, no code):**
  - `design-decisions.md`: register rows and entries D62–D77 (context, decision, check; "undocumented" where no
    alternatives or measurements were recorded). Sources: code comments, `tests/Technology Testing/benchmark/results/
    e23_batch44/`, the thesis chapters and the session record of 2026-11-21/22.
  - `processing-pipeline.md`: parse (D75), OCR `tiny` (D73), layout (D68), rule-based structure (D64, D68, D69, D74,
    D77), new section 3.2a `tableformer_tables` (D72), `llm_refine` heading guard (D77), `genai_tables` spanning cells
    (D72), enrich rows `genai_title` and `strikethrough`, title chain (D64–D66, D71), formula speech (D62), navigation
    (D63, D67), `word_spaces` 1.4–1.6 (D63, D69, D75), writer attribute and dead links (D67, D74), repairs (D61, D63),
    validation (pdfeval catalogue 2.2.0, `PDFA11Y_PDFEVAL=off` locally and on the VM).
  - `pipelines.md`: all 18 pipelines, router `baseline_title`, new adapter parameters.
  - `implementation.md`: adapter count 32, new switches and functions, new section 9a, test files, test counts.
  - `architecture.md`: stage table, routes and router rules R3/R4 (D66), D70, D76.
  - `technology-stack.md` (TableFormer used, Latin Modern Math, RapidOCR `tiny`), `licensing.md` (GUST Font License,
    Docling), `limitations.md` (L-STR-09/10, L-SEM-31/32, L-OPS-19/20), `evaluation.md` (recorded evaluations of
    D64–D75).
- **Tests:** `uv run pytest -q`: 319 passed, 1 skipped (2026-11-25, 5 min 20 s); `cd pdfeval && uv run pytest -q`:
  158 passed. The full suite now also covers D77 (`test_heading_guard_holds_for_every_proposal`).
- **Not covered by this entry:** code changed on 2026-11-23 outside this documentation work (`adapters/ocr/quality.py`,
  `tesseract.py`, `external_ocr.py`, `text_layer.py`, `adapters/ai/gateway.py`, `base.py`, `prompts.py`,
  `stage_adapters.py`, `openai_compat.py`, `pipeline/router.py`, `pikepdf_parser.py`, `scripts/refinement_benchmark.py`
  and the tests `test_ai_output_recovery.py`, `test_ocr_quality.py`, `test_refinement_benchmark.py`). Only the
  sections "Existing OCR encoding check" and "Invalid GenAI responses and reference-role guards" of
  `processing-pipeline.md` describe parts of it; decision entry, rationale and results: undocumented.
- **Not done:** pdfeval ADRs 0021–0026 and `pdfeval/docs`; VM deployment of D75–D77.

## 2026-11-25 pdfeval ADR-0021 to ADR-0028

- **Changes (documentation only):** `pdfeval/docs/adr/` ADR-0021 (artifact text outside the CropBox, 1.12.0), ADR-0022
  (OPE-07-S1 after WCAG 2.4.4 with paragraph context, 1.12.0), ADR-0023 (struck lines out of the OCR comparison,
  German Tesseract model, 1.14.0), ADR-0024 (title equal to file name, 1.14.0), ADR-0025 (PER-19-S1 severities
  Minor/Major/Critical, `critical_max_score`, `strict_blockers: deterministic`; 2.1.0, scoring 1.6.0), ADR-0026
  (OPE-08 columns, TOC hints, PER-10-D1, PER-17-D1, `resolved_by`; 2.2.0), ADR-0027 (core/supplemental after WCAG 3,
  28/15; 2.0.0, author's decision), ADR-0028 (smaller changes: PER-20-D1 1.1.0, PER-19-D2 blank scan pages, parallel S
  rules, `max_tokens_cap`). The thesis already cited ADR-0021 to ADR-0026; ADR-0027/0028 close versions that had no ADR.
- **Also updated:** `pdfeval/README.md` (blocker rule, critical findings, `resolved_by`, ADR range),
  `pdfeval/docs/evaluation-report.md` (marked historical), `docs/evaluation.md` (catalogue 2.2.0, five recorded
  pdfeval evaluations), `docs/accessibility-requirements.md` (catalogue 2.2.0, 28/15, TableFormer for PER-13).
- **Sources:** catalogue and scoring headers, code comments, tests, `e23_batch44/`, session record of 2026-11-21/22.
- **Open:** ADR-0022 was put to the author for confirmation on 2026-11-21; no explicit confirmation is recorded.
  ADR-0025: Critical not tested on a real wrong amount. Tests unchanged since the run of today (pdfeval 158 passed).

## 2026-11-25 Figure 01 (parsing) shows the TeX math font repair

- **Change:** `Architektur Grafiken/_build/build_figures.py::fig01`: new step 1 "Correct TeX math fonts (D75)"
  (heuristic), steps renumbered 2–8, subtitle "the source stays untouched; changes go into a working copy", OCR
  decision label "no: working PDF stays as after step 1". Regenerated and copied to `docs/thesis/figures/`.
- **Reason:** the figure still said that parsing never modifies the file, which is no longer true for the working copy
  since D75.

## 2026-11-29 Comment cleanup; pdfa11y unit tests removed

- **Comment cleanup:** comments and docstrings in 105 code files shortened (separator banners, dated notes, long
  explanations; decision IDs kept). Executable code unchanged (AST comparison of every Python file against the previous
  state; YAML/TOML compared parsed). The pdfeval catalogue files (`requirements.yaml`, `rules/*.yaml`) were left
  untouched because their bytes form the catalogue digest. Tests before removal: pdfa11y 335 passed, 1 skipped;
  pdfeval 158 passed (2026-11-29).
- **Unit tests removed:** `tests/*.py` (48 files incl. `conftest.py`, `fake_anthropic.py`) deleted on the author's
  request; a copy is kept outside the repository. `tests/Technology Testing/` and `pdfeval/tests/` remain. References
  to `tests/test_*.py` in other documents (e.g. evidence columns in [limitations.md](limitations.md)) refer to the
  removed suite. `uv run pytest -q` (`testpaths = ["tests"]`) now collects no tests.
- **README updated:** pipelines (18), stage names, OCR/table tools, AI providers and budget caps, pdfeval section,
  repository layout; the `pytest` lines were removed from the quick start and from `scripts/verify_readme.sh`.
- **Module docstrings and reference comments removed:** module docstrings (155 files), docstrings that contain
  decision, ADR, experiment or limitation identifiers (61) and comments with such identifiers or version histories
  (197 lines) were removed from the Python code, plus reference comments in the pipeline YAMLs and `scoring.yaml`.
  Kept: docstrings that serve as help text (CLI commands, API endpoints, `scripts/refinement_benchmark.py`). Executable
  code unchanged (AST comparison without docstrings; YAML compared parsed); `--help` texts of pdfa11y and pdfeval and
  the OpenAPI schema are identical before and after. pdfeval tests: 158 passed (2026-11-29). Design rationale stays in
  [design-decisions.md](design-decisions.md); the code no longer points to it.

## 2026-11-30 Trailing comments removed

- Comments at the end of a code line were removed in 126 files (471 in Python, 59 in YAML and shell scripts). Kept:
  full-line comments, the directives `# noqa`, `# type: ignore` and `# pragma: no cover` (explanations after them
  removed), the `.env` templates (`*.example`), the HTML report template and the pdfeval catalogue files (their bytes
  form the catalogue digest). Executable code unchanged (Python AST and parsed YAML identical; `bash -n` passes).
  pdfeval tests: 158 passed; baseline smoke run on `report_figure.pdf` succeeded (2026-11-30). The code hash changes,
  so the next runs recompute cached stages.

