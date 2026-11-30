# Design decisions

Record of significant technical and architectural decisions of `pdfa11y` (the evaluator `pdfeval` keeps its own ADRs
in `pdfeval/docs/adr/`). Until 2026-11-08 this file was called `decisions.md`; entry numbers are unchanged.

## How entries are written

Each entry states the problem or context, the selected approach and its consequences. New entries should also state,
where known:

- alternatives considered;
- expected advantages;
- trade-offs;
- implications for accessibility, performance, reliability and extensibility;
- status.

**Rationale and alternatives are never reconstructed after the fact.** Where an entry does not document them, the
register below says "undocumented". Entries D1–D13 were written during the initial implementation (2026-11-03);
later entries carry their own date.

## Register

Status values:

- `accepted`: in force;
- `extended`: in force, later refined by the entry named;
- `partially superseded`: parts replaced by the entry named;
- `superseded`: replaced;
- `proposed`: recommended, not implemented.

| ID | Decision | Date | Status | Alternatives documented | Related |
|---|---|---|---|---|---|
| D1 | Python modular monolith, ports and adapters | 2026-11-03 | accepted | partly (no microservices) | pdfeval ADR-0001 (separate evaluator) |
| D2 | Grounding by content-stream operator index | 2026-11-03 | accepted | yes (geometry-only rejected) | D3, D4 |
| D3 | Glyph-level splitting of text operators | 2026-11-03 | accepted | undocumented | – |
| D4 | Marked-content nesting rule | 2026-11-03 | accepted | undocumented | – |
| D5 | Library choices and licences | 2026-11-03 | partially superseded: Docling/OpenDataLoader integrated (D21), LiteLLM added (D14), OCR default PaddleOCR (D22, D25), language detection lingua (D23) | yes | T1–T5 |
| D6 | Evidence-gated conformance identification | 2026-11-03 | extended by D17 (PDF/UA-2) | undocumented | – |
| D7 | Target standard PDF/UA-1 only | 2026-11-03 | superseded by D17 | undocumented | – |
| D8 | Preserve and improve existing structure before replacing | 2026-11-03 | extended by D25 (empty P, TH promotion) | undocumented | – |
| D9 | GenAI integration rules | 2026-11-03 | accepted; in use with uniGPT since 2026-11-04 | undocumented | D14, D20 |
| D10 | Jobs and workers | 2026-11-03 | accepted | yes (Celery, Redis, MinIO not needed) | – |
| D11 | Caching | 2026-11-03 | accepted | undocumented | – |
| D12 | Datasets (synthetic pilot/eval split) | 2026-11-03 | extended by the benchmark corpus (D25) | undocumented | – |
| D13 | Navigation enhancement beyond conformance | 2026-11-04 | accepted | undocumented | pdfeval ADR-0008 |
| D14 | LiteLLM proxy as optional single model endpoint | 2026-11-04 | accepted (optional) | yes | pdfeval ADR-0009 |
| D15 | Deterministic PDF/UA-1 repairs on the written file | 2026-11-04 | accepted | undocumented | D16 |
| D16 | Structural follow-up repairs after batch 2 | 2026-11-05 | accepted | undocumented | – |
| D17 | Standard by PDF version (UA-1 for 1.x, UA-2 for 2.0) | 2026-11-05 | accepted | yes (ua2 for all files rejected) | – |
| D18 | Depth of the GenAI evaluation quick/deep | 2026-11-05 | partially superseded: default changed from `deep` to `quick` on 2026-11-07 at the author's request | yes | – |
| D19 | Footnotes: Lbl and Link + Ref | 2026-11-05 | accepted | undocumented | – |
| D20 | Technology test; `response_format` fallback | 2026-11-05 | accepted; its recommendations were implemented in D21, D23 and D25 | yes | T1–T8 |
| D21 | Pool of selectable technologies (OpenDataLoader, Docling, DocLayout-YOLO, GPT, Gemini) | 2026-11-06 | accepted as options; not default (D25) | yes | – |
| D22 | EasyOCR, PaddleOCR, PP-DocLayout; Tika, Nougat not integrated | 2026-11-06 | accepted | yes | – |
| D23 | Best tool per sub-function; lingua; reading-order reference corrected | 2026-11-06 | accepted | yes | T4, T6b |
| D24 | Mathematical formulas | 2026-11-06 | accepted | yes | T9 |
| D25 | Pipeline benchmark: technology per stage, router by measured GenAI benefit | 2026-11-08 | accepted | yes | [technology-benchmark.md](technology-benchmark.md) |
| D26 | Bounding-box convention per VLM provider in `vlm_page_structure` | 2026-11-08 | accepted | yes | live probe with a synthetic page, image-first experiment |
| D27 | AI keys on the public server: shared uniGPT key behind LiteLLM, users' own commercial keys directly to the provider | 2026-11-08 | accepted (implemented; deployed on the university VM 2026-11-09) | yes | LiteLLM docs and issue #17115; local proxy check 2026-11-08; `tests/test_api_byok.py` |
| D28 | Brochure structure: TOC from linked entries, VLM-confirmed vector logos, slug-hyphen URLs; GenAI only where it cannot make the result worse | 2026-11-11 | accepted | yes | regression check `results/regress.json` (14 documents, with/without) |
| D29 | Alt text in the document language: language in the image-first prompt; check of every generated alt text with one translation or Figure `/Lang` | 2026-11-12 | accepted | yes | scan of stored runs `results/alt_language.json`; two image-first runs 2026-11-12 |
| D30 | Non-embedded standard fonts replaced by an embedded Liberation subset when every shown glyph keeps its width | 2026-11-12 | accepted | yes | width comparison Liberation vs Adobe core metrics; baseline over 14 Test Files vs `xb_on`; `tests/test_fonts.py` |
| D31 | LLM table structure in `hybrid` (`genai_tables`): cells from text-segment IDs, applied only behind drawn cues; pdfeval PER-13-S2 for untagged visible tables | 2026-11-12 | accepted | yes | technology-benchmark.md §14; GPT.pdf end to end; regression `results/regress_tables.json`; pdfeval ADR-0011 |
| D32 | Long descriptions of complex figures (grid, chart, flow): only facts on which two VLM readings agree, composed by the code and appended to /Alt | 2026-11-13 | accepted | yes | Abschlussbericht PerEpi pp. 9-10 (Gantt chart, interaction diagram); pdfeval PER-01-S1/PER-02-S1 |
| D33 | Mixed-language paragraphs: line-wise language detection, Span with /Lang for each confirmed run | 2026-11-13 | accepted | yes | GPT.pdf p. 2; dry run over the stored IRs of 14 Test Files (5 splits) |
| D34 | Text contrast repair: colour moved away from a uniform background until WCAG 1.4.3 passes; first change of appearance (revises D13) | 2026-11-13 | accepted | yes | GPT.pdf pp. 9, 12; baseline over 14 Test Files; pdfeval PER-18-D1 and integrity |
| D35 | Document title from cover display type before the first H1; incoherent H1 (mixed sizes) rejected | 2026-11-13 | accepted | yes | lehrreich, wissen; dry run over 14 Test Files |
| D36 | `/Tabs` values that do not exist in the file's PDF version (PDF 2.0 `/A`, `/W` in a 1.7 file) replaced by `/S` | 2026-11-13 | accepted | yes | Tabs survey of 14 Test Files (only wissen has `/W`); `tests/test_writer_tabs.py`; not the cause of the PAC abort (PAC test 2026-11-13, L-WR-13) |
| D37 | A catalog `/Lang` that the running text clearly contradicts (other primary language, lingua ≥ 0.9, ≥ 50 words) is replaced by the detected language | 2026-11-14 | accepted | yes | dry run over the stored IRs of 14 Test Files (only Beispiel-Dokument changes); end to end `auto` on Beispiel-Dokument; `tests/test_langdetect.py` |
| D38 | Heading levels: equal input levels stay siblings (stack instead of "previous + 1") **(Decision 1 reverted 2026-11-14, R-25)**; an existing outline whose titles are not on their target pages is rebuilt from headings | 2026-11-14 | partly reverted | yes | `results/d38_levels_outline.json` (baseline A/B over 14 Test Files; pdfeval T unchanged); `tests/test_outline.py` |
| D39 | Bookmark titles rebuilt from the heading's spans (stream order for interleaved runs, overprint duplicates and smaller text removed, letter spacing, drop caps and line-end hyphenation joined); structure tree unchanged | 2026-11-14 | accepted | yes | `results/d39_bookmark_titles.json` (586 bookmarks of 14 Test Files against PDFium text: word order 542 → 566, exact 517 → 561, 0 worse); `tests/test_outline_titles.py` |
| D40 | The deterministic part of pdfeval runs after every pdfa11y run (external program, no GenAI); the internal GenAI judge (rubric 0–3) is removed | 2026-11-14 | accepted | yes | `tests/test_pdfeval_hook.py`; never-run check: 0 of 1,020 local runs had `semantic_eval` |
| D41 | Second way to the API: a local Ubuntu 24.04 container (linux/amd64) with the university VM's toolchain (Windows via WSL 2), next to the shared API on the VM | 2026-11-14 | accepted | yes (built and run on macOS, Docker Desktop 4.93.0; Windows not tested) | `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `deploy/docker/verapdf-auto-install.xml` |
| D42 | The `verapdf` validation step reuses the conformance gate's veraPDF run for a byte-identical output | 2026-11-15 | accepted | yes | `tests/test_pipelines.py::test_verapdf_reuses_gate_run_only_for_identical_file`; `tests/Technology Testing/benchmark/results/e5_verapdf_reuse.json` |
| D43 | `genai_alt_text` sends its requests with bounded parallelism (`PDFA11Y_AI_CONCURRENCY`, default 2) | 2026-11-15 | accepted | yes | `tests/test_parallel_ai.py`; `tests/Technology Testing/benchmark/results/e2_parallel_alt_text.json` |
| D44 | Multi-line display titles stay one block; wrapped lines that start like list items continue the paragraph; isolated enumerations are text | 2026-11-16 | accepted | yes | `tests/test_pipelines.py` (2 tests); `tests/Technology Testing/benchmark/results/structure_fixes_2026-11-16/` |
| D45 | Shorter runs without changed results: parallel `llm_refine` chunks and `genai_tables` pages; PP-DocLayout formula search only on candidate pages; ledger counts both attempts. Not adopted: accepting the first refine answer, OCR at 200 dpi | 2026-11-16 | accepted | yes | `tests/test_parallel_ai.py`, `tests/test_formulas.py`; `tests/Technology Testing/benchmark/results/e3_parallel_structure_tables.json`, `e4_ocr_dpi.json` |
| D46 | `llm_refine` answer with corrections only (`answer: changes`, refine-1.1) kept as an experimental option, not the default | 2026-11-17 | experimental (not adopted) | yes | `tests/Technology Testing/benchmark/results/e5_refine_changes_only.json` |
| D48 | Rule-based heading levels: in a run of consecutive headings larger than the first heading, a clearly smaller one (≤ 0.9 × font size) becomes H2 instead of H1 | 2026-11-18 | implemented (local; university VM not yet) | yes | `tests/test_pipelines.py::test_larger_headings_than_the_first_keep_their_order`; `tests/Technology Testing/benchmark/results/d48_subheadings.json` |
| D49 | New API keys get GenAI by default (`allow_ai` on, `hybrid` among the default pipelines); `keys create --no-ai` switches it off | 2026-11-19 | implemented (local; university VM not yet) | yes | `tests/test_api_auth.py::test_new_keys_get_genai_by_default` |
| D50 | Formula stage: narrower candidate pages (no photo-like Figures, no arrow-only pages) and no PP-FormulaNet cross-check in `hybrid` | 2026-11-20 | implemented (local; university VM not yet) | yes | `tests/test_formulas.py`; `tests/Technology Testing/benchmark/results/e11_formula_candidates.json` |
| D51 | Content drawn completely outside the visible page becomes an Artifact; inline formulas take operator glyphs of the same line; `maybe_formulas` also counts fonts named *Math* | 2026-11-20 | implemented (local; university VM not yet) | yes | `tests/test_offpage.py`, `tests/test_formulas.py`; `tests/Technology Testing/benchmark/results/e12_offpage_inline_formulas.json` |
| D52 | Word spaces as ActualText (`word_spaces`) only where the ActualText is exactly the glyph text plus spaces | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_word_spaces.py`; `tests/Technology Testing/benchmark/results/e13_word_spaces.json` |
| D53 | Narrow column gutters (0.6–1.2 em) are cut only between two blocks of running text side by side | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_xycut_narrow.py`; `tests/Technology Testing/benchmark/results/e14_columns_charts.json` |
| D54 | A ruled grid with >= 12 cells, >= 70 % empty and only numbers otherwise is a chart, not a Table | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_offpage.py`; `tests/Technology Testing/benchmark/results/e14_columns_charts.json` |
| D55 | Footnotes in rebuild: small-print numbered paragraphs in the footnote area become Note + Lbl; marks linked with /Ref; Note /ID | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_footnotes_rebuild.py`; `tests/Technology Testing/benchmark/results/e15_footnotes.json` |
| D56 | Captioned figures get VLM alt text: route `figures` (baseline + `genai_alt_text` + `genai_long_description`), router rule R2c | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_router_figures.py`; `tests/Technology Testing/benchmark/results/e16_figures_route.json` |
| D57 | Title from a running header or footer before the file-name fallback | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_running_title.py`; `tests/Technology Testing/benchmark/results/e17_running_title.json` |
| D58 | A single “running title + page number” band line is Pagination; running-text title from 3 words | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_running_line.py`; `tests/Technology Testing/benchmark/results/e19_running_line_per19.json` |
| D59 | A line of glyph-sized paths (outlined equation) is a Figure and thus a formula candidate | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_glyph_runs.py`; `tests/Technology Testing/benchmark/results/e20_glyph_run_formulas.json` |
| D60 | Rule-based formula speech marks the end of a compound fraction or root | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_formulas.py`; `tests/Technology Testing/benchmark/results/e21_formula_speech_end.json` |
| D61 | Non-embedded fonts that share a FontDescriptor get their own copy before embedding | 2026-11-21 | implemented (local; university VM not yet) | yes | `tests/test_font_descriptor_unshare.py`; `tests/Technology Testing/benchmark/results/e22_font_descriptor_unshare.json` |
| D62 | Formula speech reads `\mathrm{…}`, `\operatorname{…}` and similar upright groups as one word | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D60 |
| D63 | Existing footnote-mark links retargeted to their Note; ToUnicode completion for CFF (Type1C) programs and U+FFFD entries; Note keeps its Lbl in word spaces | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D52, D55 |
| D64 | Running heads: title and page number on one baseline, outermost line up to 1.5 × band, author-name heads not used as title | 2026-11-21 | implemented (local and university VM, 2026-11-22) | yes | D57, D58 |
| D65 | GenAI document title from the text of page 1 as the last step before the file name (`genai_title`) | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D57 |
| D66 | Route `baseline_title` (baseline + `genai_title`) for R3/R4 when an LLM is available; generic labels count as unusable titles | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D25, D56, D65 |
| D67 | Dead internal links of excerpts led to the figure/table/section they name, otherwise removed (text kept); IR 1.3.0 | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D55 |
| D68 | Rule set for the 44-document batch: justified lines are no columns, key figures and address lines no headings, first-line indents, centred lists, numbered runs, footnotes after the running text | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D44 |
| D69 | Running heads "6 chapter 1" and "74 … BAIRD" are artifacts; captions beside a figure; word-space Spans for runs between children | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D52, D64 |
| D70 | File name stored per API key (key_grants.label); cache entries take the name of the current run | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D27 |
| D71 | Scanner and copier identifiers in the metadata title ("S25C-0i25052715100", "SCAN_…", "IMG_4711") are placeholders | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D65 |
| D72 | TableFormer (Docling, local) for tables on OCR pages (`tableformer_tables`); LLM tables accept a word repeated in the next cell as a spanning cell | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | D31 |
| D73 | RapidOCR model size `tiny` instead of `medium` as the default | 2026-11-21 | implemented (local and university VM, 2026-11-22) | yes | D47 |
| D74 | Struck-out text marked (`strikethrough`, Span with TextDecorationType /LineThrough); list numbering from all labels of a list | 2026-11-21 | implemented (local and university VM, 2026-11-22) | undocumented | – |
| D75 | Unicode of TeX math fonts from glyph shapes (Latin Modern Math) in the parse step; word-space spans split at stream-order jumps | 2026-11-22 | implemented (local; university VM not yet) | yes | D52, D63, D69 |
| D76 | Availability check of remote model services retried and cached; reason recorded in the routing decision | 2026-11-22 | implemented (local; university VM not yet) | undocumented | D25, D66 |
| D77 | Heading guards of the rules (key figures, fewer than two letters, address only) also apply to LLM role proposals | 2026-11-22 | implemented (local; university VM not yet); not measured on a run | yes | D68 |
| D47 | Default OCR: RapidOCR (PP-OCRv6 medium on ONNX Runtime) instead of PaddleOCR; PaddleOCR and Tesseract stay as fallbacks | 2026-11-17 | implemented (local and university VM) | yes | `tests/Technology Testing/benchmark/results/e8_ocr_engines.json`, [technology-benchmark.md](technology-benchmark.md) §15 |
| P1 | Remove `llm_refine` from `hybrid` | 2026-11-08 | proposed | yes | D25 |
| P2 | Narrow the `maybe_formulas` condition of the baseline | 2026-11-08 | proposed | undocumented | D25 |
| P3 | Refine R1 for documents whose existing lists or tables are defective | 2026-11-08 | proposed | undocumented | D25 |

---

## D1 — Python modular monolith, ports & adapters

* **Context.** The thesis needs exchangeable technologies per stage, controlled
  experiments and a simple local setup.
* **Decision.** A single Python package (`pdfa11y`) with explicit ports
  (`ports/stage.py`, `adapters/ai/base.py`, `infrastructure/storage.py`), adapters
  per stage, a declarative pipeline engine and one application service used by
  the CLI, the REST API and the workers.
* **Consequences.** One process can run everything; adapters can wrap external
  processes (veraPDF/Java, Tesseract) or remote APIs behind the same interface.
  There are no microservices.

## D2 — Grounding by content-stream operator index (core invariant)

* **Context.** Semantic analysis (rules, LLM, VLM) must not be the PDF writer,
  and tags must be attached to exactly the content they describe. Geometry alone
  is ambiguous: text can overlap, appear in Form XObjects, or be drawn in a
  different order from its visual position.
* **Decision.** pdfminer.six's page interpreter is driven with the **exact
  operator list parsed by pikepdf**
  (`adapters/layout/grounded.py`). Every glyph, image and path carries the
  index of the operator that painted it. For text it also records each glyph's
  position inside the operands (TJ element and byte offset). IR spans reference
  `(page, op_index, char_start, char_end)`. Before writing, the writer re-parses
  the page, compares a SHA-256 digest of the operator list with the one stored
  in the IR, and refuses to write on mismatch (`GroundingError`).
* **Consequences.** MCIDs are verifiably connected to content. The structure
  tree is checked by an independent checker (S03) and veraPDF. An AI proposal
  can only reference existing IR IDs or lines; text the model invents has
  nothing to bind to.

## D3 — Glyph-level splitting of text operators

* **Context.** One `Tj`/`TJ` often contains content of several elements: a list
  label plus its body, a link inside a sentence, or text spanning columns in
  LaTeX output.
* **Decision.** Split `Tj`, `TJ`, `'` and `"` at glyph boundaries when the font
  is simple or Identity-H/V. Rendering is unchanged because text-space advances
  are cumulative; a pixel-comparison test checks this
  (`tests/test_tagging.py::test_text_operator_split_preserves_rendering`). For
  other CMaps and for Form XObjects the majority owner is used and a warning is
  recorded. An element that loses all its content this way is not written.

## D4 — Marked-content nesting rule

* **Decision.** A marked-content sequence never crosses `q/Q`, `BT/ET`,
  `BX/EX` or pre-existing `BMC/BDC/EMC`, and never starts inside a path object.
  A path is one unit, from construction through clipping to painting.
* **Consequences.** There are more MCIDs than strictly necessary (one element
  may own several fragments), but the result is always well nested.
  `ParentTree` entries are created per fragment.

## D5 — Library choices and licences

| Need | Choice | Licence | Reason |
|---|---|---|---|
| Low-level PDF write | **pikepdf** (qpdf) | MPL-2.0 (qpdf Apache-2.0) | Robust object model; content-stream parse/unparse; widely used |
| Glyph geometry, fonts, encodings | **pdfminer.six** | MIT | Mature text decoding; interpreter can be driven op by op |
| Ruled tables | **pdfplumber** | MIT | Line-based table finder on top of pdfminer |
| Rendering | **pypdfium2** | Apache-2.0 / BSD-3 | Fast, permissive; used for VLM input, OCR and visual tests |
| OCR | **Tesseract** (external) | Apache-2.0 | Local, text-only PDF output with a glyphless font |
| Validation | **veraPDF** (external) | GPLv3+ / MPL-2.0 | Reference PDF/UA-1, PDF/UA-2 and WTPDF validator; invoked as a process |
| API | FastAPI / Uvicorn | MIT / BSD | OpenAPI out of the box |
| Persistence | SQLAlchemy + SQLite | MIT / PD | Durable job status without extra services; PostgreSQL via URL |
| GenAI | `anthropic` SDK; Ollama REST via httpx | MIT / BSD | Official SDK; local path without data egress |

* **Rejected.** **PyMuPDF** (AGPL-3.0 or commercial): too restrictive for a
  permissively usable core. **Docling** and **OpenDataLoader**: useful layout
  models, but they produce document models, not tagged PDFs. They would need
  the same alignment step as the VLM pipeline and add heavy dependencies; they
  are listed as future adapters. **LiteLLM**: the gateway needed here is small,
  and provider-specific features such as structured output and refusal
  fallbacks are easier to use directly.

## D6 — Evidence-gated conformance identification

* **Context.** Tagging is not PDF/UA conformance, and `pdfuaid:part` must not
  be a label added "just in case".
* **Decision.** The writer never writes `pdfuaid`. The `conformance_gate` step
  adds `pdfuaid:part=1` to a candidate copy and keeps it only if veraPDF `ua1`
  reports zero failed rules for that exact file. Otherwise the identification
  is withheld and the blocking rules are recorded. The report explains that
  veraPDF covers only the machine-checkable rules.
* **Consequences.** A run may say "PDF/UA-1 identification added" only with
  validator evidence. If veraPDF is absent, nothing is claimed.
* **Font hygiene (addendum).** Office exports often write an incomplete
  `/CIDSet` (veraPDF 7.21.4.2-2), which alone blocks the identification. The
  writer removes `/CIDSet` from font descriptors (`drop_cidsets`, default on):
  it is optional and does not affect rendering or text. A file that declares
  PDF/A-1, where CIDSet is mandatory, keeps it and gets the issue
  `write.cidset_kept_pdfa1`.

## D7 — Target standard

The writer targets PDF 1.7 structure types and PDF/UA-1 semantics: standard
roles only, no RoleMap needed, and `Figure` elements get `/Alt` and a BBox.
PDF/UA-2 and WTPDF can be **validated** (`--profile ua2|wt1a`), but writing
PDF 2.0 namespaces is not implemented and is reported as unsupported in the
capability matrix.

## D8 — Existing structure: preserve and improve before replacing

* **Decision.** The parser validates an existing tree: MCID↔ParentTree round
  trip, dangling references, untagged visible text, and RoleMap. A *usable*
  tree is routed to `preserve`. There the tree is kept, and the IR is improved
  only where an independent rule-based analysis matches the **same MCID
  content exactly**:
  * generic P/Span roles become headings or captions;
  * alt text is derived from captions;
  * high-confidence decorative Figures and pagination become artifacts;
  * untagged annotations get Link/Annot elements;
  * untagged non-text graphics are wrapped as artifacts.

  An unusable tree is rebuilt, and the original structure is still kept in the
  IR (`original_elements`) for comparison.

## D9 — GenAI integration rules

* Provider-independent ports (`AIProvider`), configured per role (`llm`, `vlm`,
  `evaluator_llm`, `evaluator_vlm`), so evaluation can use a different model
  from remediation. (The evaluator roles were removed with the internal judge in D40.)
* Remote providers require `PDFA11Y_ALLOW_EXTERNAL_AI=true` (explicit consent);
  Ollama is local.
* Outputs are schema-constrained (`output_config.format`) and validated with
  Pydantic. A schema violation gets one corrective retry.
* All outputs are grounded:
  * IDs must exist and reading orders must be permutations, otherwise the
    proposal is rejected;
  * VLM regions must match PDF lines geometrically **and** textually;
  * low-confidence proposals are recorded but not applied.
* A ledger records model, prompt version and hash, usage, cost and latency, but
  never document text.
* No mock provider exists in production code. Tests use a scripted HTTP stand-in
  for the Messages API, so the real SDK client path is exercised.
* `claude-opus-5-5` is the default Anthropic model. `temperature` is not sent
  because current models reject it, so repeated runs are not deterministic;
  experiments therefore support repeats and report the variance.

## D10 — Jobs and workers

A DB-backed queue with atomic claim (`UPDATE … WHERE status='queued'`). Each
run executes in a **spawned subprocess** with a hard timeout (terminate/kill)
for crash isolation. The API embeds a worker pool by default; standalone
`pdfa11y worker` processes can share the same database. Celery, Redis and
MinIO were not needed for the required scale; the storage and queue ports
allow adding them later.

## D11 — Caching

Stage outputs (IR plus working PDF) for parse, text recovery and layout are
cached under a key built from the source hash, the upstream key, the adapter
name, version and parameters, and a hash of the package source code. Cache use
is reported per stage (`cache_hit`). Non-deterministic (GenAI) adapters are
never cached, so paid calls are never silently replaced by old answers.

## D12 — Datasets

The fixtures are synthetic and reproducible (`pdfa11y fixtures`). They are
split into `pilot` (used while developing heuristics) and `eval` (held out:
different text, page size, fonts and layout). The held-out set must not be used
for tuning. Its results are small-sample indications, not benchmark claims.
Real-world PDFs (for example arXiv papers) can be added under
`fixtures/external/`, which is ignored by git.

## D13 — Navigation enhancement (beyond conformance)

The `navigation_links` adapter (stage `enrich`, in all content pipelines, optional) adds links the
source document lacks. They help every reader, not only screen-reader users: plain-text
cross-references ("Kapitel 3.2", "Kap.9", "Abbildung 4", "Tabelle 2", "Section 2"), table-of-contents
lines with dot leaders, and URLs or e-mail addresses written as text.

- *Revised 2026-11-13 (D34): low-contrast text may get a darker or lighter colour; everything else below
  still holds.*
- **Content is unchanged.** Links are annotations with `/Border [0 0 0]` and no appearance stream,
  so the pages render pixel-identically (test `test_pages_visually_unchanged`, and the integrity check
  in `pdfeval compare`). Changes to colour, size, layout or wording are out of scope: they would
  change the author's document.
- **Precision before recall.** A link is created only when the target is unique: exactly one heading
  with that number, or exactly one caption "Abbildung 4". The following are never linked:
  - references followed by "des/der/of" ("Kap. 7 des Antrags" points to another document);
  - enumerations with a number that does not exist ("Kap. 7 und 12");
  - ranges ("Kap. 6–7");
  - self-references (the heading or caption itself);
  - text already covered by a link;
  - rotated pages.

  Letter-spaced numbers ("Kap.1 0" = 10) are joined only when there is no word gap. Unresolved
  references are reported as `enrich.nav_unresolved_reference`.
- **Tagging.**
  - `rebuild` mode: the reference words move into a new `Link` element (MCIDs + OBJR); inside `TOCI`
    the chain is `TOCI > Reference > Link` (ISO 32005).
  - `preserve` mode: the existing tree is kept, and the writer nests a `Link` (OBJR) into the element
    that owns the text (with a `Reference` wrapper under `TOCI`).
- **Destinations.** There are two:
  - a page destination (`/D`, for all viewers);
  - a structure destination (`/SD`, PDF/UA-2 8.8).

  Bookmarks whose title uniquely names a heading also get `/SD`.
- **Link text** for assistive technology (`/Contents`): "Gehe zu Abschnitt 7. Diskussion … (PDF-Seite 33)".
- **Measured independently.** `pdfeval` reports a separate, informative *Navigationsprofil*. It is not
  part of T/S/Q, because the 43 requirements do not demand cross-reference links.
- **URLs broken across lines.**
  - Joined only when unambiguous: a dot at the line end followed by a TLD-like start (`uni-muenster.` + `de/event/…`), or a slash followed by a lowercase ASCII path that is not a prose word.
  - A URL broken at a hyphen is **not linked** and is reported as `enrich.nav_ambiguous_url_wrap`. The hyphen may be part of the URL (`behinderte-und-chronisch…`) or typographic hyphenation (`meldeangelegen-heiten`). A first version joined such URLs and produced truncated targets; the independent measurement in `pdfeval` caught this.
    *Revised 2026-11-11 (D28):* inside a slug path the hyphen is taken as part of the URL when the broken segment already joins ≥ 3 words with hyphens and the continuation joins ≥ 2 (`_slug_hyphen`; `referat-fuer-behinderte-und-` + `chronisch-kranke-studierende`). Everything else stays unlinked.
- **Not yet covered:** footnote ↔ note links, bibliography citations ("[12]", "(Müller 2020)") and
  page references ("S. 17"), which need printed page labels.

## D14 — LiteLLM proxy as the single model endpoint

* **Context.** Several providers (Claude, uniGPT, Ollama) each had their own client and their own
  cost bookkeeping. There was no total across runs and tools, and no spending limit.
* **Decision.**
  - A LiteLLM **proxy** (`deploy/litellm/`) is an additional provider `litellm`. It runs as a separate
    process; no LiteLLM code is imported into pdfa11y or pdfeval.
  - The request logic for OpenAI-compatible endpoints lives once in `openai_compat.py`. `unigpt` and
    `litellm` are thin subclasses of it.
  - Model facts (vision, local/remote, reasoning budget, JSON mode, cost unit) come from the proxy's
    `model_info`. When they are missing, the client is conservative: no images, treated as external.
  - Consent, schema validation, grounding and the ledger stay in pdfa11y. The ledger also records
    `served_by` (actual model and backend).
* **Consequences.**
  - **Budgets.** Spend and budgets are per virtual key (one per tool). They need the proxy's Postgres.
  - **Units.** USD and uniGPT credits are never added up. Keys are restricted to models of one unit;
    per-model budgets inside one key need a LiteLLM enterprise licence.
  - **uniGPT cost.** uniGPT is itself a LiteLLM proxy, and our proxy uses the cost uniGPT reports
    (1.0 per 1M tokens). This differs from the credit table in the uniGPT docs; both figures are recorded.
  - **Supply chain.** Pinned version (1.105.3, ≥ 2 weeks old) and `--exclude-newer` for its dependencies.
  - **Fallback.** The direct providers remain available.


## D15 — Deterministic PDF/UA-1 repairs on the written file
* **Context.** The batch run over the Test Files (2026-11-04) left 2/13 files without veraPDF UA-1
  failures. Besides missing alt text, the blockers were small, mechanical defects: nested lists directly
  under `LI`, irregular table grids, `TH` without `Scope`, skipped heading levels, links without
  `/Contents`, unnamed optional-content configurations, incomplete `CharSet`s, `.notdef` references,
  non-embedded Arial/Times, fonts without a Unicode mapping, and author `/Artifact` marks inside forms
  that ended up nested in tagged content.
* **Decision.**
  - `adapters/writer/ua_fixups.py` repairs these on the finished structure tree. It runs in rebuild
    *and* preserve mode, and each repair is counted in `write_mapping.json` (`ua_fixups`).
  - **Tables.** Short rows are completed from cell geometry where the IR has boxes. Otherwise the last
    cell gets a `ColSpan`.
  - **Headings.** Gaps are closed and levels are never deepened.
  - **Fonts.** Repairs never change appearance:
    - A non-embedded font is embedded only if it is the same font program, either as a same-family
      subset in the file or as an installed font with the same PostScript name. Widths must match the
      `/Widths` array (≤ 1 unit), glyphs must have outlines, and the licence (`fsType`) must allow it.
    - A `.notdef` reference is removed together with an equal TJ offset.
  - **ToUnicode** (`tounicode.py`) is derived from the font's `cmap` or glyph names. The Mac
    standard-glyph-order hypothesis is accepted only if OCR of the rendered glyphs agrees ≥ 0.85;
    otherwise nothing is written and an ERROR issue is raised.
  - **Author artifact marks in forms.** These are kept in the IR (`TextSpan.source_artifact`), and
    form text marked by the author becomes an artifact.
  - **Vector-cluster figures.** They no longer swallow body text: lines that leave the cluster, two or
    more sentence-like lines, or more than 400 characters keep the text as text.
* **Consequences.**
  - Fonts that are neither in the file nor installed (e.g. proprietary corporate fonts) still need a
    re-export from the source.
  - pdfeval's integrity check compares glyphs that were unmapped in the original separately
    (`unmapped_glyphs_recovered`), so a ToUnicode repair is not reported as invented text.

## D16 Structural follow-up repairs after batch 2 (2026-11-05)

Found in the batch-2 evaluation (`out/batch_unigpt_2026-11-04`) and fixed in `ua_fixups.py` / `tounicode.py`,
deterministic, no AI:

- **Caption placement (PER-04, UA-2 8.2.5.27):** a misplaced Caption goes into its Table (first/last child) or L
  (first child only, PDF/UA-1 7.2-40); a Figure and its Caption are grouped in a `Sect`, because the Figure's Alt
  would hide a Caption inside it. Several captions on one side become one Caption with P children. A
  Caption with no Figure/Table/Formula/L next to it is retagged as P.
- **Document root (PER-06, UA-2 8.2.5.2-1):** other root kids are moved into the single Document. A root without
  Document gets one (isced: Part). `_tag_untagged_annotations` now falls back to the Document, not the root.
- **Symbol-font PUA values (PER-19, UA-2 8.4.3):** ToUnicode values U+F0xx of Wingdings/Wingdings 2/Symbol are
  replaced by the Unicode character from a small table of well-documented glyphs. Unknown codes are reported
  (`write.pua_unmapped`), not guessed. CID 0 entries are dropped (they are never shown).
- **Orphan MCIDs in form XObjects (PER-03, PER-06):** rebuild mode now also removes `/StructParents` from form
  XObjects. A stale key 58 collided with a Link entry of the new ParentTree. MCIDs in forms that no MCR with
  `/Stm` points to become `/Span` marked content (Lang/ActualText kept).
- **Infographics (PER-20):** a vector-cluster Figure absorbs at most 150 characters of text
  (`FIGURE_MAX_LABEL_TEXT`). Longer text stays outside as reflowable text, and the graphics stay a Figure.

## D17 Standard by PDF version: PDF/UA-1 for PDF 1.x, PDF/UA-2 for PDF 2.0 (2026-11-05)

The project covers both parts of ISO 14289. The PDF version of the input decides the target, because PDF/UA-2
can only be met by a PDF 2.0 file (namespaces), and PDF/UA-1 only by PDF 1.x (header `%PDF-1.n`, 6.1).

**pdfa11y**
- `WriterParams.target = auto`. PDF 2.0 input becomes PDF/UA-2 (`ua2.py`), anything else PDF/UA-1. It can be forced
  with `pdfua1` / `pdfua2`. Forcing `pdfua2` on PDF 1.x input is not useful.
- PDF/UA-2 steps:
  - `/Namespaces` (PDF 2.0 + PDF 1.7) and `/NS` on every element;
  - custom roles are resolved and the RoleMap is removed;
  - `Note` becomes `FENote` (NoteType Footnote);
  - every internal destination (links, bookmarks, OpenAction) gets a structure destination `/SD` (the element
    that starts at the target position);
  - TOCI content goes in `Reference`, and each TOCI gets `/Ref` (from its link, otherwise the one heading with the same
    text). The TOC title moves out of the TOC, and wrapped continuation lines are merged into the previous entry.
- Conformance gate `profile = auto`:
  - PDF 2.0: `pdfuaid:part 2` + `pdfuaid:rev 2024`, verified with veraPDF `ua2`;
  - otherwise: `part 1`, verified with `ua1`.
- Shared repair for both: P around Hn (ISO/TS 32005 P-Hn). The heading moves out, and the remaining text stays a P.
- Test (2026-11-05, deterministic, no AI): all 13 Test Files saved as PDF 2.0 copies.
  - 6 are fully PDF/UA-2 compliant with the identification.
  - The other 7 fail only 8.2.5.28.2 (Figure without Alt). In a run with GenAI, the alt-text stage covers this.

**pdfeval**
- `--standard auto|ua1|ua2` (default `auto`):
  - PDF 1.x is scored with veraPDF `ua1` (`ua2` runs for information);
  - PDF 2.0 is scored with `ua2` (+ `wt1a`/`wt1r` for information).
- Earlier, `ua2` was applied to every file. A PDF 1.7 file then always failed 8.2.5.2-2 (Document in the PDF 2.0
  namespace), and so blocker PER-06 capped Q at 0.40.
- Mapping 1.1.0: the UA-1 rules are mapped per test number (7.2 mixes language, tables, lists and TOC). The basis is
  the same as for the corresponding ISO 14289-2 clauses.
- UA-2-only deterministic findings apply only to `ua2`:
  - generic `H` (8.2.5.12);
  - the single Document root (8.2.5.2): under `ua1` this is `not_applicable`.
- Methodological consequence: scores of PDF 1.x files from before 1.1.0 (UA-2 scoring) are not comparable with
  later ones (UA-1 scoring). Report field `validator.standard` / CSV column `standard` says which standard was used.

## D18 Depth of the GenAI evaluation: quick / deep (2026-11-05)

`pdfeval evaluate|batch|compare --depth quick|deep` (default `deep` = methodology unchanged).

- **deep:** 3 runs per item, the median counts, and a spread above 1 level becomes `inconclusive` (manual review).
- **quick:** 1 run per item, about 1/3 of the calls and costs. There is no spread check, so a single outlier goes
  unfiltered into S and Q. The report says so (`semantic.depth`, a limitation line, CSV column `semantic_depth`).
  Quick is meant for fast iteration, not for results used in the thesis.
- Run 0 is the same cache entry in both depths, so a later `deep` run only asks for runs 1 and 2.
- Numbers from batch 2 (deep): all three runs agreed for 77 % of items with three usable runs, and 9 % of items were
  inconclusive because of spread. Quick would have counted that 9 % without noticing.

## D19 Footnotes: Lbl and Link + Ref (2026-11-05)

Triggered by PAC on PerEpi ("Note not referenced by a Link", "Note does not contain a Lbl"). Both are justified:
without a link, a screen reader user hears the superscript mark but cannot reach the note. PDF/UA-2 8.2.5.14
requires the Ref linkage, and for PDF/UA-1 it is good practice. `footnotes.py`, preserve mode only:

- **Lbl for the note number:**
  - If the number is a Span of its own, the Span becomes the Lbl (no content change).
  - Otherwise its text operator is isolated into its own marked-content sequence. This happens only when that
    operator shows nothing but the number.
- **Link for the reference mark:**
  - The mark is a superscript with the same number on the same page (or the page before), above the note and unique.
  - It gets an invisible Link annotation (GoTo + SD to the Note) and a Link element with the mark's own MCID.
  - `/Ref` is set in both directions.
- **One Note per footnote:** a Note with several numbered blocks is split, with the IDs `<ID>-2`, `<ID>-3`, ...
- **Isolation rules:**
  - The cut points are the operator itself and, if needed, its BT/ET. No marked-content sequence crosses BT/ET.
  - At most 5 segments.
  - The content change is committed only after the structure update succeeds.
- **PerEpi result:**
  - 21 footnotes, 20 with Lbl, 18 marks linked. 3 marks and 1 number share their operator with other text and
    are left as they were.
  - PDF/UA-1 compliant with identification, and the PDF 2.0 copy is PDF/UA-2 compliant.
  - Integrity passed: 0 changed pixels, 0 missing words.

## D20 Technology test and response_format fallback (2026-11-05)

The technology comparison is in `tests/Technology Testing/`: test protocol, scripts, raw data, and the report PDF
`Technologietest_Protokoll.pdf` (also made accessible with pdfa11y: `..._barrierefrei.pdf`).

Code change from the test: on uniGPT, `Llama-3.3-70B` and `mistral-small` reject `response_format` (HTTP 422).
`openai_compat.py` now retries once without it; the schema is in the system prompt and the reply is validated
locally anyway.

Recommendations from the test, not implemented yet:
- lingua for language detection;
- Tesseract with deu+eng;
- a per-page fallback for `vlm_page_structure`;
- better column detection in XY-Cut.

## D21 Pool of selectable technologies: OpenDataLoader, Docling, DocLayout-YOLO, GPT, Gemini (2026-11-06)

- **Region-based structure (`adapters/structure/regions.py`):**
  - External layout tools deliver only typed regions. They are mapped onto pdfa11y's grounded text lines, so
    every glyph stays tied to its content-stream operator and the tool cannot invent text: region text is only
    used to check the match.
  - Shared by `vlm_page_structure`, `opendataloader`, `docling` and `doclayout_yolo`.
  - Tables use the deterministic cell extractor, and Link annotations become Link elements.
  - A page without a result falls back to the rule-based structure (before, `vlm_page_structure` aborted the
    whole run, see D20/T6).
- **OpenDataLoader PDF 2.5.15 (Apache-2.0, Java):**
  - Extra `opendataloader`, runs in process.
  - Used twice: as structure analysis (`opendataloader`, pipeline `opendataloader`) and as an alternative writer
    that tags the PDF itself (`opendataloader_tagged_pdf`, pipeline `opendataloader_tagged`).
- **Docling 2.142.0 (MIT):**
  - It cannot be installed in the project environment, because it pins typer < 0.27. It therefore runs in an
    isolated environment (`uv run --no-project --with docling==2.142.0`, runner `adapters/external/docling_runner.py`).
  - Models are downloaded from HuggingFace on the first run (about 0.5 GB).
- **DocLayout-YOLO 0.0.4 (AGPL-3.0):**
  - Isolated environment, which also keeps the licence separate.
  - The weights are a pickle and are only loaded from a file the user supplies (`PDFA11Y_DOCLAYOUT_YOLO_WEIGHTS`).
  - It has no reading order and no heading levels: the order comes from XY-cut, and the levels are normalised.
- **GPT (`openai`) and Gemini (`gemini`):** providers via the OpenAI-compatible endpoints. There is no default model,
  and the costs are not estimated. They are remote and commercial, so consent per document class is required.
- **Not integrated as a pipeline stage:**
  - PyMuPDF and pdfplumber for parsing and layout: they provide no glyph ↔ operator mapping, which the tagging
    needs. They are covered in the technology test (T1/T2).
  - PAC: Windows only, no command line on macOS.

First run on gesamtmitdb2518, deterministic, no AI (2026-11-06):

| tool | regions (aligned) | H1/H2 | lists (LI) | figure | veraPDF ua1 | time |
|---|---|---|---|---|---|---|
| opendataloader | 40 (38) | 1/1 | 14 (27) | logo | only 7.3-1 (Alt, comes from GenAI) | 5 s |
| docling | 46 (40) | 9/0 | 5 (19) | logo | only 7.3-1 | 8 s warm, 111 s on the first run |
| doclayout_yolo | 43 (38) | 8/0 | 0 | none (logo became an artifact) | compliant | 60 s, CPU |

DocLayout-YOLO is "compliant" only because it misses things: the DocStructBench model has no list class, so the
19 list items become P. It returns no heading levels, so all headings are H1. And it did not detect the logo, so the
logo became an artifact and needs no Alt. Conformance alone therefore says nothing about structural quality; the
comparison needs pdfeval (structure requirements) and a look at the roles.

DocLayout-YOLO imports `huggingface_hub` without declaring it; the isolated environment adds it.
The weights `doclayout_yolo_docstructbench_imgsz1024.pt` come from HuggingFace (juliozhao/DocLayout-YOLO-DocStructBench),
sha256 `9a2ee022…86e2` checked against the LFS oid, stored in `var/models/doclayout_yolo/` (git-ignored).

## D22 EasyOCR, PaddleOCR (OCR + PP-DocLayout); Tika, Nougat not integrated; iText not wanted (2026-11-06)

- **Shared OCR text layer (`adapters/ocr/text_layer.py`):**
  - EasyOCR and PaddleOCR return text with boxes only, unlike Tesseract, which writes its own text PDF.
  - pdfa11y writes the invisible layer itself. It uses one embedded glyphless TrueType font (fontTools) as a
    Type0/CIDFontType2 font with Identity-H.
  - Every CID maps to an empty glyph 1, so .notdef is never used. The code is the UTF-16 code unit, and
    ToUnicode maps it back 1:1.
  - Text uses render mode 3, font size = box height, and Tz to fill the box width.
  - veraPDF ua1 passes with 0 failed rules.
- **Pins and runtime:**
  - `easyocr` runs EasyOCR 1.7.2 (PyTorch), languages de,en.
  - `paddleocr` runs PaddleOCR 3.7.0 / PaddlePaddle 3.3.1 with the PP-OCRv5 latin model, lang de.
  - Both run in isolated uv environments. The models are in `var/models/easyocr` (94 MB) and `var/models/paddle`.
- **Pipelines:** `easyocr`, `paddleocr` (baseline with a different OCR) and `paddle_layout`.
- **`paddle_layout` (PP-DocLayout_plus-L):** has 20 classes, including doc_title and paragraph_title, but no list
  class and no heading levels. It is ordered by XY-cut, like DocLayout-YOLO.
- **Not integrated:**
  - Apache Tika: text and metadata without coordinates or operator mapping, which is not usable for tagging.
  - Nougat: Markdown without boxes, trained on English arXiv papers, very slow on CPU.
  - iText: the user does not want it.
  - pikepdf was already the parser and writer.

OCR test: gesamtmitdb2518 rendered to 200 dpi images (4 pages, no text layer). The extracted text was compared
with the original text layer (5616 characters, 110 umlauts/ß):

| OCR | CER | umlauts/ß | words found in original | veraPDF ua1 | time (incl. first model download) |
|---|---|---|---|---|---|
| tesseract eng (baseline) | 3.5 % | 0 | 85.6 % | – | 12 s |
| tesseract deu+eng | – | – | – | – | **deu traineddata missing**: the stage falls back to `none`, no text |
| easyocr de,en | 1.6 % | 112 | 99.3 % | compliant | 135 s |
| paddleocr de | **0.8 %** | 112 | **99.9 %** | compliant | 243 s |

Important: the pipelines with `lang: deu+eng` (docling, opendataloader, doclayout_yolo, ...) get no OCR on
scanned pages on this machine until `deu.traineddata` is installed.

Layout on gesamtmitdb2518, compared with D21:

| tool | regions (aligned) | H1/H2 | lists | figure | veraPDF ua1 | time |
|---|---|---|---|---|---|---|
| paddle_layout | 43 (41) | 2/8 | 0 | none (logo detected as `header` -> artifact) | compliant | 29 s incl. model download |

The §-headings are detected cleanly, better than DocLayout-YOLO. One false positive is
"§ 8 Es gilt deutsches Recht.". As with YOLO, "compliant" hides the missing lists and the missing logo figure.

## D23 Best tool per sub-function: lingua for language; Tika examined and rejected; reading-order reference corrected (2026-11-06)

The user wants the best tool for each specific sub-function, even if the tool is weaker for its stage as a whole.
Each candidate was checked against measurements:

| Sub-function | Candidate | Evidence | Decision |
|---|---|---|---|
| Language of passages (element `Lang`) | lingua 2.2.0 | T4: 100 % vs. 71 % (stop words) on 84 segments; the stop words also give "fr"/"pt" for German | **integrated** (`rule_semantics.lang_detector: lingua`, default; stop words as fallback). Element language from 6 words at confidence ≥ 0.9. Checked on 4 Test Files: no false assignment (everything else ≤ 0.56) |
| Document language | lingua | stop words already correct on long text | lingua as well (same code path) |
| OCR | PaddleOCR | D22: CER 0.8 % vs. 1.6 % (EasyOCR) vs. 3.5 % (Tesseract eng) | selectable since D22 (pipeline `paddleocr`) |
| Reading order | Docling / OpenDataLoader / PyMuPDF | T6b (below) | **not integrated**: the lead is one page and comes from our own line-building bug |
| Independent reader view (word breaks) | Apache Tika 3.3.3 (PDFBox) | see below | **not integrated**, own check instead |
| Tables | Docling TableFormer | neither test document has tables | not measurable, not integrated |

**Reading order (T6b):**
- The T2 reference (Apple Vision OCR) reads spreads and columns row by row across the gutter. That is why
  PyMuPDF/pdfplumber scored ~0.9 and the pdfa11y structure tree only 0.56. The finding "reading order is the biggest
  weakness" was wrong.
- Against hand-checked reading regions (`tests/Technology Testing/scripts/bench_order.py`):

  | pipeline | mean |
  |---|---|
  | rule_based | 0.78 |
  | opendataloader | 0.80 |
  | docling | 0.81 |
  | paddle_layout | 0.69 |
  | doclayout_yolo | 0.72 |

  Spreads score 0.95–1.00. Page 8 is the exception: docling 0.91, rule_based 0.76.
- Cause on page 8: the line building joins "Einführungsveranstaltungen" (left column) and "faber" (right column, 8 pt
  gutter < 1.2 em) into one line, so XY-cut finds no vertical gap.
- This is our own bug and still open; fixing it beats bringing in a foreign component.
- Separately, vertical text (page 32) is read backwards as single letters.
- In passing, a region-builder bug was fixed: a Link annotation over header/footer text became a child of an
  Artifact (IR validation failed on Erstsemester with `paddle_layout`).

**Apache Tika:**
- With `extractMarkedContent`, Tika reads the tagged content in structure order. That is a view independent of
  pdfeval.
- In a first comparison it reported glued words in all pdfa11y outputs ("deruniversität").
- Cross-checking against the content operators showed that Tika/PDFBox drops a space at the end of every
  marked-content sequence. Our OCR text layer, for example, contains "den␠" | "Einwand", and Tika reads "denEinwand".
- Tika's measurement is therefore wrong (lehrreich: 10.4 % according to Tika, 0.0 % in reality). Tika is not
  integrated, and the jar was deleted again.
- The class of defect is real, though: words separated only by position, with no space character.
- pdfeval therefore measures it itself as **UND-03-D2** "Wortabstände innerhalb von Zeilen sind als echte Leerzeichen
  kodiert" (supplemental, deliberately not under the blocker PER-19; PDF/UA only *recommends* real spaces,
  ISO 32000-1 14.8.2.5).
  - The rule takes glyphs in content order with position and MCID.
  - A gap of 0.25–3 em on the same baseline with no whitespace character between, inside the same block element, is
    counted.
  - Letter spacing and line ends are not counted, because readers treat a line change as a word break.
  - Catalog and scoring config go to 1.1.0. The mutation `spaces_as_kerning` checks the rule.

| PDF | UND-03-D2 |
|---|---|
| Beispiel-Dokument (PDF/UA), PerEpi accessible, lehrreich | 0.0 % |
| pdfa11y Erstsemester (rule_based / opendataloader) | 0.5 % (TOC number→title by tab, "hoffen, dass\|diese") |
| pdfa11y gesamtmitdb2518 (paddle_layout) | 3.2 % ("(1)\|Geförderte", "a.\|Es besteht": source without spaces) |
| EasyOCR/PaddleOCR text layer before / after the fix | 1.2 % / 0.0 % |

The missing spaces come from the source PDFs, and pdfa11y does not repair them yet. One option would be ActualText
with spaces on the affected spans.

The check found a bug in the new OCR text layer: no space between words. It is fixed, and every word now gets a
real space after it.

## D24 Mathematical formulas: detection, LaTeX, speech, MathML, labels (2026-11-06)

Before this, pdfa11y had no formula support. Formula regions of external tools became P, and formula images became
Figures without Alt. Technology test T9 (`GPT.pdf`, page 6: five equations as raster images plus inline math in
the text) measured each sub-function separately. The correctness check against hand-written LaTeX was done by hand.

| Sub-function | Result | Choice |
|---|---|---|
| Find formulas | PP-DocLayout 5/5, Docling 5/5, DocLayout-YOLO 3/5 (two equations as headings) | PP-DocLayout (local, already integrated via `paddle_layout`); alternatively `detector: structure` uses the formula regions of the structure stage |
| Image → LaTeX | gemma-4-31B-it 5/5 (prompt v2; v1 1/5 because of Unicode output and lost JSON escapes), Docling CodeFormula 5/5 on the PDF page (0/5 on an image crop, also takes the equation numbers for formulas; 397 s for the page; re-measured 2026-11-20 (T9b, `results/T9b_formula_warm.json`): model loading 4 s, warm inference 398–406 s per page with automatic device and 443–465 s on CPU only, peak 2.0 GB, so the time is inference, not model download), PP-FormulaNet 4/5 (i→j renamed), pix2tex 2/5 | VLM; PP-FormulaNet locally as cross-check and as the no-AI path. Docling too slow, pix2tex too inaccurate |
| Speech (/Alt) | gemma-4 5/5; MathCAT (the NVDA/JAWS speech engine) has no ready Python binding and would need a Rust build | VLM; without AI a deterministic reader `latex_speech` (en/de), flagged for review |
| MathML | latex2mathml 3.81.1 (MIT) for all 6 formulas | PDF/UA-2: associated file (AFRelationship Supplement) on the Formula element |

**Adapter `formula_recognition` (enrich, before `genai_alt_text`):**
- **Matching:** A formula box is matched to an image Figure, or to text elements lying completely inside the box.
- **Inline formulas:** A contiguous run of words inside a paragraph (detector confidence ≥ 0.75) becomes a Formula
  child of the P. The chemical notation "Fe³⁺" (0.59) is deliberately left out.
- **Labels:** "(1) Einstein relation" to the right of the formula becomes the formula's Caption. The writer groups
  Formula + Caption in a Sect, as for Figure, because the Alt replaces the content.
- **Cross-check:** If the VLM and PP-FormulaNet disagree after normalisation, the formula gets `needs_review` and
  the issue `enrich.formula_disagreement`.
- **Pipelines:** `formulas` (deterministic) and `hybrid` (VLM + cross-check; the cross-check is off in `hybrid` since D50).

Results on GPT.pdf:

| | formulas | Captions | veraPDF ua1 | PER-14-S1 | cost |
|---|---|---|---|---|---|
| baseline | 0 (5 Figures without Alt) | – | 7.3-1 fails | n/a | – |
| formulas | 6 | 5 | 7.3-1 fixed | 0.94 | – |
| hybrid | 6 (cross-check: 4 agree; f3 is the PP-FormulaNet error) | 5 | 7.3-1 fixed | 1.00 | 0.018 credits for the whole run |

For a PDF 2.0 copy, all 6 Formula elements carry MathML as an associated file, and veraPDF ua2 shows no new
violation. The remaining rules (form widgets, non-embedded font, PDF/UA identifier, Desc of the existing audio
attachment) come from other pages of the test document.

**pdfeval gap:** pdfeval recognises formulas only by Formula tags or math fonts. The baseline with formula images
without tags therefore gets "not applicable" for PER-14 instead of "fail". A recognition check, for example
semantic (VLM classifies Figure crops) or using a layout detector, is not built yet.

## D25 Pipeline benchmark: technology per stage, router by measured GenAI benefit (2026-11-08)

* **Context.** The task required each stage's technology and the composition of `baseline`, `hybrid` and `preserve`
  to be chosen from benchmark results, not assumptions, with `auto` as the default.
* **Method.** A pre-registered protocol (`tests/Technology Testing/benchmark/PROTOCOL.md`):
  - 271 runs in 26 configurations;
  - dev / holdout / control / variant / extended splits;
  - one-factor ablations;
  - a lexicographic comparison rule (run ok → veraPDF compliant → fewer failed rules → Q or T → reference
    structure → cost).

  Report: [technology-benchmark.md](technology-benchmark.md).
* **Decision.**
  - **Router.** `auto` is the default. R2 routes to `hybrid` only for uncaptioned figures or text in math fonts.
    Columns and tables no longer trigger hybrid: `llm_refine` alone gave +0 −0 =6 on dev.
  - **OCR.** Default PaddleOCR (word F1 0.999), fallback Tesseract `deu+eng` (0.976). Tesseract now uses pdfa11y's
    own text layer. A crashing adapter falls back to the next candidate instead of aborting the run.
  - **Baseline.** Local formula recognition when `maybe_formulas`; tables of contents written as TOC/TOCI.
  - **Preserve.** Empty P become artifacts; the first table row becomes TH when the layout supports it.
  - **Rejected as defaults.** External layout tools as structure source, OpenDataLoader as writer, VLM page
    structure.
* **Results** (holdout, 8 documents never used for selection):
  - `auto` 8/8 veraPDF-compliant, `baseline` 2/8;
  - router hit rate against the per-document oracle 12/14, mean regret 0.003.
* **Trade-offs.** `hybrid` costs on average 93 s and 0.017 credits more per document than `baseline` (dev + holdout).
  PaddleOCR needs about 11 GB RAM.
* **Status.** Accepted. Every run writes `execution_report.json` (pipeline, rule, reason, characteristics,
  technology per stage, fallbacks).

## D26 Bounding-box convention per VLM provider (2026-11-08)

* **Context.** The image-first experiment ran `vlm_page_structure` with four VLMs. On Beispiel, Claude
  (claude-opus-5-5) recognised the text correctly, but 26 of 44 regions could not be aligned to PDF lines.
* **Evidence.** A synthetic page (990 × 1400 px, four boxes at known positions) was sent with the unchanged prompt
  `page-1.0`, which asks for 0-1000 coordinates:
  - gpt-5.5, gemini-3.5-flash and gemma-4-31B-it answered in 0-1000. Gemini and gemma deviated from the truth by
    at most 5 units; gpt-5.5 placed two right edges too far left (heading 483 instead of 507, paragraph 666 instead
    of 774), the other values within 2 units;
  - Claude answered in pixels of the image (e.g. figure 520, 300, 902, 561 for the true 520, 300, 900, 560 px).
* **Decision.**
  - Every provider declares the convention it follows reliably (`AIProvider.bbox_units`: `norm1000` by default,
    `pixels` for Anthropic).
  - The prompt (`page-1.1`, `prompts.page_system`) asks for exactly that convention and gives the pixel size of the
    image when pixels are requested. The 0-1000 wording is unchanged from `page-1.0`.
  - If 0-1000 was requested but values above 1050 come back, they are read as pixels. This is recorded as Decision
    `vlm.bbox.pixels_detected`.
* **Result.** Claude on Beispiel: 40 of 44 regions aligned, no unclaimed lines (before: 18 aligned, 26 unclaimed).
  The probe with the pixel prompt deviated by at most 4 units on the 0-1000 scale.
* **Alternatives.** A single pixel convention for all providers was not chosen: gemma-4 and Gemini followed 0-1000
  reliably, and changing their prompt would have invalidated the earlier `g_vlm` runs for comparison. Other options
  were not considered.
* **Consequence.** The convention is a property of the provider class, not of the model. Other Claude models are
  assumed to behave the same; this is not measured.

## D27 AI keys on the public server (2026-11-08)

* **Context.** The REST API will run publicly (later on a university VM). The author decided:
  - one uniGPT key serves all users;
  - keys for OpenAI, Anthropic and Gemini are not placed on the server; users may supply their own.
* **Evidence.**
  - LiteLLM accepts a provider key in the request body for any deployment
    ([client-side credentials](https://docs.litellm.ai/docs/proxy/clientside_auth), read 2026-11-08).
  - [Issue #17115](https://github.com/BerriAI/litellm/issues/17115) reports that requests without their own key could
    be routed with another client's key. It was closed as stale on 2026-06-03 without a fix.
  - LiteLLM does not store request content in its spend logs by default (`store_prompts_in_spend_logs`).
* **Decision.**
  - **uniGPT through LiteLLM** (`deploy/server/litellm/`): the uniGPT key lives only in the proxy's environment. The
    API holds a virtual key with a credit budget per period. The proxy configuration contains only the uniGPT models;
    `store_prompts_in_spend_logs: false` and `disable_error_logs: true`.
  - **Own keys directly to the provider** (`X-AI-Key` with `options.ai_provider`): they never pass the proxy. They
    stay in the API process's memory (`secrets.VAULT`) and are handed to the run's child process as a start argument.
    They are not written to the database, the run directory, the ledger or a log, and AI error texts are redacted.
  - Own keys apply to the remediation roles `llm` and `vlm` only. The evaluator roles keep the server's model, so
    the judge stays independent of the generator.
  - Using GenAI still needs `allow_ai` on the API key, also with an own key.
* **Why LiteLLM for uniGPT but not for own keys.**
  - For the shared key the proxy gives what the direct provider cannot: one budget across all users, the provider
    key kept away from the API process, central spend records.
  - For own keys the user pays, so a shared budget is pointless. Routing them through the proxy would only add the
    exposure described in issue #17115.
* **Alternatives.**
  - Everything through LiteLLM with client-side keys: rejected because of issue #17115.
  - Everything direct, without the proxy: possible (`unigpt` provider and `PDFA11Y_MAX_CREDITS` per run). Rejected
    because there is no cap across users and runs, and the uniGPT key would sit in the API's environment.
  - Storing users' keys encrypted per API key: not considered, because nothing requires persistence.
* **Consequences.**
  - Own keys need the embedded worker (503 otherwise) and are lost on a restart (the run fails with a message).
  - Reruns with own keys are not supported.
  - A per-user cost budget does not exist; per user there are only runs per day and the per-run cap.
  - Status: code and tests implemented; deployed on the university VM on 2026-11-09 (reachable only from the
    university network, L-OPS-08). Virtual key and spend recording checked live; exhausting the budget not tested
    (L-OPS-06, L-OPS-07).

## D28 Brochure structure and "GenAI where it cannot make it worse" (2026-11-11)

* **Context.** PAC and a manual look at "Informationen für Erstsemester" (a brochure) showed three gaps: the TOC
  (page number first, no leaders, every entry linked) was no TOC; the university logo on the cover (one outlined
  vector path) was an artifact; `www.asta.ms/...` was not linked because the URL breaks at a hyphen. The author asked
  to use more GenAI where it is certain not to make results worse.
* **Decision.**
  - **TOC from linked entries** (rule, deterministic): lines that start with a page number and carry an internal
    link of the source, ≥ 3 per page and the majority of the block, form TOC > TOCI (`toc_linked_entries`).
  - **Vector logo candidates** (GenAI, hybrid only): a single complex path (≥ 16 operators, ≥ 2500 pt², not over a
    photo) becomes a candidate Figure that takes no text and no caption. It stays a Figure only if the VLM returns an
    alt text with confidence ≥ 0.7 and does not call it decorative; otherwise, or when no VLM step ran, the writer
    writes it as the artifact it was before. baseline never creates candidates (a Figure without alt text would
    fail PDF/UA 7.3).
  - **Slug-hyphen URLs** (rule): the hyphen at a line break counts as part of the URL only if the broken path segment
    joins ≥ 3 words with hyphens and the continuation ≥ 2 (revises D13).
* **How "not worse" is ensured.** GenAI decides only cases the rules settled by default (residual vector graphic ->
  artifact); any failure or doubt restores the rule result; the safety net is in the writer. Measured: the same code
  with and without the changes on the 14 digital main documents (`baseline` and `hybrid`, one run each).
* **Result (2026-11-11/12, `results/regress.json`).**
  - No document became worse in veraPDF compliance, failed rules or pdfeval T (threshold -0.005); 12 of 14
    identical in `baseline`, 10 of 14 in `hybrid`.
  - Erstsemester: TOC with 35 entries; 25 of its source links pointed to the whole page and now point to the heading
    (writer retarget, R-14); the AStA URL is linked. T -0.0005: the new link adds two target-size instances
    (WCAG 2.5.8) that fail like the other URL links on that page.
  - GPT.pdf: its TOC on page 1 (11 linked entries) is recognised for the first time.
  - Logos confirmed by the VLM: university logo (Erstsemester p. 1, wissen p. 11), newspaper logo (wissen p. 11);
    4 candidates in lehrreich rejected as decorative.
  - A first candidate rule produced a wrong Figure: a decorative shape behind two photos (lehrreich p. 27) was
    "confirmed" with a description of the photos. Candidates over raster images are now excluded; test added.
  - A first implementation also broke the reservation of vector-cluster content (IR validation failed on
    Erstsemester and lehrreich in both variants); fixed and covered by a test before the measurement was repeated.
* **Limits.** "Not worse" is measured on 14 documents with one run per variant; in `hybrid` the remaining
  differences include VLM variance (an Erstsemester photo was decorative in one run, described in the other). The
  quality of the VLM alt texts was checked by looking at the four confirmed logos, not by a metric.

## D29 Alt text in the document language (2026-11-12)

* **Context.** The author asked in which language alt texts are generated. `genai_alt_text` names the document
  language in its prompt; the image-first page prompt (`page-1.1`) did not, and the document language was only
  determined after that stage.
* **Measurement before the change** (`tests/Technology Testing/benchmark/alt_language_scan.py`,
  `results/alt_language.json`; all stored runs; alt texts of ≥ 4 words; "other language" = lingua confidence ≥ 0.9
  for a language other than the document `/Lang`): see the result table below.
* **Decision.**
  - `vlm_page_structure` names the document language in the user text (`page-1.2`): the catalog `/Lang`, else
    lingua over the page text (`prompt_language`).
  - Every generated alt text (`genai_alt_text`, `vlm_page_structure`) is checked with lingua
    (`alt_language_mismatch`). If it is clearly in another language, one text-only request translates it
    (`alt-lang-1.0`). The translation is used only if lingua no longer sees another language and its length is
    plausible; otherwise the alt text stays and the Figure gets `/Lang` of the language it is written in.
  - If the alt text is in the language of the page text and only the catalog `/Lang` differs, it is not translated
    (that would follow a wrong `/Lang`, L-SEM-15, since resolved by D37); the Figure gets `/Lang`.
* **Why this cannot make a result worse.** The check fires only at confidence ≥ 0.9 and ≥ 4 words; any failure,
  doubt or implausible translation keeps the original alt text and adds a correct `/Lang`. A translation request is
  made only for alt texts that were in the wrong language.
* **Why translation and not a new image request.** A new page request in image-first would also return new regions;
  a text-only translation keeps the content the VLM saw and is cheap. Its meaning is not checked (L-SEM-16).
* **Rationale for the thresholds.** At ≥ 0.9 and ≥ 4 words the check did not fire on any of the stored
  `genai_alt_text` alt texts, whose prompt already names the language (see results).
* **Results.**

  | Measurement | Source | Result |
  |---|---|---|
  | Stored `genai_alt_text` alt texts (`alt-1.1`, language in the prompt) | `results/alt_language.json`, 131 runs | 0 of 1594 checked alt texts in another language |
  | Stored image-first alt texts before D29 (`page-1.0`/`page-1.1`) | same | 79 of 279: gemma-4 32/97, gpt-5.5 28/71, claude-opus-5-5 19/102, gemini-3.5-flash 0/9 |
  | image-first after D29 (`page-1.2`), info_plagiate_prueflinge, gemma-4-31B-it via uniGPT, one run, 2026-11-12 | run-6bf9aa1a91d7 | 5 of 5 alt texts German, no translation needed; the stored runs before had 2 of 2 in English |
  | same, wissen_leben_10_2026 | run-7c8a76127ccb, run-2860e6171c87 | **not evaluable**: uniGPT answered HTTP 503 ("no healthy" backend) for 9 and then 11 of 11 pages; the 2 alt texts received were German |

  The translation path and the `/Lang` fallback ran only in tests (scripted provider); on real documents they were
  not triggered. Whether the corpus-wide share drops is **not evaluated** (one document).

## D30 Standard fonts: metric-compatible Liberation substitute (2026-11-12)

* **Context.** GPT.pdf failed PDF/UA-1 only because a choice field shows its value ("Digital PDF") in a
  non-embedded Helvetica (7.21.4.1; clause 5 followed because the identification was withheld). PDF allows the 14
  standard fonts to stay non-embedded, PDF/UA does not. The existing repair only handled TrueType fonts found in the
  file or installed on the machine (L-WR-09). The author asked for a general solution, not one for this file.
* **Decision.**
  - Bundle Liberation Sans, Serif and Mono 2.1.5 (SIL OFL 1.1, `src/pdfa11y/resources/fonts`) and embed a TrueType
    subset in place of a non-embedded Helvetica, Times or Courier (all four styles) and their Arial / Times New Roman
    / Courier New names (`std_fonts.py`); for TrueType fonts of these names, only when no installed font matches.
  - **Guard:** every code the document shows must map to a glyph of the substitute, and that glyph must have the
    advance width the document was laid out with (the font's /Widths, else the Adobe core metrics shipped with
    pdfminer.six) within 1/1000 em. Otherwise nothing changes and `write.font_not_embedded` is reported.
  - The font becomes non-symbolic TrueType with `/WinAnsiEncoding` and `/Differences` in AGL names wherever the
    original encoding shows another glyph (7.21.6); `/Widths` come from the embedded program (7.21.5). Unused
    WinAnsi codes are read as bullet (ISO 32000-1 Annex D.2, note 6; reportlab writes "•" as code 127).
  - A font object that is also the AcroForm default font (`/DR`) is copied first; `/DR` stays unchanged.
* **Why the guard.** Measured with the Adobe metrics: Liberation Mono equals Courier in all 229 Latin glyphs;
  Liberation Sans and Serif differ from Helvetica and Times in 5 glyphs (divide, plusminus, macron, mu,
  periodcentered; 3-5 per style). With the guard no text moves; only glyph shapes change slightly
  (Liberation Sans is drawn like Arial).
* **Not chosen.** Converting text to outlines (no longer text); removing the appearance and setting
  `NeedAppearances` (no fixed appearance); fonts installed on the machine only (the server has none of them).
* **Results (2026-11-12).**
  - GPT.pdf `baseline`, no AI: veraPDF PDF/UA-1 compliant (before: 7.21.4.1, 5), identification added; page 8
    differs only inside the field text ("Digital PDF", about 45 x 9 pt in a 3x rendering), same position.
  - `baseline` over the 14 Test Files against `xb_on` (2026-11-11): no document worse in failed veraPDF rules;
    GPT.pdf better; the other 13 contain no non-embedded standard font and are unchanged.
  - Synthetic fixture `nonembedded_fonts.pdf` (Helvetica, -Bold, -Oblique): compliant (test).
  - GPT.pdf with `-p auto` (route `hybrid`, gemma-4-31B-it via uniGPT, one run): veraPDF compliant, 20 of 20
    applicable requirements passed, identification added.
* **Limits.** Symbol and ZapfDingbats are not covered; text that uses one of the 5 differing glyphs keeps the
  original font; `/DR` keeps the non-embedded font, so text a user types into a form field later is set in it
  (L-WR-11).

## D31 LLM table structure behind drawn cues; pdfeval checks for untagged tables (2026-11-12)

* **Context.** PAC showed two of the three tables on p. 4 of GPT.pdf as single P. The rule detector needs ruling
  lines in both directions. In the experiment of technology-benchmark.md §14 (GPT.pdf, 5 reference tables),
  gemma-4-31B-it and DeepSeek-V4-Flash rebuilt all tables exactly from the page's text segments; Docling TableFormer
  found all tables but no merged cells; line-based tools found 1 or 2. pdfeval did not notice the missing tables
  (L-EVAL-14). The author asked for both: tables in pdfa11y with GenAI where it cannot make results worse, and a
  pdfeval check.
* **Decision (pdfa11y).** New optional step `genai_tables` in `hybrid` after `llm_refine` (processing-pipeline.md
  §3.3a): one text-only `llm` call (gemma-4) per candidate page; cells reference segment IDs. A new table needs valid,
  unique IDs, ≥ 2 × 2 cells, confidence ≥ 0.7, a data cell, consistent geometry, text from paragraphs or list parts
  only, and a **drawn cue** (ruling/fill ≥ 60 % of the width, "Table N" caption, or scan). An existing rule table is
  revised only with the same text and rows and without losing a header position.
* **Why the cue.** In the experiment the only false positive of gemma-4, DeepSeek and Docling was a two-column link
  list without lines (p. 7); all 5 reference tables had a cue. Tables drawn without any line, fill or caption stay
  undetected (L-SEM-17); that is the conservative side.
* **Why text only.** gemma-4 without the image reached the same result as with it (TB 14) at lower cost.
* **Why gemma-4, not Docling.** Docling missed the merged cells and the second header row, adds an isolated
  environment and found the TOC as a table; gemma-4 is already the `llm` role of `hybrid`. Docling remains measured
  as an alternative.
* **Decision (pdfeval).** PER-13-S2 with the page image and the judge model (DeepSeek-V4-Flash), catalogue 1.2.0
  (pdfeval ADR-0011). The judge is a different model with the image, so pdfa11y's tables are not judged by the method
  that produced them.
* **Results (2026-11-12, one run each).**
  - GPT.pdf `hybrid`: 5 of 5 tables, cell accuracy 1.0, header F1 1.0, merged cells 2/2, no false positive; the
    p. 12 index tagged as a table (ambiguous in the reference); p. 11 index rejected (every cell marked as header);
    veraPDF compliant, 20 of 20 applicable requirements passed (`run-84992fe5c1d9`).
  - pdfeval on GPT.pdf: PER-13-S2 0.125 before, 0.5 after (p. 11 index judged as an untagged table); PER-13-S1 0.25
    before, 1.0 after (ADR-0011).
  - Regression over the 14 Test Files (`tt_off` = `hybrid` without `genai_tables`, `tt_on` = `hybrid`, same code,
    one run each, `results/regress_tables.json`, final state 2026-11-13 with cue first): **14 of 14 comparable, none
    worse.** GPT.pdf better (T 0.9335 → 0.9407, 7 tables instead of 1, 45 instead of 5 header cells; veraPDF
    compliant in both); the other 13 identical in compliance, failed veraPDF rules, T and role counts (21 proposals
    rejected, 15 of them in lehrreich).
  - Cost and time: 39 pages sent (99 before cue first); AI cost of the 14 documents 0.250 → 0.394 credits (+58 %,
    uniGPT-reported); lehrreich alone +0.089 (21 pages whose decorative lines pass the cue); `genai_tables` took 210 s
    in total.
  - History of this measurement: a first `tt_on` series without cue first (+130 % cost on 12 documents) and two
    budget-limited runs were moved to `var/bench/superseded/regress_tables_v1/` and `regress_tables_budget/`; the
    benchmark's total cap was raised by the author (2.0 → 2.3 → 2.39 counted, about 0.4 credits for the final series).
* **Limits.** One synthetic document for the table quality; `/Headers` is not written (Scope only); the router does not
  choose `hybrid` because of tables; model variance not measured.

## D32 Long descriptions of complex figures from agreeing readings (2026-11-13)

* **Context.** pdfeval judged the alt text of the Gantt chart on p. 9 of the Abschlussbericht PerEpi as correct but
  general: "enthält nicht die einzelnen Zeiträume und Beziehungen". The author asked for a structured text
  alternative for all complex figures that need it.
* **Measured before the decision** (gemma-4-31B-it via uniGPT, one run each, reference read from a 4x rendering):
  - The whole Gantt image (uniGPT passes about 257 image tokens) gave plausible but wrong periods: 0 of 23 correct.
  - The image cut into horizontal strips with the header repeated: 4 strips 18 of 24 rows correct plus 1 invented
    row ("WP2d"); 6 strips 17 of 23; 5 strips 18 of 22.
  - Keeping only start/end values on which the 4- and the 6-strip reading agree: 38 values, **0 wrong**. A majority of
    three readings kept 42 values but 2 wrong, so it was not adopted.
* **Decision.** New optional step `genai_long_description` (`adapters/ai/long_description.py`, prompt
  `longdesc-1.2`) after `genai_alt_text` in `hybrid` and `preserve`:
  1. Candidates: Figures with alt text whose figure type, alt text or caption names a complex kind, or that cover
     ≥ 8 % of the page; at most 20 per document.
  2. One VLM call classifies the figure: `grid` (table image, Gantt, timeline), `chart`, `flow`, or `simple`
     (photo, logo, illustration: nothing changes).
  3. Two readings with different framings: grid in 4 and 6 strips with the header repeated; chart and flow with a
     2 % and a 12 % margin. Flow readings return boxes (name and full text) and connections (with an arrow only if
     both readings see one).
  4. Only facts present in both readings are kept (normalised text, numbers within 1 %); with a text layer inside the
     figure, labels must also occur in it. At least 3 facts, else nothing changes.
  5. The code composes the text in the document language ("Einzelheiten: …", "Beginn/Ende", "ist verbunden mit")
     and appends it to the existing alt text, also to an author's alt text in `preserve` (`extend_author_alt`);
     if facts were dropped, the text ends with "Weitere Angaben waren nicht sicher ablesbar." The Figure is marked
     `needs_review`.
* **Why /Alt.** PDF/UA-1 has no long-description mechanism that screen readers support; a visible appendix would
  change the document's appearance; associated files on structure elements exist only in PDF 2.0.
* **Results (Abschlussbericht PerEpi, `auto` → `preserve`, 2026-11-13, one run).**
  - Gantt chart (p. 9): 23 work packages with description and responsible partners; 20 start/end values, all correct
    against the reference; periods of WP1-WP3 left out (readings disagreed).
  - Interaction diagram (p. 10): 7 connections, all correct, described as undirected (the figure has lines, no
    arrows); boxes with their text including WP6, which has no connection; WP3 box left out (readings disagreed).
  - veraPDF compliant, identification added; 14 VLM calls for both figures (version 1.0 run), about 0.011 credits.
  - pdfeval (DeepSeek-V4-Flash, `quick`, one run each, before vs. after version 1.1): PER-01-S1 0.75 → 1.0 (both
    figures 3 → 4); PER-02-S1 0.5 → 0.5 (2 and 2): the judge now names the missing WP1-WP3 periods and, for the
    diagram, WP6 and the PIs, which version 1.2 adds. S of the whole document changed by sampling of other rules
    (different items in OPE-07, OPE-08, UND-04), not by the figures.
* **Limits.** Validated on two figures of one document; charts were tested only with a scripted provider; text is
  read from the image, so OCR-like slips occur ("KOLLLaborator"); long alt texts (here 3,350 characters) are read in
  one piece; the corpus-wide effect and cost are not measured.

## D33 Mixed-language paragraphs (2026-11-13)

* **Context.** GPT.pdf p. 2 (English document): one paragraph holds a German, an English and a Turkish line. Language
  was detected per element, so lingua saw the whole paragraph, answered `tr` (0.986) and the whole paragraph got
  `/Lang tr`; the German and the English line would be read with Turkish pronunciation.
* **Decision.** `rule_semantics._split_languages` (before the element-level detection): the lines of a P, LBody or
  Quote are detected one by one (lingua, ≥ 4 words, confidence ≥ 0.9); an undecided line joins the run before it. Only
  if ≥ 2 runs in different languages are each confirmed as a whole is the paragraph split: it takes the language with
  the most text (no `/Lang` if that is the document language) and every other run becomes a Span child with `/Lang`.
  Elements with an author's `/Lang` or adopted from existing tags are not split.
* **Results.** GPT.pdf p. 2: paragraph English, "Deutsch: …" Span `de`, "Türkçe: …" Span `tr`. Dry run over the
  stored IRs of the 14 Test Files (no AI): 5 splits in 3 documents; 4 correct (GPT.pdf; three English or German
  titles in the Abschlussbericht), 1 partly: db2516 "…dium „Sustainability Performance Management“" is tagged `en`
  with the word end "dium" of "Studium" (L-SEM-19).

## D34 Text contrast repair (2026-11-13)

* **Context.** pdfeval reported low text contrast in GPT.pdf (p. 9 "very pale gray text on light gray", 1.55:1). The
  author asked that poor contrast be improved. Until now pdfa11y never changed how a page looks (D13).
* **Decision.** New deterministic step `contrast_repair` (`adapters/enrich/contrast.py`) in `baseline`, `hybrid` and
  `image_first` after `rule_semantics`; the writer applies it (`_color_overrides`, `content_tagger.tag_page`):
  - per text-showing operator: background = dominant colour of the rendered region (≥ 60 % of it, else skipped);
    required ratio 4.5:1, or 3:1 for text ≥ 18 pt or bold ≥ 14 pt (WCAG 2.2);
  - the colour moves **away from the background only** (darker text darker, lighter text lighter) by the smallest mix
    with black or white that reaches the ratio + 0.3; hue kept; if that is not possible (e.g. white text on a mid-tone
    fill) the text stays and `enrich.contrast_not_repairable` is reported;
  - the writer sets the new colour before the operator and restores the original after it; pages with
    `cs`/`sc`/`scn` are skipped; invisible text, text in form XObjects and `preserve` (no content rewrite) are not
    covered.
* **Revision of D13.** Colour of low-contrast text is the one change of appearance pdfa11y makes; layout, size and
  wording stay unchanged.
* **Results (2026-11-13).** GPT.pdf `baseline`: 3 text runs recoloured (p. 9 grey 1.55 → 4.8:1; p. 12 orange codes
  2.61 → 4.8:1); veraPDF compliant; pdfeval PER-18-D1 fail → pass; integrity passed (p. 9: 0.15 % of the pixels changed,
  limit 0.2 %); pdfeval scoring 1.3.0 no longer counts such colour-only changes (ADR-0012). Baseline over the 14 Test Files: a first version recoloured white text on mid-tone fills to dark grey
  (wrong direction; Erstsemester, plagiate, lehrreich, wissen); after the fix those 483 runs are left unchanged and
  reported as not repairable; only GPT.pdf changes.
* **Limits.** See L-WR-12. Colour-only meaning (PER-17, the coloured circles on GPT.pdf p. 9) is not repaired: the
  meaning is not stated anywhere in the document and would have to be invented.

## D35 Document title from the cover's display type (2026-11-13)

* **Context.** lehrreich (a magazine-like brochure, no metadata title) got the title "Geowissenschaften LEHR-
  Wirtschaftswissen- schaftliche Fakultät" in `hybrid`: the structure stage had joined rotated faculty names around
  the cover's star with "LEHR-" into one H1, and the first H1 became the title. In `baseline` the title was
  "Vorwort" (first H1, page 2). Both are wrong; the cover reads "LEHR-REICH – Einblicke in die 16 Fachbereiche".
* **Decision.** Order in `rule_semantics`: metadata title (unless a placeholder) > **cover display text** >
  first H1 (only if coherent) > largest line on page 1 > file name.
  - `cover_title`: spans of page 1 within 15 % of the largest size form the title if that size is ≥ 1.8 × the body
    size; joined in content order, a hyphen at the end of a span before a letter is a line-break hyphen; the next size
    class (≥ 1.3 × body) is appended as " – subtitle" if all of it lies within 1.5 × the title size; ≤ 20 words.
  - `_coherent_heading`: a first H1 whose span sizes differ by more than 1.5× is rejected
    (`title.h1_rejected`).
* **Results (dry run over the stored IRs of the 14 Test Files, no AI).** 8 documents have a metadata title and are
  unchanged; db2516, db2518, db2522, db2632, isced and plagiate keep their title (same text or rule not applicable);
  lehrreich → "LEHRREICH – Einblicke in die 16 Fachbereiche" (also verified end to end, `baseline`); wissen
  "wissenROKTOBER 2026 | 20. Jahrgang, Nr. 6 DI leben E Z E I" → "wissen – leben" (masthead).
* **Limits.** The title is built from text only: the university name in the logo is not part of it; a cover whose
  largest text is not the title (e.g. a year) would give a wrong title; the incoherent H1 itself stays in the
  structure tree (a structure problem of graphic covers, not solved here).

## D36 Page `/Tabs` values valid for the file's PDF version (2026-11-13)

* **Context.** PAC 2024 aborted on the output of wissen_leben_10_2026.pdf (hybrid, run-e0d2d03eecdd) with the .NET
  message "The given key was not present in the dictionary"; the other Test Files opened. Checks of the output found
  no dangling reference: structure tree, ParentTree (MCIDs, annotation keys, `ParentTreeNextKey`), RoleMap/ClassMap,
  resource names in content streams, fonts, destinations and XMP were consistent. The one property unique to this
  file among the 14 Test Files: every page has `/Tabs /W` (InDesign 21.6 export). `/W` (widget order) and `/A`
  (annotation-array order) were introduced in PDF 2.0; the file is PDF 1.7, where only `/R`, `/C`, `/S` exist. The
  writer set `/S` only on pages with annotations, so 4 of 11 pages kept `/W`.
* **Decision.** `_document_level` sets `/S` on pages with annotations (as before) and on every page whose `/Tabs`
  value is not defined for the file's PDF version (`/R`, `/C`, `/S` below 2.0; plus `/A`, `/W` for 2.0). Valid values
  on pages without annotations stay as they are. Counter `tabs_invalid_for_version_fixed` in `write_mapping.json`.
  `/S` is the value PDF/UA-1 requires on annotated pages and matches a tagged document.
* **Status of the cause.** Falsified (2026-11-13): PAC aborted with the same message on the copy with only the 4
  `/Tabs` values changed (`out/pac_test/wissen_leben_10_2026_tabsS.pdf`) and on a new baseline output with D36. The
  normalisation is kept because an out-of-version value is still invalid in the file; neither veraPDF (PDF/UA-1
  checks `/S` only on annotated pages) nor pdfeval report it. The PAC abort is tracked in L-WR-13.
* **Tests.** `tests/test_writer_tabs.py` (2): `/W` in a 1.7 file becomes `/S` on pages without annotations; a valid
  `/R` on such pages is kept.

## D37 Correcting a contradicted catalog language (2026-11-14)

* **Context.** Beispiel-Dokument_Rev1.pdf (Microsoft Word 2019) has the catalog `/Lang en-DE`, but its text is German;
  Word itself marked 70 marked-content sequences `/Lang de-DE`. `en-DE` is Word's editing language (English UI, German
  region), not the language of the content. `rule_semantics` kept every catalog `/Lang` (`lang.keep_existing`) and
  only warned (`enrich.lang_conflict`, lingua `de`, confidence 1.0), so the output was read with English
  pronunciation (L-SEM-15).
* **Decision.** The catalog `/Lang` stays the default, but is replaced by the detected language when all hold
  (`langdetect.overrides_catalog`):
  - the detected primary language differs from the catalog's primary subtag (`en-DE` vs `de`; `de` vs `de-DE` keeps
    the catalog value with its region);
  - the detector is lingua (the stop-word confidence is not comparable) and its confidence is ≥ 0.9
    (`catalog_lang_min_conf`);
  - the running text (P, LBody, TD; at most 20,000 characters) has ≥ 50 words (`catalog_lang_min_words`).

  Decision `lang.catalog_corrected` (with the old value), issue `enrich.lang_catalog_corrected` (INFO, UND-01). The
  detected tag has no region (`de`). `prompt_language` (image-first VLM prompt, D29) applies the same rule, so the VLM
  is asked for the same language. Switch: `correct_catalog_lang`.
* **Thresholds.** 0.9 is the confidence already used for element `/Lang` (`element_lang_min_conf_lingua`). 50 words:
  Beispiel-Dokument has 115 words of running text, so 100 would have been just above it; 50 keeps the rule for
  one-page documents. Neither value was optimised; mixed documents are protected by the confidence (lingua gives
  < 0.9 when two languages share the text). Not evaluated beyond the Test Files.
* **Results.** Dry run over the stored IRs of the 14 Test Files: only Beispiel-Dokument changes (`en-DE` → `de`);
  the other catalog values (`de-DE` ×3, `de` ×2, `en-US`) agree with the text. End to end (`auto` → `preserve`,
  run-39f5c63b4b88): catalog `/Lang de`, XMP `dc:language de`.
* **Limits.** An author's deliberately chosen `/Lang` for a document in another language with ≥ 50 words is
  overridden as well; the Word marked-content `/Lang` (`de-DE`) is not used to keep the region.

## D38 Consistent heading levels and grounded bookmarks (2026-11-14)

* **Context.** gesamt_mit_db2516.pdf (a merged Prüfungsordnung, 21 pages) kept Acrobat's outline from merging files:
  "Inhalt16", "Gesamt", "Unterschriftsfassung PO Zert Sustainability PM 2025", "2025-03-05-Digitalisierungsleitlinie".
  The writer generated bookmarks only for documents without an outline, so there was no navigation by paragraph.
  A bookmark tree from the headings would not have helped either: § 1 was H2, § 2 H3 and § 3-§ 17 H4, although all
  are set alike (11.04 pt bold). Cause: `normalize_heading_levels` (and the same rule in `rule_based`) limited every
  heading to "previous level + 1", which turns a run H1, H4, H4, H4 into a staircase H1, H2, H3, H4. Old outputs
  show it as piles of H6 (Erstsemester 67, gesamt_mit_db2522 22). The old rule also mapped every heading with a
  larger style than the first heading to H1 (wissen: 36 × H1).
* **Decision 1, levels (reverted on 2026-11-14, see below).** `tree_ops.consistent_levels`: a stack of (input level, output level); a heading closes all
  open headings of the same or deeper input level and gets the level below the one still open (1 at the top). No
  level is skipped, equal input levels stay siblings, and the order of styles is kept. Used by `rule_based` and
  `normalize_heading_levels` (`llm_refine`, region adapters); `ua_fixups._fix_headings` already worked this way.
* **Decision 2, outline.** An existing outline is kept if at least 50 % of its resolvable items are grounded: ≥ 60 %
  of the title words occur on the target page or a neighbouring page (named destinations resolved). Otherwise it is
  replaced by the heading outline (Decision `writer.outline_replaced` with the old titles, issue
  `write.outline_replaced`). Titles that are worded differently from the heading but describe the page (GPT.pdf
  "Text structure and lists" for "01 / Text structure, headings & lists") remain grounded.
* **Why not "titles not in the text".** An exact-match rule would have replaced GPT.pdf's author outline (3 of 12
  titles verbatim in the text) by its 64 noisy headings; token overlap on the target page keeps it (11/12).
* **Results** (`tests/Technology Testing/benchmark/results/d38_levels_outline.json`, baseline, 2026-11-14, against the
  latest stored baseline run of each file).
  - Outline grounding: kept 25/25 (Abschlussbericht), 11/11, 7/7, 11/12 (GPT), 35/35 (Erstsemester), 15/17
    (gesamtmitdb2632); replaced 1/4 (gesamt_mit_db2516), 2/6 (db2522), 0/2 (db2518), 1/3 (wissen).
  - gesamt_mit_db2516: 25 bookmarks, § 1-§ 17 and "Inkrafttreten…" as siblings.
  - Heading counts equal in all 14 files; levels changed in 8 (e.g. Abschlussbericht WP1-WP6 now all H4 instead of
    H4, H5, H5, …; H6 no longer used as overflow).
  - pdfeval technical score T and every deterministic rule unchanged in all 8 changed documents (no GenAI,
    `--no-verapdf`): the deterministic rules check only for skipped levels and the presence of bookmarks
    (L-EVAL-16). Semantic heading evaluation not run.
* **Limits.** Brochures with many styles now get deeper trees (wissen: H4 52 ×); whether that matches the visual
  hierarchy better than the former flattening is not evaluated. Multi-line titles split into several headings and
  TOC captions detected as headings remain in the outline (L-SEM-21). The thresholds 0.6 and 0.5 sit in the gap
  between 33 % and 83 % observed on the Test Files; they were not optimised.
* **Revert of Decision 1 (2026-11-14, author's decision).** The baseline A/B did not cover `hybrid`. There the
  staircase had an effect nobody had designed: the implausible levels made `llm_refine` correct table header cells
  that `rule_based` had taken for headings. With consistent levels the LLM left them as H3/H4, and `genai_tables`
  rejected tables whose text belongs to headings. GPT.pdf `auto` → hybrid: role changes 21 → 0, tables 7 → 3,
  pdfeval T 0.941 → 0.935 (was L-SEM-22, now R-25). The author asked to undo the change that caused it; `consistent_levels` was
  removed and the former rule ("at most previous + 1") restored in `rule_based` and `normalize_heading_levels`.
  After the revert GPT.pdf `auto` (run-1d964ff08ff6) again has 21 role changes, 6 accepted tables and the same 7
  tables, 51 headings and role counts as the batch of 2026-11-13. The staircase is back (L-SEM-23). Decision 2
  (outline grounding) stays: it does not touch the structure tree.

## D39 Bookmark titles from the heading's spans (2026-11-14)

* **Context.** The author's review of bookmarks across document types: simple and numbered documents mostly correct;
  merged official documents with technical names (D38); graphic brochures with garbled word order; multi-column
  newspapers with mixed titles and wrong hierarchy. The writer used the heading's text as the bookmark title. In
  wissen_leben and lehrreich that text was garbled although every glyph was right:
  - tilted or tightly set two-line titles whose lines overlap vertically are sorted by x, so the lines interleave
    (lehrreich p. 5 "Neue auf alte Antworten Fragen", ops 488 and 496 keep "Neue Antworten" / "auf alte Fragen");
  - text printed twice on the same spot (wissen p. 1 "FACH FACH BE BE R R …", ops 816 and 823 with equal boxes);
  - smaller text grouped into a heading (lehrreich p. 4: a 14 pt line inside a 36 pt title; wissen p. 2: a 10 pt body
    line inside a 19 pt pull quote);
  - letter-spaced capitals ("K U R Z N A C H R I C H T E N"), drop caps ("W" + "as …") and line-end hyphenation
    ("Über-" / "setzung?").
* **Decision.** `adapters/writer/outline_titles.bookmark_title` builds the title from the heading's spans: remove
  duplicates (same text, every edge within 0.6 pt); drop spans below 0.75 × the dominant size (the largest size
  with ≥ 25 % of the characters); use the content-stream order only when the given order interleaves text-showing
  operators; group spans into visual lines (same baseline, a span that continues right after the previous one, or a
  drop cap); join letter-spaced lines (≥ 4 spans, ≥ 60 % of them 1-2 letters; a word gap is > 1.6 × the median gap),
  drop caps, line-end hyphenation and a standalone opening quote. Otherwise spacing follows `space_after` and the
  0.12 em gap rule of the layout stage. The writer records `writer.bookmark_titles` with examples.
* **Why only the bookmark.** The same order is in the heading's content, so a screen reader reads it as garbled as the
  old bookmark (L-SEM-24). Changing the structure would touch every later stage; the level change of D38 showed
  that such a change can remove an LLM correction elsewhere (R-25). The bookmark is built after the structure is
  final, so this change cannot affect the tree, tables, pdfeval or veraPDF.
* **Why no GenAI.** Every defect above is decidable from positions, sizes and the content-stream order; a model would
  add cost and variance without information the PDF does not already contain. GenAI could help to choose which
  headings become bookmarks and their hierarchy (not done, no ground truth for evaluation).
* **Results** (`tests/Technology Testing/benchmark/results/d39_bookmark_titles.json`, 2026-11-14; stored final IRs of
  the last `auto` batch, 14 Test Files, 586 heading bookmarks; reference: PDFium text of the target page of the
  original, independent of pdfminer):
  - word order found (whitespace ignored): 542 → 566; exact with spaces: 517 → 561; no title found before and not
    after; lehrreich 112 → 123 (exact 111 → 122), wissen 103 → 113 (95 → 111), Erstsemester 96 → 98, GPT 55 → 56;
    the exact metric also confirms the spacing changes in the Abschlussbericht (17 → 27) and Beispiel-Dokument (9 → 12);
  - titles found neither before nor after were read one by one: all improved (e.g. "Was setzung? ist die älteste
    erhaltene Über-" → "Was ist die älteste erhaltene Übersetzung?");
  - end to end (`baseline`): structure tree identical with and without D39 on wissen_leben (117 bookmarks, 24 titles
    changed) and the Abschlussbericht (author outline kept).
* **Limits.** Cover titles assembled from scattered labels stay poor ("wissen leben DIE ZEITUNG DER UNIVERSITÄT
  MÜNSTE"; lehrreich cover, L-SEM-20). Which headings become bookmarks and their hierarchy are unchanged (fact boxes
  such as "866 Studierende*" stay bookmarks; staircase levels, L-SEM-23). The thresholds come from the observed cases
  and were not optimised.

## D40 pdfeval after every run instead of an internal GenAI judge (2026-11-14)

* **Context.** pdfa11y had an optional internal GenAI judge (`genai_semantic_eval`, roles `evaluator_llm` /
  `evaluator_vlm`, 6 criteria on a 0–3 scale, prompt `eval-1.0`), next to pdfeval with 35 semantic rules on a 0–4
  rubric each. The reason for the two scales is undocumented; the two judges were built separately. The internal judge
  was never run: none of the 1,020 runs in the local database enabled it, and no `evaluator_vlm` model was configured.
  The author found two scales confusing and wanted an evaluation after every run, but without the semantic part.
* **Decision.** After every run `execute_run` starts pdfeval (`pdfeval evaluate <output> --original <input>`) as an
  external program, like veraPDF, without `--provider`; every `PDFEVAL_*` variable that could select a provider is
  removed from its environment and its working directory is the report folder, so no project `.env` is read. The
  summary (T, statuses, integrity, failing requirements) goes into `metrics.pdfeval`, the reports into the artifacts
  `pdfeval_report` and `pdfeval_report_html`. The internal judge, its prompt, its option `semantic_eval` (CLI, API),
  the evaluator roles and the 0–3 metrics (`semantic_mean_score_0_3`, `semantic_score`) are removed.
* **Why pdfeval and not a 0–4 internal judge.** The same scale with different criteria would still not be comparable,
  two rule sets would drift apart, and the internal judge used the remediation model by default. pdfeval is
  independent by construction (ADR-0001) and gives the figures the thesis uses.
* **Why only the deterministic part.** The semantic part costs credits (median 0.046 per document in the benchmark,
  about 2.7 × the `hybrid` remediation) from the budget shared on the VM; author's decision.
* **Costs.** Run time: pdfeval took 21 s on GPT.pdf and 117 s on wissen_leben (local, 2026-11-14), mostly veraPDF,
  which pdfeval runs again with its own profile mapping.
* **Safety.** A missing installation, a timeout (`PDFA11Y_PDFEVAL_TIMEOUT_S`, 900 s) or an error is recorded as
  `ran: false` and never fails the run. Off with `PDFA11Y_PDFEVAL=off` or the run option `pdfeval: false`.

## D41 Local container with the same Ubuntu toolchain as the VM (2026-11-14)

* **Context.** The author wants two ways to the API: the shared API on the university VM, and running the project
  locally. Contributors use Windows, macOS and Linux; tool installation, paths and tool behaviour differ (veraPDF,
  Tesseract languages, Java, the Paddle/OpenCV system libraries, and oneDNN on x86, R-24). The existing `Dockerfile`
  (2026-11-03, python:3.12-slim, no German Tesseract, no libgl1, no pdfeval, unfinished veraPDF download) had never
  been built (L-OPS-05).
* **Decision.** A new image on `ubuntu:24.04` with the VM's toolchain: Python 3.12 from Ubuntu, OpenJDK 21, veraPDF
  1.30.3 installed unattended (CLI pack only) after checking its GPG signature against the published fingerprint,
  Tesseract 5 (deu, eng), uv 0.13.7, libgl1/libglib/libgomp. Python dependencies in project virtual environments
  (`.venv`, `pdfeval/.venv`) from the lock files (`uv sync --frozen --no-dev`), so D40 works in the container.
  Unprivileged user, data, caches and models in the volume `/data`. `docker-compose.yml`: one service with the
  embedded worker, port bound to `127.0.0.1:8000`, `PDFA11Y_API_AUTH=off` (local only), `.env` optional and never
  copied into the image (allowlist `.dockerignore`), GenAI off unless the user sets their own key and consent.
  Windows: WSL 2 with Ubuntu and Docker (Desktop with WSL integration or Engine inside Ubuntu); `.gitattributes`
  keeps LF line endings for scripts and deployment files.
* **Why Ubuntu and not python:3.12-slim.** The VM runs Ubuntu 24.04; the same distribution gives the same package
  versions of Tesseract, Java and the system libraries, so results in the container can be compared with the VM.
* **Not done.** No dev container definition for editors; the separate `worker` service of the old compose file was
  dropped (own AI keys need the embedded worker, L-OPS-07).
* **Platform `linux/amd64`.** The first build on the Apple-Silicon Mac produced a `linux/arm64` image in which
  PaddleOCR and `formula_recognition` failed: PaddlePaddle 3.3.1 publishes wheels only for `manylinux1_x86_64`,
  `macosx_11_0_arm64` and `win_amd64` (uv: "no wheels with a matching platform tag (e.g. `manylinux_2_39_aarch64`)").
  `docker-compose.yml` therefore pins `platform: linux/amd64`: native on Windows/WSL and Linux PCs, emulated on Apple
  Silicon, and the same architecture as the VM (so the oneDNN handling of R-24 applies).
* **veraPDF.** The 1.30.3 zip contains `verapdf-install` (not `vera-install` as in the docs) and
  `verapdf-izpack-installer-1.30.3.jar`; the image runs the JAR with the XML file directly. Signature: "Good
  signature from Carl Wilson <techlead@verapdf.org>", primary key fingerprint 13DD … 7FE7.
* **Check** (2026-11-14, macOS 26 arm64, Docker Desktop 4.93.0, Engine 29.8.1, 8 GB for the Docker VM, amd64
  emulated; image `pdfa11y:local`, build 218 s):
  - capabilities: veraPDF 1.30.3, Tesseract 5.3.4 (deu, eng, osd), OpenJDK 21.0.13, Python 3.12.3, uv 0.13.7, pdfeval
    and PaddleOCR available; user `pdfa11y` (uid 10001);
  - GPT.pdf `auto` over the local API (run-e2881c26846d, uniGPT gemma-4-31B-it from the user's `.env`, one run):
    hybrid; PaddleOCR 23 words; `llm_refine` 21 role changes; `genai_tables` 6 accepted; formulas 7 boxes / 6
    formulas; veraPDF ua1 compliant; pdfeval T 0.9409, integrity passed — the same stage results as the local run
    (run-1d964ff08ff6) and the VM (run-61293dfda1fb); 494 s pipeline time (`duration_s`, without the pdfeval hook,
    which took another 45 s) including the first download of the Paddle environment and models under emulation
    (local native run 222 s, before D40);
  - second run with the Paddle environment and models already in the volume (run-079d0b857871, same configuration,
    no stage cache hits): the same stage results and pdfeval T 0.9409; pipeline 419 s, pdfeval hook 56 s, 479 s from
    start to finish. Emulation slows the CPU-bound stages: `paddleocr` 127 s (native 55 s), `formula_recognition`
    147 s (native 48 s), pdfeval 56 s (native about 21 s, L-OPS-11). The GenAI stages take as long as natively
    (`llm_refine` 39 s, `genai_tables` 50 s). The first download therefore cost about 75 s;
  - CLI `pdfa11y batch /work/in -p baseline` via `docker compose run` (gesamtmitdb2518): output in `work/out`, owned by
    the host user; pdfeval T 0.9385 and 2 veraPDF failures as in the local CLI run.
* **Not tested.** Windows with WSL 2 and Linux hosts (no such machine available), i.e. the container without
  emulation.

## D42 The validation step reuses the conformance gate's veraPDF run (2026-11-15)

* **Context.** A runtime analysis of 361 stored runs (since 2026-11-09) proposed several efficiency changes; this
  is the first and the only one without any effect on results. `conformance_gate` validates a candidate copy with
  `pdfuaid:part`; if veraPDF reports no failure, the candidate is moved to the output path. The `verapdf` step of
  `validate` then validated the same bytes a second time (median 1.67 s per run).
* **Decision.** The gate stores its run (SHA-256 of the candidate, run, failure limit 20) in the run's shared state.
  `verapdf` reuses it only if `reuse_gate_run` is on (default), the failure limit, the veraPDF version and the
  resolved profile are the same and the SHA-256 of the file it would validate equals the gate's. The raw report gets
  the output path in `itemDetails.name`; the method metadata gets `reused_from`, the stage summary "(gate run
  reused)". In every other case (candidate rejected, no gate in the pipeline, rerun from a later stage, stage cache
  hit, other profile such as `wt1a`) veraPDF runs as before.
* **Check** (2026-11-15, macOS arm64, no AI; 14 Test Files with `baseline` and `preserve`, CLI `process --no-cache`;
  before = commit da527d2, after = with D42; `tests/Technology Testing/benchmark/results/e5_verapdf_reuse.json`):
  - outcomes: 17 completed runs, 0 differences in stage statuses and summaries, veraPDF compliance, failed rules
    and check counts, internal requirement statuses, pdfeval T and all D-rule statuses and instance counts; the same
    11 `preserve` refusals;
  - equivalence: in 8 of 17 runs the gate's run was reused; for all 8 a fresh veraPDF run on the same output gave
    the same compliance, rule set, passed and failed check counts and file size (only timing, the order of rule
    summaries and the path differ);
  - time: `verapdf` step 25.1 s → 14.6 s over the 17 runs (about 1.3 s per reused run). The output PDFs are not
    byte-identical between any two runs (timestamps and document ID), so they were compared by their results.
* **Limits.** The saving is small and occurs only for compliant outputs. The wall times of the before set are not
  comparable because the Mac slept during it; `duration_s` uses a monotonic clock and is.

## D43 Parallel GenAI requests for alternative text (2026-11-15)

* **Context.** No GenAI call ran in parallel. In 361 stored runs `genai_alt_text` took 19 % of the total time
  (up to 268 s per document), one request per figure, each answered in about 2.4 s by gemma-4-31B-it on uniGPT.
* **Decision.** `genai_alt_text` first builds all requests in document order (render, crop, caption, surrounding
  text), then sends them through `adapters/ai/parallel.py::call_all` with at most `PDFA11Y_AI_CONCURRENCY` calls at
  a time (default 2, 1 = sequential as before) and applies the answers in document order. After a budget stop or an
  unavailable provider, requests not yet started are not sent. The default 2 keeps the API (2 workers) within the 4
  parallel requests uniGPT allows per key (ADR-0007 of pdfeval).
* **Behaviour change.** The surrounding text of a figure now comes from the structure before this step. Before, a
  figure classified as decorative could shift the two-block context window of a neighbouring figure that followed
  it. In the check below all 127 requests were byte-identical between the two variants.
* **Check** (2026-11-15; `pdfa11y rerun --from-stage structure` of three stored `auto`→hybrid runs, so that both
  variants start from the same structure IR; concurrency 1 vs 2; gemma-4-31B-it via uniGPT; one run each;
  `tests/Technology Testing/benchmark/results/e2_parallel_alt_text.json`):

  | Document | Figures sent | `genai_alt_text` (1 → 2) | Identical requests | Identical Figure/Artifact elements | pdfeval T |
  |---|---|---|---|---|---|
  | wissen_leben_10_2026 | 55 | 139.4 → 97.7 s | yes | 227 / 227 | 0.9817 / 0.9817 |
  | lehrreich_deutsch_web | 47 | 149.7 → 88.9 s | yes | 5209 / 5210 | 0.9638 / 0.9638 |
  | Informationen für Erstsemester | 25 | 62.7 → 36.5 s | yes | 179 / 179 | 0.9614 / 0.9614 |

  In total 351.8 → 223.1 s (−37 %). The one differing element (lehrreich e1030) differs in two words ("Bereich der
  Planung" / "Bereich des Plans") with identical request hashes, i.e. a variation of the model service. The latency
  per call rose with two parallel requests (median 2.43 → 2.82 s on wissen_leben), so uniGPT serves them only partly
  in parallel; a factor of 2 is not reached.
* **Not adopted.** Running the two readings of `genai_long_description` in parallel: 112.3 → 111.8 s on the same
  documents, because almost every candidate needs only the classification call. The change was reverted.
* **Not tested.** Concurrency above 2, and the effect on the API with two workers running hybrid jobs at the same time.
  Budget caps can be exceeded by at most `concurrency − 1` calls (requests already in flight).

## D44 Multi-line titles and false list items in the rule-based structure (2026-11-16)

* **Context.** The semantic evaluation of the author's batch of all 14 Test Files (pdfeval with DeepSeek-V4-Flash, one
  run) showed PER-07, PER-08, PER-10 and PER-11 as the most frequent failing core requirements. Two causes in
  `rule_based.segment` were found:
  1. a block ended when the gap to the next line exceeded 0.45 × font size; titles set with wider leading were split
     into several headings ("> Willkommen an der" / "Universität Münster", 20 pt, gap 0.65; "Geschäftsordnung der
     Findungskommission / der Universität Münster / vom 10. April 2025", bold 11 pt, gap 0.92);
  2. every line that started like a list item began a new block, and every such block became a list item, so wrapped
     lines such as "… jährt sich in diesem Jahr zum" / "200. Mal. Am 18. November …" became one-item lists.
* **Decision.**
  - `_max_line_gap`: display lines (both bold, or both ≥ 1.25 × body size) of the same size continue the block up to
    1.0 × font size; a line that starts a numbered heading ("§ 2", "2. …") or ends with ":" (an info-box label) does not.
  - `_wrapped_marker_line`: a line with a marker continues a paragraph when the block so far is not a list item, its
    last line is full (within 12 % of the column width), does not end a sentence or with ":", and the new line starts at
    the paragraph's left edge.
  - `_isolated_enumerations`: an item marked with a number, letter, roman numeral, dash or asterisk needs a second item
    of the same kind at the same indent on the page, or the previous/next number or letter on the page or a neighbouring
    page (a list continued on the next page); otherwise it is text. Bullet glyphs keep single-item lists.
* **Check (no AI).** Old and new segmentation in one process on 14 Test Files and 13 fixtures: titles — 3 files changed,
  all corrections (Erstsemester cover title one H1; db2516 "§ 18" joined to its heading; db2522 three-line title and
  ten "§ n" + heading pairs joined); a first version also joined "14 Professuren" / "Besonderheit:" in lehrreich, which
  led to the ":" rule. Lists — 7 files changed: wrapped lines back into their paragraphs (PerEpi, Erstsemester, db2516,
  db2522 — two of them had been H5 headings —, wissen_leben), isolated items as text ("23. Juni 2026", footnotes
  "* …"); a first version turned "4." of the list continued on GPT.pdf p. 3 into text, which led to the number-sequence
  rule.
* **Check (with AI, one run each).** Author's batch before vs a new batch after, both evaluated with pdfeval catalogue
  1.5.0: mean Q 0.879 → 0.891, mean S 0.783 → 0.807, mean T unchanged (0.975); core requirements not met PER-07 5 → 3,
  PER-08 5 → 3, PER-11 2 → 1, PER-09 2 → 1, PER-10 2 → 3; largest gains Erstsemester (Q 0.849 → 0.904), db2522
  (0.855 → 0.903), lehrreich (0.842 → 0.890), wissen_leben (0.841 → 0.878). The evaluation sample depends on the file
  hash, which changes with each remediation run: preserve-route files not touched by the change moved by up to 0.02 in
  Q; the drop of db2516 (PER-07, PER-10) comes from identical data judged differently and from other sampled pages.
* **Not solved.** Titles whose lines have different font sizes (db2516 "Prüfungsordnung" / "der Universität Münster …"
  / "vom 26. Februar 2025"); heading staircase (L-SEM-23); generic document titles (OPE-04).

## D45 Run time: parallel structure calls, formula search on candidate pages (2026-11-16)

* **Context.** A GPT.pdf run on the university VM took 333 s. The author asked where the time goes and to shorten it
  without making results worse. Measured on the VM (development log 2026-11-16): PaddleOCR 90 s for one scanned page
  (start and model load 4 s), `formula_recognition` 99 s (of which 5 s VLM; PP-DocLayout over all 13 pages and
  PP-FormulaNet the rest), `genai_tables` 45 s for 10 sequential calls, `llm_refine` 35 s for 2 calls, one of them
  repeated because of the answer format.
* **Decision (adopted).**
  1. `llm_refine` and `genai_tables` build all requests first and send them through `call_all` with up to
     `PDFA11Y_AI_CONCURRENCY` calls at a time (as D43); answers are applied in chunk/page order. A refine request
     depends only on the rule result of its own chunk, a table request only on the page's text and image, which
     earlier answers do not change.
  2. `formula_recognition` runs PP-DocLayout only on pages with a Figure, a math font or a non-ASCII math character
     (`formula_candidate_pages`, parameter `candidate_pages_only`, default on); `paddle_runner.py layout` takes an
     optional page list.
  3. The gateway ledger sums latency, tokens and cost of both attempts when a corrective second request is sent
     (before, the first attempt was missing from the ledger and the budget).
* **Checks (adopted parts).**
  - Unit tests: with scripted gateways the IR is identical sequentially and in parallel (alt text, tables including
    revised tables, refine with different page orders per chunk); reversing the application order makes the table
    and refine tests fail (mutation check).
  - Formulas without AI (`recognizer: pp_formulanet`) on the stored IRs of 12 documents, all pages vs candidate
    pages: identical formulas in all (GPT.pdf 6, arXiv:1706.03762 25, ten Test Files 0); stage time on the Mac e.g.
    PerEpi 60.3 → 7.9 s, db2516 28.2 → 4.2 s, GPT.pdf 34.8 → 22.5 s; unchanged where every page has an image
    (wissen_leben, lehrreich).
  - With AI (`pdfa11y rerun --from-stage layout`, `PDFA11Y_AI_CONCURRENCY` 1 vs 2, gemma-4-31B-it via uniGPT, one run
    each, `e3_parallel_structure_tables.json`): all 45 refine/table requests byte-identical between the variants.

    | Document | `llm_refine` (1 → 2) | `genai_tables` (1 → 2) | stages after layout (1 → 2) |
    |---|---|---|---|
    | GPT.pdf | 56.6 → 48.3 s | 48.9 → 30.3 s | 147.1 → 117.1 s |
    | wissen_leben_10_2026 | 196.0 → 116.2 s | 42.5 → 48.5 s | 453.4 → 327.4 s |
    | lehrreich_deutsch_web | 211.8 → 118.7 s | 82.6 → 61.0 s | 556.5 → 382.3 s |

    Role counts after the table step are equal except one heading in lehrreich (H4 vs H5) with identical request
    hashes, i.e. a variation of the model service. The GPT.pdf reruns ended in the writer in both variants (L-OPS-16, resolved the same day as R-29).
* **Not adopted.**
  - *Accepting the first refine answer.* gemma-4 returns `blocks`/`page_orders` as objects in about half of the calls
    (L-OPS-15). A lossless conversion of the first answer was implemented and replayed against the stored answers of
    GPT.pdf: the first answer differs in content from the corrected second one and would have tagged
    "H1-looking section title" as H2 and the following section headings one level lower. The conversion was removed.
  - *OCR at 200 dpi.* Word F1 and umlaut recall on 18 rendered pages of six Test Files were equal or slightly higher
    than at 300 dpi (umlaut words 1151 vs 1146 of 1156), and recognition on the VM halved (91.5 → 45.7 s for GPT.pdf
    p. 13). On the real scan `fixtures/eval/scanned_memo.pdf`, however, the bullets "•" were not recognised at 200 dpi
    and the three list items became paragraphs; on `fixtures/pilot/scanned.pdf` paragraphs were split differently
    (`e4_ocr_dpi.json`). OCR stays at 300 dpi.

## D46 `llm_refine` answers with corrections only: experimental, not adopted (2026-11-17)

* **Context.** The latency of a GenAI call on the university VM follows about 0.5 s + 9 s per 1,000 output tokens
  (25 calls of a GPT.pdf run, residual ≤ 0.54 s); the input size hardly matters. `llm_refine` (refine-1.0) returns
  every block with its role and the full order of every page, and about half of its answers need a corrective second
  request (L-OPS-15). The author asked whether calls could be combined or context sent once; a session does not exist
  in the OpenAI-compatible API and combining calls would serialise the output, so the shorter answer was tried instead.
* **Option.** `RefineParams.answer: changes` uses `REFINE_CHANGES_SYSTEM` (refine-1.1): only blocks whose role must
  change and only pages whose order must change; missing blocks and pages keep the rule result (as before). Default
  `full`, whose requests are byte-identical to refine-1.0.
* **Check** (2026-11-16/17; stored hybrid runs rerun from layout with structure-only pipelines that differ only in
  `answer`; gemma-4-31B-it via uniGPT; pdfeval catalogue 1.5.0 with DeepSeek-V4-Flash, `--depth quick`; one run each;
  `e5_refine_changes_only.json`):

  | Document | refine time full → changes | output tokens | second attempts | pdfeval Q full → changes |
  |---|---|---|---|---|
  | wissen_leben_10_2026 | 116.2 → 42.1 s | 18,727 → 4,212 | 4 → 0 | 0.827 → 0.824 |
  | lehrreich_deutsch_web | 119.7 → 47.9 s | 19,967 → 5,387 | 4 → 0 | 0.829 → 0.806 |
  | Informationen für Erstsemester | 103.2 → 27.8 s | 14,905 → 2,808 | 3 → 0 | 0.841 → 0.867 |
  | gesamt_mit_db2522 | 50.0 → 17.0 s | 4,964 → 1,326 | 1 → 0 | 0.867 → 0.820 |
  | gesamtmitdb2632 | 33.0 → 8.5 s | 3,690 → 458 | 0 → 0 | 0.812 → 0.819 |

  Mean Q 0.835 → 0.827, S 0.758 → 0.744, T 0.912 → 0.910. The number of accepted role changes differs strongly
  (Erstsemester 5 → 37, wissen_leben 77 → 46). GPT.pdf could not be compared: its stored snapshots predate R-29.
* **Decision.** Not adopted as the default: the run time falls by 60–80 % in this step, but the quality is not shown to
  be equal (two documents lower by more than the per-file sampling noise of about ±0.02, two higher). A decision would
  need repeated runs (`--depth deep`, only on request) or more documents. Status: experimental.

## D47 Default OCR: RapidOCR with the PP-OCRv6 medium models (2026-11-17)

* **Context.** On the university VM, PaddleOCR (PP-OCRv6 medium, Paddle 3.3.1 without oneDNN because of R-24) took
  92–112 s for the one scanned page of GPT.pdf and 430–473 s per 4-page scan, with up to 7.1 GB RSS. The author asked
  for a faster OCR that is at least as effective, for the VM.
* **Options measured** (E8, OCR only, Mac and VM, one run each): PaddleOCR model sizes (PP-OCRv6 medium/small/tiny,
  PP-OCRv5 mobile, reduced detection size), RapidOCR 3.10.0 on ONNX Runtime 1.31.0 (same model families), Tesseract
  deu+eng (serial and 4 pages in parallel), EasyOCR 1.7.2 (VM: F1 0.993/0.990, 87 s per scan, 4.7 GB). Word F1 against the digital originals on four rendered
  scans; time of a fresh process including model load.
* **Pipeline check** (Mac, no AI; pipelines `paddleocr` and `rapidocr`, identical except `text_recovery`; 4 scans,
  GPT.pdf, `fixtures/pilot/scanned.pdf`, `fixtures/eval/scanned_memo.pdf`; structure compared with
  `score_reference.py` against the rule-based structure of the digital originals; deterministic pdfeval):
  * RapidOCR with the PP-OCRv5 mobile detector split lines (60 instead of 23 boxes on GPT.pdf p. 13; 240 instead of
    132 on a scan) and lost headings and a list downstream (mean reference score 0.723 against 0.788). Rejected.
  * With the PP-OCRv6 models the line boxes match PaddleOCR (23, 37, 18, 96/97, 131/132). PP-OCRv6 medium: success,
    veraPDF and pdfeval T equal on all 7 inputs (T +0.001 on two); reference score one loss (db2518 clean 0.849 →
    0.805, headings), two wins (memo 0.942 → 0.952, Plagiate noisy 0.716 → 0.726), three ties; mean 0.787 against
    0.788. OCR time on the Mac 46–68 s instead of 219–248 s per scan, 10–13 s instead of 52–58 s per single page.
  * PP-OCRv6 tiny: three losses (mean 0.761). Copying PaddleOCR's detection thresholds into RapidOCR did not help
    (mean 0.782 medium, 0.746 tiny).
  * The structure built on OCR text is sensitive to small differences in box geometry: the same PaddleOCR model gives
    0.849 on the clean and 0.804 on the noisy scan of the same document. The one loss is of that order.
* **Decision.** `baseline`, `hybrid` and `auto` use `rapidocr` with `model_size: medium`; fallbacks `paddleocr`,
  `tesseract_ocr`, `none`. Under the comparison rule of the benchmark protocol RapidOCR wins 6 of 7 inputs (2 by the
  reference score, 4 ties decided by runtime) and loses 1. New pipeline `rapidocr` for direct comparisons.
* **Consequences.** OCR on the VM about 7 times faster (63 s instead of 453 s per 4-page scan, 15 s instead of 96 s
  for GPT.pdf p. 13) and about half the memory, with the same models. RapidOCR checks the downloaded model files
  against SHA-256 values pinned in its release; models are cached in `var/models/rapidocr`. Paddle stays installed for
  the fallback, PP-DocLayout and PP-FormulaNet. Deployed on the university VM on 2026-11-17 with the author's
  confirmation (backup `/opt/pdfa11y/backup/app-src-before-D47-2026-11-17.tgz`, `/etc/pdfa11y/env.bak-2026-11-17-D47`):
  GPT.pdf with `baseline` used `rapidocr` without fallback, 17 s for the scanned page (PaddleOCR before: 92–112 s),
  23 lines as before; models 133 MB in `/var/lib/pdfa11y/models/rapidocr`.
* **Per machine** (2026-11-18, author's request): `PDFA11Y_OCR_ENGINE` puts another engine first in the default
  chains without changing the shared pipeline files; the author's Mac uses `paddleocr` (fallbacks `rapidocr`,
  `tesseract_ocr`, `none`), the VM keeps RapidOCR. `RapidOCRParams.model_size` defaults to `medium`, so RapidOCR as a
  fallback uses the measured models too.
* **Correction 2026-11-18 (box expansion).** The author's AI review of GPT.pdf from the VM (RapidOCR) found three
  defects on p. 13 that the PaddleOCR output did not have: the scanned table was missing (PER-13), its cells were tagged
  H3/H4 (PER-08), and "ß éñ" was read as "ßéñ" (PER-19). Cause: RapidOCR's box expansion (`unclip_ratio` 1.6 instead
  of PaddleOCR's 1.5) gave slightly different lines; the rules and `llm_refine` then kept table cells as headings, and
  `genai_tables` rejected the proposed table ("text belongs to ['H3', 'H4']"). With `Det.unclip_ratio` 1.5 the VM run
  of `auto` (run-955464c93cb4) has the 4x3 table, no headings in it, the space, and is veraPDF-compliant. Rule-only
  check on the VM (7 inputs): word F1 as PaddleOCR, veraPDF unchanged, mean reference score 0.784 (PaddleOCR 0.788,
  RapidOCR with 1.6: 0.787). Regression tests: `test_rapidocr_runner_settings_match_paddleocr`, opt-in
  `test_rapidocr_gpt_page13_lines` (`PDFA11Y_TEST_REAL_OCR=1`). The chain rules → `llm_refine` → table guard stays
  sensitive to small box differences (L-STR-08).
* **Limits.** 17 rendered scan pages and three single pages, no paper scans; the reference is pdfa11y's own rule
  output on the digital originals, not an independent tagging; one run each.

## P1 Remove `llm_refine` from `hybrid` (proposed, 2026-11-08)

* **Evidence.** On the holdout, `hybrid` without `llm_refine` (`fh_nollm`) reached:
  - the same quality as `fh_hybrid`: 8/8 compliant, T 0.974, Q 0.858;
  - 3 wins, 3 losses and 2 ties against `fh_hybrid`;
  - half the median runtime (44 s vs 88 s) and 37 % fewer credits.

  98 of 110 LLM order proposals were rejected as non-permutations. On dev, `llm_refine` was narrowly ahead
  (2 : 1 : 3).
* **Why not implemented.** The holdout was meant for confirmation, not selection. Adopting P1 is a new decision
  that should be documented as a protocol deviation and confirmed on a fresh corpus.

## P2 Narrow `maybe_formulas` (proposed, 2026-11-08)

* **Evidence.** The condition is true for every document with a Figure. Formula detection ran on 21 of 39 baseline
  runs, took up to 59 s and found formulas only in GPT.pdf. Median runtime of the baseline on dev rose from 8.1 s to
  33.7 s.
* **Open.** A narrower condition has not been designed or measured.

## P3 Refine R1 for defective lists or tables (proposed, 2026-11-08)

* **Evidence.** On two synthetic fixtures with usable but list-defective tags, a rebuild scored a higher T than
  `preserve` (0.979/0.985 vs 0.909/0.939). On ISCED it is the other way round in content: preserve keeps 4 tables
  that the rebuild loses.
* **Open.** Separating the cases needs a check that detects lost tables; pdfeval PER-13 does not.

## D48 Subheadings below headings larger than the first heading (2026-11-18)

* **Context.** The author noticed that GPT.pdf p. 13 had two H1 in a row in the local output ("SCANNED DOCUMENT
  PAGE", "Research note: sample observations"). All stored local runs show that the rules always produced H1 for both:
  levels are ranked by (size, bold) over the document and shifted so that the first heading is H1; every style larger
  than the first heading's was floored to H1, so their order was lost. Until 2026-11-15 `llm_refine` (gemma-4) mostly
  corrected the second one to H2; after the caption-pairing fix of 2026-11-16 changed its input, it no longer did.
  The correct level depended on an AI answer.
* **Decision.** In the level normalisation of `rule_based`, a heading whose style is larger than the first heading's
  becomes H2 if it follows such a heading directly (only headings in between) and its font is at most 0.9 × that
  heading's size. Text in between ends the run, so separate stories on a front page stay H1. Switch
  `_Analyzer.SUBHEADING_FIX`, threshold `SUBHEADING_SIZE_RATIO`.
* **Alternatives tried.** (1) Only the heading directly after a same-level heading: hit the OCR line between the two
  (GPT.pdf p. 13), not "Research note". (2) Same page instead of consecutive headings: on the wissen_leben front page
  the headline of a second story became H2 of the first (worse). (3) Without the size condition: a non-bold article
  ("die") after a bold glossary headword of the same size became H2.
* **Check.** Deterministic old/new comparison of the rule-based structure on the stored layout snapshots of 14 Test
  Files and 14 fixtures: 26 unchanged; GPT.pdf p. 13 "Research note" and the OCR line above it H1 → H2 (and a table
  header cell, later replaced by the table, H2 → H3); wissen_leben p. 6 the word-cloud word "traduzione" H1 → H2
  (a false heading before and after). One GPT.pdf `auto` run with AI (run-21fc3d62b6bb, gemma-4, local PaddleOCR):
  712 elements as in run-1da607fb4b64, only "Research note" H1 → H2; veraPDF UA-1 compliant.
* **Consequences.** The p. 13 outline no longer depends on the `llm_refine` answer. Not evaluated with pdfeval (a
  single quick run samples different items per file, E10). Not yet deployed to the university VM.

## D49 New API keys get GenAI by default (2026-11-19)

* **Context.** Until now a key needed `pdfa11y keys create --allow-ai` for GenAI. The default pipelines of a
  non-admin key (`auto`, `baseline`, `preserve`, `fix_metadata`, `evaluate`) contained no GenAI pipeline. On the
  university VM all three user keys had already been created with `--allow-ai` (checked 2026-11-19 with
  `pdfa11y keys list`).
* **Decision (author, 2026-11-19).** Every key the author issues may use GenAI without an extra option:
  - `KeyStore.create(allow_ai=True)` and the column default of `api_keys.allow_ai` are `True`;
  - `pdfa11y keys create` has `--allow-ai/--no-ai` with `--allow-ai` as the default;
  - `hybrid` is part of `DEFAULT_PIPELINES`. A key created with `--no-ai` is still refused `hybrid` by the GenAI
    check (403), and its `auto` runs keep `deny_external_ai`.
* **Consequences.**
  - Existing keys keep their stored `allow_ai` value; keys stored with an empty pipeline list now also get `hybrid`.
  - All GenAI keys share the one LiteLLM virtual key and its budget (D27). There is no per-key credit budget; one
    key can use up the period budget for all others (L-OPS-17).
  - Own AI keys (`X-AI-Key`) are allowed for every new key as well, because they need the same permission.

## D50 Formula stage: narrower candidate pages, no cross-check in hybrid (2026-11-20)

* **Context.** The author wants several users to remediate in parallel on the university VM and asked whether the
  formula stage can be made cheaper without breaking what works.
  - On the VM the formula stage took 57.8 s of an 81 s baseline run of GPT.pdf. Of this, PP-DocLayout needed 16.8 s
    for 3 candidate pages and PP-FormulaNet 31.3 s, of which 11.9 s were model loading (T9b).
  - In the latest local runs, 314 s of formula stage time were spent on documents without any formula and 168 s on
    documents with formulas. Detection ran on every page with a Figure, e.g. all 28 pages of lehrreich.
  - The VLM recognised the five equations of GPT.pdf page 6 exactly (5/5), PP-FormulaNet 3/5 (T9b). The cross-check
    in `hybrid` therefore mainly flagged PP-FormulaNet's own errors.
  - Docling CodeFormula was not an alternative: 398–465 s per page on the Mac CPU, also warm (T9b).
* **Decision.**
  1. `formula_candidate_pages` (used when `candidate_pages_only` is on, D45) takes two new parameters of
     `formula_recognition`:
     - `photo_white_min` (default 0.5): a Figure makes its page a candidate only if at least this share of its box,
       rendered at 72 dpi with pypdfium2, is near-white (all channels > 230). Formula images are dark glyphs on white;
       the five equation images of GPT.pdf had 0.87–0.91, photos far less. A Figure that cannot be rendered counts.
     - `skip_arrow_only` (default true): characters whose Unicode name contains ARROW (↑ ← →) no longer count as math
       characters for the page rule. Other math characters and math fonts still do.
     `photo_white_min: 0` and `skip_arrow_only: false` restore the D45 rule.
  2. `hybrid` sets `cross_check: false`. PP-FormulaNet runs in `hybrid` only if the VLM fails or does not answer
     for every formula (`len(vlm_out) < len(items)`), as before. `baseline` and `formulas` are unchanged
     (PP-FormulaNet is their recogniser).
  3. The candidate pages are computed once per run and passed to the detector (`ctx.shared`); adapter version 1.1.
  4. Correction the same day: a Figure drawn completely outside the visible page (document `01030000000030.pdf`,
     run-87f33163a938, x from −419 to −93 pt) made the white-share crop fail with an inverted box, so the formula
     stage failed. Such a Figure now gets the white share 1.0 (kept as a candidate, D45 rule). The same document showed
     the same crash in `genai_alt_text` (`render.crop_png`, older code): see the development log of 2026-11-20.
* **Check** (2026-11-20, author's Mac; `tests/Technology Testing/benchmark/results/e11_formula_candidates.json`):
  - *Without AI*, on the stored IR before the formula stage of 27 documents (Test Files, fixtures, arXiv:1706.03762,
    PDF 2.0 copies), PP-DocLayout + PP-FormulaNet with the D45 vs the D50 rule:
    - formulas identical in 27/27 documents;
    - detected formula boxes 89 vs 89;
    - candidate pages 114 → 67;
    - stage time 320.8 → 259.9 s; lehrreich 39.9 → 14.4 s, Erstsemester 21.9 → 9.1 s, wissen_leben 17.6 → 9.7 s.
  - *With GenAI*, on the 9 Test Files that `auto` routes to `hybrid`: `pdfa11y rerun --from-stage structure` of the
    stored runs of 2026-11-18 with two hybrid variants that differ only in the formula parameters (old: D45 rule and
    cross-check; new: D50). gemma-4-31B-it via uniGPT, one run each; pdfeval 1.5.0 with original, DeepSeek-V4-Flash,
    `--depth quick`, one run each.

    | | old | new |
    |---|---|---|
    | Role changes / LaTeX changes | – | 0 / 0 |
    | Formulas | 6 (GPT.pdf) | 6, identical |
    | `needs_review` flags | – | 2 fewer (GPT.pdf: the two PP-FormulaNet disagreements) |
    | Alt texts that differ | – | 2 (paraphrases on figures the formula stage does not touch) |
    | pdfeval T | 9 documents | identical in 9/9 |
    | mean S / mean Q | 0.8104 / 0.8894 | 0.8071 / 0.8877 |
    | formula stage, 9 documents | 152.0 s | 88.7 s (−42 %) |
    | run time, 9 documents | 749.1 s | 725.5 s |
    | AI cost | 0.0211 credits | 0.0211 credits |

  - The per-document differences in S (−0.048 to +0.033) lie in rules unrelated to formulas (headings, lists,
    reading order, OPE-06, UND-04). For gesamt_mit_db2522 the IR of both variants is identical and only the PDF bytes
    differ, yet S was 0.8616 vs 0.8289: this is the sampling of `--depth quick`, whose seed includes the file hash
    (E10, E7). The comparison therefore rests on the element-level identity; pdfeval shows no systematic change.
* **Consequences.**
  - Shorter formula stage on documents with many photos and on formula documents in `hybrid`. On the VM the
    cross-check alone took 31 s for GPT.pdf (T9b); the effect on the VM was not measured after the change.
  - In `hybrid`, a wrong VLM transcription is no longer flagged by a disagreement with PP-FormulaNet (L-SEM-07).
  - Formula images that render mostly dark or coloured (white share < 0.5), and formulas whose only non-ASCII math
    characters are arrows, are no longer searched for unless the page is a candidate for another reason (L-SEM-26).

## D51 Invisible off-page content, operator glyphs in inline formulas (2026-11-20)

* **Context.** The author checked run-87f33163a938 (`01030000000030.pdf`, one page, `auto` → `hybrid`) in PAC and
  found two "Figures" that are white blocks without alt text, paragraphs whose text makes no sense, text without
  spaces, and an equation tagged as plain text.
  - The page was cut out of a two-page spread (Producer PyPDF2). Its content stream still draws the left page
    (book page 316: running head, a paragraph, equations (7)–(9), heading "7. Modeling …") and two equation images
    at x from −421 to −90 pt, outside the media/crop box (0, 0, 510, 737). Viewers clip it; pdfa11y tagged it.
  - The invisible heading also became the document title.
  - Equation (10) was detected (confidence 0.94) but not matched: the "=" glyphs of `TeXCMMathsSymbols` have boxes
    7 pt below the detected box, so the run of words was not contiguous. In (11) and (12) the "+" glyphs (same font,
    boxes 6 pt lower, own layout line, drawn after the label) stayed in the paragraph.
  - Missing spaces (no space character in the content stream) are L-SEM-10; the wrong characters ("¼" for "=",
    "þ" for "+", "ð Þ" for parentheses) come from wrong glyph names and a wrong ToUnicode in the source (L-SEM-27).
* **Decision.**
  1. `rule_based` (`offpage_artifacts`, default true): spans and graphics whose box lies completely outside the
     visible area (crop box within the media box, 1 pt tolerance; rotated pages: whole page) become one Layout
     Artifact per page, before all other rules; issue `structure.content_outside_page` (info). Partly visible content
     is unchanged.
  2. `formula_recognition` (`inline_tolerant`, default true): after the D24 test (word centre within 1 pt of the box),
     a word also belongs to an inline formula if its horizontal centre lies in the box and it is on the same layout
     line as words already inside, or it is set in a font whose name contains "Math" or a TeX math font and overlaps
     the box vertically by at least 15 % of its height. A run that is not contiguous in content order is accepted only
     if all its words overlap the box band and the words in between lie outside the box horizontally (the label);
     the formula's words are then read left to right.
  3. Condition `maybe_formulas`: when `MATH_FONT_RE` finds no math-font characters, characters in fonts whose name
     contains "math" count as well. The router's `MATH_FONT_RE` (routing) is unchanged.
* **Check** (2026-11-20, author's Mac, no AI; `tests/Technology Testing/benchmark/results/e12_offpage_inline_formulas.json`):
  - Structure: 52 stored documents, rule off vs on: identical in 51; only `01030000000030.pdf` changes (15 elements
    fewer: the invisible heading, paragraphs, equations (7)–(9) and two Figures).
  - Formulas: 28 documents, D24 vs D51 matching: LaTeX identical in 27; GPT.pdf 6/6 formulas word for word
    identical; arXiv:1706.03762 25 formulas, one now includes its radical ("√ d k" instead of "d k" plus a stray
    "√" in the paragraph); `01030000000030.pdf` 2 → 3 formulas, "+" inside (11) and (12).
    A first variant (35 % vertical tolerance) lost a correct arXiv formula because it reached the line above; it was
    replaced by the line and font rule before adoption.
  - `maybe_formulas`: over the stored structure IRs only `01030000000030.pdf` changes (a rule counting every math
    character would also have changed one further document; not chosen).
  - End to end, `baseline`, no AI (the document is not a Test File): veraPDF UA-1 failed rules 2 → 0 (7.3 and the
    withheld identification), Figures 2 → 0, Formulas 3 with alt text, each before its label (run-64b821902822).
  - The Test Files' structure and formula elements are unchanged, so no GenAI rerun or semantic evaluation was made
    for them: identical IR gives identical output, and a semantic score would only show sampling noise (E11).
* **Consequences.**
  - The document title of such a page falls back to the file name instead of the invisible heading.
  - Content that is drawn outside the page but meant to be visible on another page of the same file is not
    affected (it lies on its own page).
  - Not solved: missing word spaces (L-SEM-10) and wrong glyph names of the source (L-SEM-27); the formula Alt
    text gives screen readers the right reading of (10)–(12).

## D52 Word spaces as ActualText, only when exact (2026-11-21)

* **Context.** L-SEM-10: many PDFs set word gaps only by moving the text position, without a space character. Readers
  that follow the characters (PAC, some screen readers) read "Asforthenormalphase". The author saw this in PAC on
  `01030000000030.pdf` (no space character in 303 text operators). The writer does not add glyphs (D2).
* **Decision.** A deterministic enrich step `word_spaces` (baseline and hybrid, after `navigation_links`) sets an
  `/ActualText` on a text block (P, H1–H6, Lbl, LBody, Caption, TD, TH, Quote, TOCI) when at least one gap between two
  runs on one line is wider than 0.12 em and has no whitespace character. The ActualText is the element's glyph text in
  the writer's order with a space at every word gap, a line change and a real space, but none inside letter-spaced runs
  ("S P E R R"). It is set only when it is guaranteed to be exactly that:
  - no structure children (Link, Formula, Span …), no existing ActualText or Alt;
  - the reading sequence (`ContentRef.seq`) follows the content stream, and no run starts left of the previous run on a
    line or changes line by less than 0.8 em downwards (`order`);
  - no gap above 3 em inside a line (`wide_gap`: table columns, margin labels), no stacked single characters
    (`vertical`: rotated labels), no private-use characters, no glyphs without Unicode, no overprinted text;
  - no LBody whose list item holds a nested list (the writer moves it into the LBody, PDF/UA 7.2-20; `ua_fixups` drops
    an ActualText there as a safety net);
  - a final check: the ActualText without whitespace equals the glyph text without whitespace.
  The layout stage records real whitespace characters on each span (`TextSpan.space_char_after`, `space_char_before`,
  IR schema 1.2.0): `space_after` is also true for a gap that split one operator's glyphs.
* **History of the check.** The first version reordered runs by their position and joined lines over wide gaps. A
  review of GPT.pdf p. 10 found "Embedded audio file and written alternative L A" (letters of a rotated margin label)
  and table cells joined into one text. Versions 1.1–1.3 added the conditions above; the pdfeval check UND-03-D3
  (ADR-0017) then found five more kinds of wrong ActualText (icon character, overprint "FACHFACH", "(cid:41)", order
  against the stream, nested list hidden), each excluded before adoption.
* **Check** (2026-11-21, `tests/Technology Testing/benchmark/results/e13_word_spaces.json`): 14 Test Files and `01030000000030.pdf`, stored baseline runs rerun from the
  text-recovery snapshot without and with `word_spaces`; no generation AI; pdfeval catalogue 1.6.0.
  - Final version 1.3: UND-03-D3 finds no mismatch in the 13 outputs with ActualText; veraPDF unchanged in 15/15;
    T unchanged except gesamt_mit_db2516 0.9384 → 0.9458 and gesamt_mit_db2522 0.8834 → 0.8910 (UND-03-D2 fail →
    pass).
  - Semantic, earlier version 1.1 (DeepSeek-V4-Flash quick, one run, 12 Test Files with changed output): mean S
    0.7514 → 0.7579, mean Q 0.8460 → 0.8499, per-document changes in both directions (sampling noise, E11). The
    final version sets fewer ActualTexts (a subset), so it was not evaluated semantically again.
* **Consequences.** Correctness before coverage: on `01030000000030.pdf` only 4 paragraphs get an ActualText and
  UND-03-D2 still fails (342 of 441 gaps uncovered), because its lists and first paragraph hold math glyphs drawn out of
  reading order. L-SEM-10 is partly mitigated.

## D53 Narrow column gutters between running text (2026-11-21)

* **Context.** `01030000000038.pdf` (author's run run-86a8cb13766f): a two-column text with a 9 pt gutter at 9.5 pt
  text (0.95 em) was read line by line across both columns ("…had laid off January 2021, 20% said…"), because XY-cut
  needs 1.2 em (`col_gap_em`; L-LAY-01).
* **Decision.** `xycut(narrow_gap_em=0.6)` (layout parameter `narrow_col_gap_em`, 0 = off): a vertical gap from 0.6 to
  1.2 em is a gutter only if both sides are >= 8 em wide and >= half the region high, hold running text (rows fill
  >= 80 % of the side's width and hold >= 4 words in the median), have >= 4 rows side by side, and no text in the
  region is larger than 1.15 em.
* **Check** (`tests/Technology Testing/benchmark/results/e14_columns_charts.json`): layout + rule_based on the stored snapshots of 52 documents, rule off vs on. The first
  version (no running-text and font-size conditions) split the title of paper.pdf ("Evaluating Structure PDFs") and the
  label/value rows of test2.pdf; both were excluded. Final: 50/52 identical; changed: `01030000000038.pdf` (columns now
  read one after the other) and Erstsemester (a word hyphenated across a column, "Einführungsveran- / staltungen",
  is now joined in its paragraph instead of starting another paragraph next to a URL margin column).
* **Consequences.** L-LAY-01 is partly mitigated (narrow gutters between running text). Blocks that already mix a
  column with a box remain (L-SEM-28).

## D54 Charts are not tables (2026-11-21)

* **Context.** On `01030000000038.pdf` pdfplumber read the gridlines and bars of two bar charts as ruled tables; the
  data labels became TH/TD with row spans up to 5 and most cells empty. pdfeval PER-13-D1/D2 passed them (formally
  regular), the semantic judge scored PER-13-S1 0/4 ("TH cells hold chart values"), and the new PER-13-D3 fails them.
* **Decision.** `rule_based` (`chart_table_filter`, default on): a pdfplumber table with >= 12 cells, >= 70 % of them
  empty and only numbers in the others (`_chart_like`) is not tagged as Table (decision `table.chart_rejected`); its
  graphics and text stay free for the figure detection.
  A vector figure that covers a rejected chart grid keeps its axis, legend and data labels even beyond
  `FIGURE_MAX_LABEL_TEXT` (150 characters); the 400-character and sentence guards still apply.
* **Check** (`tests/Technology Testing/benchmark/results/e14_columns_charts.json`): 54 documents, filter off vs on:
  identical in 53; `01030000000038.pdf`: 2 Tables → 0, both charts with their labels as Figures.
  - First version (labels of the second chart, 264 characters, left outside by the 150-character limit): the labels
    became dozens of one-number paragraphs; semantic S fell to 0.7595 (PER-10-S1 0/4, PER-09-S1 1/4). Not adopted.
  - Final version, end to end with `auto` → baseline (run-5aac15bbe4c0, pdfeval 1.7.0, DeepSeek-V4-Flash quick, one
    run, author's consent): S 0.8759 (author's original run 0.7991), PER-09-S1 4/4, PER-10-S1 4/4, PER-13-S2 4/4 ("no
    data tables"), PER-09-D3 pass; trade-off PER-20-D1 fails (labels in the Figure), T 0.9644 → 0.9494. Q stays capped
    at 0.4 by PER-19 (fonts, L-WR-14).

## D55 Footnotes in documents without tags (2026-11-21)

* **Context.** L-SEM-29: `rule_based` had no footnote rule, so footnotes became P in `baseline` and `hybrid`;
  D19 (Lbl, Link + /Ref) worked only for existing Note tags in `preserve`. Found by the author on
  `01030000000066.pdf` (run-520c2d1238bb): two footnotes at 9 pt (body 11 pt) with superscript numbers.
* **Decision.**
  - `rule_based.detect_footnotes` (`footnotes`, default on; after the tree is built): a P on one page that starts
    with a number run (`n`, `n.`, `n)`), is set at most 0.92 of the body size and has no body-size text below it
    (page numbers and other runs of up to 3 characters and artifacts ignored) is a footnote if its number is
    superscript (<= 0.8 of its text size) or exactly one superscript mark `n` (<= 0.8 of the body size, a run of its
    own) stands above it on the page. A paragraph holding several footnotes (superscript numbers at line starts) is
    split, one Note per footnote; all parts must qualify. The number becomes the Note's Lbl.
  - `navigation_links` links a recorded mark to its Note (kind `footnote`, "Footnote n (PDF page p)"); the link and
    the Note carry `ref_ids`, from which the writer sets `/Ref` in both directions (`_set_refs`).
  - `ua_fixups._fix_note_ids` gives every Note without `/ID` a unique ID in the IDTree (PDF/UA-1 7.9-1).
  - `llm_refine` (hybrid) does not send Notes to the model, so they stay Notes.
* **Check** (`tests/Technology Testing/benchmark/results/e15_footnotes.json`, 2026-11-21):
  - Structure, no AI, 55 stored documents: identical in 47; changed only by P → Note (+ Lbl): PerEpi (2 notes),
    Beispiel-Dokument and its copies ("Das ist der Inhalt der Fußnote"), arXiv:1706.03762 (2), `01030000000066.pdf`
    (2, split from one P). No numbered list or other small print became a Note.
  - End to end (baseline, no generation AI; pdfeval 1.7.0): veraPDF failed rules identical old/new (0 for the two
    short documents, PerEpi [5, 7.3], arXiv [5, 7.21.7, 7.3]); T identical; semantic (DeepSeek-V4-Flash quick, one
    run): Beispiel-Dokument S 0.8991 → 0.9254, PerEpi 0.6983 → 0.7332, `01030000000066.pdf` 0.6984 → 0.7019.
  - The first version had no Note /ID: veraPDF 7.9-1 failed twice; fixed before adoption.
* **Consequences.** Coverage is partial: PerEpi has 21 footnotes (D19) and only 2 are found in rebuild, because most
  of them do not meet the conditions; footnote marks on another page than the note are not linked. L-SEM-29 is
  partly mitigated.

## D56 Captioned figures get a VLM alternative text (2026-11-21)

* **Context.** Since D25, `auto` sent a born-digital document to `hybrid` only for figures *without* a caption or for
  formulas (R2). Documents whose figures all have captions took R4 (`baseline`), and `rule_semantics` set the caption
  as a provisional alt text (`alt_source: caption`, `needs_review`). The rationale recorded in R4 was that GenAI
  "adds nothing measurable" there. The author's run run-59c5355415fd (`01030000000066.pdf`) showed the result: the
  figure's alt text was "Figure 1. FSI Segmentation". The author judged this insufficient. pdfeval agreed: PER-01-S1
  0.5 and PER-02-S1 0.25 on this document, 0.5 / 0.375 on `01030000000038.pdf` (E16, baseline). A caption names a
  figure; it does not describe it.
* **Decision.**
  - New pipeline `figures`: exactly the `baseline` steps plus `genai_alt_text` and `genai_long_description` (both
    optional, `when: has_figures`) after `formula_recognition`. The structure stays rule-based; no `llm_refine` (D25:
    no measurable benefit). `genai_alt_text` already replaces caption-derived alt texts (`replace_caption_alt: true`).
  - New router rule R2c (after R2/R2b, before R3): figure captions ≥ 1 or large images ≥ 1, no scanned or OCR pages
    (a page scan counts as a large image), VLM available with consent, `RouterConfig.captioned_figures_genai` (default
    true) and a route `figures` in `auto.yaml`. Without a VLM the document still takes R4, as before.
* **Check** (E16, `tests/Technology Testing/benchmark/results/e16_figures_route.json`, 2026-11-21). `baseline` run,
  then `rerun --from-stage structure` with `figures` (same structure input). Generator gemma-4-31B-it via uniGPT;
  pdfeval 1.7.0, judge DeepSeek-V4-Flash, `--depth quick`, one run. Documents: Test Files `GPT.pdf` and
  `Informationen für Erstsemester.pdf`, and `01030000000038.pdf` / `01030000000066.pdf` (author's consent).
  - Structure identical except for figures the VLM classified as decorative (they became Artifacts): GPT.pdf 1 (a
    dot pattern that the text itself calls decorative), Erstsemester 1 (a building photo; see L-SEM-30).
  - veraPDF failed rules: GPT.pdf 2 → 0, Erstsemester 2 → 0 (7.3 Figure without alt, and 5 that follows from it);
    `01030000000038.pdf` 3 → 3 (font rules, L-WR-14); `01030000000066.pdf` 0 → 0.
  - pdfeval figure rules: PER-01-S1 0.5 → 1.0 on both short documents and n/a → 1.0 on Erstsemester (the baseline had
    no alt text to judge); PER-02-S1 0.25 → 1.0 (066), 0.375 → 1.0 (038), 0.875 → 1.0 (GPT), n/a → 1.0
    (Erstsemester); PER-01-D1 0.67 → 1.0 (GPT) and 0 → 1.0 (Erstsemester). T rose on GPT.pdf (0.925 → 0.950) and
    Erstsemester (0.905 → 0.956) and stayed equal on the other two.
  - S: 066 0.702 → 0.785, 038 0.876 → 0.960, GPT 0.806 → 0.818, Erstsemester 0.853 → 0.778. The non-figure semantic
    rules judged *different* items in the two variants (the quick sample is seeded with the file hash) although the
    structure was identical, so their changes are sampling noise. Erstsemester's lower S comes from such rules
    (PER-10-S1, PER-13-S2, PER-17-S1, OPE-07-S1 on other pages) and from PER-01/02-S1 entering S at all. S is
    therefore not used as the decision criterion here; the figure rules, veraPDF and T are.
  - Cost of the generation steps: 0.00012 (066, 1 call), 0.00083 (038, 8 calls), 0.00069 (GPT, 9 calls) and 0.0038
    (Erstsemester, 41 calls) uniGPT credits; AI latency 2 s, 29 s, 17 s and 101 s.
  - Router effect on stored runs: of 49 documents with a stored `auto` route, 5 would change from R4 to R2c:
    `01030000000038.pdf`, `01030000000066.pdf` and the synthetic fixtures `paper.pdf`, `report_figure.pdf`,
    `nonembedded_fonts.pdf`. The Test Files GPT.pdf and Erstsemester already took R2 and R1.
* **Consequences.** A born-digital document with captioned figures now costs VLM calls when a VLM is configured;
  without one, nothing changes. The alt-text quality is judged only by another model (PER-02, automated). The VLM's
  decorative decisions are not checked (L-SEM-30). The rationale given for R4 in D25 ("captioned figures: GenAI adds
  nothing measurable") is superseded for figures. L-SEM-01 is mitigated further.

## D57 Title from a running header or footer (2026-11-21)

* **Context.** `rule_semantics` derives the title from metadata, cover display text (D35), the first coherent H1 or the
  largest line on page 1; otherwise it uses the file name. On the author's pdfeval run of run-59c5355415fd
  (`01030000000066.pdf`), OPE-04-D2 and OPE-04-S1 failed with 0: the title was "01030000000066". The page has no
  heading; the document title exists only in the running footer ("18 Study on Plastics Use and Waste Management in
  the Food Service Industry"), which the author had marked as artifact.
* **Decision.** `rule_semantics.running_title` (param `title_from_running_text`, default on) runs only where the file
  name would be used. Candidates are Pagination Artifacts (header/footer band or author-marked artifacts in a form
  near the page edge). Per page, the glyph text is joined with word spaces at gaps; leading and trailing numbers and
  separators (page numbers) are removed. A candidate is kept if it has 4-20 words, at least 60 % letters, and is not
  a copyright line, URL, e-mail address, date or page/chapter/section label. The most frequent candidate wins if it
  appears on at least half of the pages (ties: header). Decision `title.from_running_text`, `title_source:
  layout:running-header-footer`.
* **Check** (E17, `tests/Technology Testing/benchmark/results/e17_running_title.json`, 2026-11-21).
  - Dry run on the final IRs of 68 stored documents: 5 had a file-name title; 2 change (`01030000000066.pdf`,
    `01030000000052.pdf`: "Overcoming Barriers to Filipino Women’s Political Representation"), 3 keep the file name
    (no candidate). Candidates also exist where the rule does not apply because a better title exists; one of them
    would be weak (GPT.pdf: "ACCESSIBILITY TEST FIXTURE | intentionally not tagged", metadata title used instead).
  - End to end, `baseline` vs a rerun from the same structure snapshot with the rule off: structure identical,
    veraPDF 0 failed rules in all four runs, integrity passed. pdfeval 1.7.0 (DeepSeek-V4-Flash, quick, one run): only
    OPE-04-S1 changed, 0.0 → 1.0 on both documents; S 0.702 → 0.769 (066) and 0.833 → 0.958 (052), Q 0.846 → 0.880
    and 0.917 → 0.979.
  - OPE-04-D2 (placeholder title) depends on the evaluated file's name: it compares the title with the file name, so
    it failed on the author's file `01030000000066.pdf` but not on `output.pdf` in either variant.
* **Consequences.** A header or footer that names an organisation, a series or a journal with 4-20 words would also
  become the title of a document without headings. This is accepted because the rule only replaces the file name;
  it is a heuristic (`needs_review` is not set). 

## D58 Single running line as Pagination; running-text title from three words (2026-11-21)

* **Context.** The author's pdfeval run on `01030000000100.pdf` (hybrid, run-c672122c314e; one page, a book excerpt
  with two bar charts) failed OPE-04 with the file name as title. D57 did not apply: the footer
  "BEHAVIORAL ECONOMICS PRACTICUM 213" was tagged as P, because the band rule marks a line only if it repeats on
  ≥ 2 pages or is a bare page number, and its text has three words (D57 required four).
* **Decision.**
  - `rule_based._running_line` (param `running_line_artifacts`, default on): a line in the top/bottom band
    (`margin_ratio`) is a `Pagination` artifact even on one page if it is "running title + page number". Required:
    a page number of 1-4 digits at the start or end, without a leading zero and not a year (19xx/20xx); 1-12 further
    words, ≥ 60 % letters, no sentence-final punctuation; at most two lines in that band of the page; font size at
    most 1.05 × body size; a vertical gap to the nearest body line of at least one line height. Reason
    "running title with page number in … band".
  - `running_title` (D57) accepts candidates from three words (`min_words` 4 → 3).
* **Check** (E19, `tests/Technology Testing/benchmark/results/e19_running_line_per19.json`, 2026-11-21).
  - Dry run, `rule_based` (tables off) on the newest layout snapshot of 56 stored documents, rule off/on, no AI. The
    first version also took four ISCED code rows ("0521 Environmental sciences", `isced_2013…`) as running lines;
    the leading-zero and two-lines-per-band conditions were added before adoption. Final version: three documents
    change. `01030000000100.pdf` (footer → Pagination, title "BEHAVIORAL ECONOMICS PRACTICUM"),
    `01030000000066.pdf` (footer already an artifact through the form-XObject rule; now claimed by this rule, same
    title), Erstsemester (10 spread headers such as "4 / Inhalt" and "Grußwort des Rektors / 7" become Pagination;
    no title change).
  - End to end, `baseline` (no AI) on `01030000000100.pdf` (run-877a4a76e292) vs a rerun from the layout snapshot
    with the rule off (run-f3867e001050); pdfeval 1.9.0, DeepSeek-V4-Flash, quick, one run, with original: only
    OPE-04 changed (OPE-04-D2 fail → pass, OPE-04-S1 0 → 0.75); T 0.927 → 0.945, S 0.731 → 0.817, Q 0.829 → 0.881;
    integrity passed in both. Both stay `baseline_not_met` because `baseline` has no VLM for the uncaptioned chart
    (PER-01, veraPDF 2 failed rules); the routed run (hybrid) writes its alt text.
  - Not measured: a new hybrid run of `01030000000100.pdf` with D58 (it would send the page to uniGPT again).
* **Consequences.** The title of this document is the book's name in capitals, not the topic of the page; OPE-04-S1
  rated it 3 of 4. Running heads that name the section ("Grußwort des Rektors / 7") are now artifacts, as in a
  repeated header. A body line in the band that ends in a small number and is separated from the text (for example a
  short caption) can still be taken as pagination; the gap, font and band-count conditions limit this but are
  heuristic.

## D59 Outlined equations as Figures, so that formula recognition sees them (2026-11-21)

* **Context.** In the author's run on `01030000000111.pdf` (auto → `figures`, run-54d8563bd8a1) the three display
  equations ("v = k/r (1)", "v²/2g + z = C (2)", "k²/2gr² + z = C (3)") are drawn as outlines: 34 paths, no text.
  `rule_based` makes a vector cluster a Figure only from ≥ 4 paths and ≥ 2500 pt²; the equations have 519–1477 pt², so
  each glyph became a Layout artifact ("unclassified vector graphic"). `formula_recognition` then had no candidate
  page (0 layout pages: the only Figure was a photo, D50), and the equations were missing from the tagged content.
  pdfeval reported them as missing text (PER-19-S1 = 0.5).
* **Decision.** `rule_based._glyph_runs` (param `vector_glyph_runs`, default on), after the vector clusters: clusters
  whose paths are all glyph-sized (height ≤ 1.6 × body size, width ≤ 2.5 × body size) are joined along a line
  (vertical overlap ≥ 50 %, horizontal gap ≤ 3 × body size, so the equation number joins its equation). A run becomes
  a Figure (`rule:vector-glyph-run-figure`, confidence 0.5) if it has ≥ 4 paths, at most a third straight lines,
  width ≥ 2 × and height ≤ 3.5 × body size, no text inside, and lies outside the header/footer band. No change in
  `formula_recognition`: the Figure is on white, so the page becomes a candidate (D45/D50), and a detected formula box
  is matched to it.
* **Check** (E20, `tests/Technology Testing/benchmark/results/e20_glyph_run_formulas.json`, 2026-11-21).
  - Dry run, `rule_based` (tables off) on the newest layout snapshot of 57 stored documents, no AI: runs on two
    documents only, `01030000000111.pdf` (the three equations, each with its number) and `test5.pdf` (the outlined
    word "ChatGPT" of a logo, before: artifacts).
  - End to end, `baseline` (no generation AI) on `01030000000111.pdf`, rule on (run-da0ecaa73119) vs a rerun from
    the layout snapshot with the rule off (run-7cc3b562e98c). On: PP-DocLayout found 3 boxes, PP-FormulaNet
    recognised 3 formulas, written as Formula with MathML and spoken alt text ("v equals k over r"; "the fraction
    with numerator v squared and denominator 2 g plus z equals C"; "the fraction with numerator k squared and
    denominator 2 g r squared plus z equals C"), between the paragraphs in reading order. Off: 34 artifacts.
    veraPDF 0 failed rules and integrity passed in both.
  - pdfeval (DeepSeek-V4-Flash, quick, one run, with original): with catalogue 1.9.0 PER-14 became applicable and
    passed (PER-14-S1 0.83), but PER-19-S1 still reported the equations as missing (0.5 in both variants); with
    catalogue 1.10.0 (pdfeval ADR-0020) PER-19-S1 is 0.5 without and 1.0 with the formulas; Q 0.907 → 0.924.
  - Both variants stay `baseline_not_met`: the title "7. THEORY" (first H1; OPE-04-S1 0.25) and "P6238" without a
    long form (UND-04, supplemental, source content).
* **Consequences.** Outlined text that is not an equation (a logo word) becomes a Figure. With a VLM it gets an alt
  text or is judged decorative; in `baseline` it has no alt text (as any uncaptioned figure, L-SEM-01). Equations
  drawn as outlines on a page where PP-DocLayout finds no formula box stay Figures without alt text in `baseline`.
  The routed run of the author (`figures`) was not repeated (it would send the page to uniGPT again); the formula
  step is the same local step in `figures` and `baseline`.

## D60 End markers in rule-based formula speech (2026-11-21)

* **Context.** The author's pdfeval run on the D59 output of `01030000000111.pdf` scored the spoken alt text of
  equation (2) with 2 of 4 (PER-14-S1): "the fraction with numerator v squared and denominator 2 g plus z equals C"
  can be heard as v²/(2g + z). `latex_speech.py` claims to read unambiguously but had no end marker for fractions or
  roots.
* **Decision.** `_Reader._end`: a compound fraction (the "the fraction with numerator … and denominator …" form) or a
  root over more than one word is followed by ", end fraction," / ", end root," (German ", Ende des Bruchs," / ",
  Ende der Wurzel,") when more of the same expression follows; not at the end of a group or before ")" or ",", which
  close it anyway. Simple fractions ("k over r") are unchanged. Double commas are collapsed.
* **Check** (E21, `tests/Technology Testing/benchmark/results/e21_formula_speech_end.json`).
  - Spoken text recomputed for the LaTeX of 42 stored Formula elements (newest IR per document, no AI): 4 change
    (111: 2, arxiv_1706.03762.pdf: 2). The first version wrote "end fraction,," before a comma and a marker before
    ")"; both were changed before adoption.
  - End to end, `baseline` rerun of 111 from the structure snapshot (run-da0ecaa73119 → run-110c973a6c78); pdfeval 1.10.0,
    DeepSeek-V4-Flash, quick, one run, with original: PER-14-S1 0.833 → 1.0 (equation (2) 2 → 4), S 0.866 → 0.877,
    Q 0.924 → 0.929; veraPDF 0 and integrity passed in both.
* **Consequences.** Longer spoken text for compound fractions; the VLM speech in `hybrid` is not affected. Not fixed:
  words in `\mathrm{…}` that are not known function names are spelled letter by letter ("s o f t m a x",
  arxiv_1706.03762.pdf), observed during the check.

## D61 One FontDescriptor per embedded font subset (2026-11-21)

* **Context.** The author's run on `01030000000038.pdf` (auto → `figures`, run-3b71cb4c83b9) failed veraPDF with 3
  rules; pdfeval capped Q at 0.40 (blocker PER-19). All 30 failed checks of 7.21.4.1-2 and 7.21.5-1 concern one font,
  `/TT1 ArialMT`. In the source, `/TT0` and `/TT1` (ArialMT, not embedded, different `/Widths`) share one
  FontDescriptor. `ua_fixups._from_system` (D30) embedded a system-Arial subset for the codes of `/TT0` into that
  shared descriptor; `/TT1` then rendered its own codes ("9", "T" …) with it: missing glyphs and wrong widths.
  L-WR-14 had attributed the failure to the Univers CFF fonts; that was wrong.
* **Decision.** `ua_fixups._unshare_descriptors`, before embedding: when several shown, non-embedded fonts share one
  indirect FontDescriptor, every font after the first gets its own copy, so each receives its own subset (and its own
  subset tag). Counter `font_descriptors_unshared`.
* **Check** (E22, `tests/Technology Testing/benchmark/results/e22_font_descriptor_unshare.json`).
  - Scan of 222 source PDFs: shared non-embedded descriptors in four (038; Test Files gesamt_mit_db2516 and
    gesamt_mit_db2522, ArialMT; `01030000000163.pdf`, fonts without BaseFont).
  - 038, `baseline` rerun from the structure snapshot (run-06979376b130 → run-604ea6f35134): veraPDF 3 → 0 failed rules, PDF/UA-1
    identification added. pdfeval 1.10.0 (DeepSeek-V4-Flash, quick, one run, with original): no blocker; T 0.953,
    S 0.928, Q 0.941 (author's report of the `figures` route: Q 0.40); integrity passed.
  - 2516 and 2522 rewritten with `baseline`: no font check fails; each ArialMT has its own subset. (Their 2 failed
    rules are a Figure without alt and the withheld identification, because `baseline` has no VLM; the stored
    hybrid runs had 0.)
* **Consequences.** A file can contain two subsets of the same system font. In 2516/2522 the shared descriptor had not
  caused failures (their fonts showed compatible codes); `01030000000163.pdf` was not rerun.

## D62 Upright groups in formula speech are words (2026-11-21)

* **Context.** The deterministic formula reader (`latex_speech.py`, D60) spelled `\mathrm{softmax}` in the Transformer
  paper (`arxiv_1706.03762.pdf`) letter by letter ("s o f t m a x"); noted as open in D60.
* **Decision.** Upright text groups (`\mathrm`, `\operatorname`, `\text` and the style commands of `STYLE`) are read as
  one word: "Attention open paren Q, K, V close paren equals softmax …".
* **Check.** Spot check on the arxiv formula; pdfa11y 251 tests passed, 1 skipped. Measurement over all stored formulas:
  not recorded.
* **Alternatives.** Undocumented.

## D63 Excerpt links, CFF ToUnicode and Notes in word spaces (2026-11-21)

* **Context.** Book excerpts (`01030000000001.pdf` and others) contain footnote-mark links whose named destination
  lies in the full book, and InDesign CFF (Type1C) subsets whose ToUnicode maps some glyphs (`/one.SP`, `/zero.ST`)
  to U+FFFD.
* **Decision.**
  - The writer also checks existing footnote-mark links and leads them to their Note when the destination misses it
    (`pikepdf_writer._retarget_toc_links`, `EXISTING_NAV`).
  - `tounicode.repair_incomplete` reads the glyph set of CFF programs (`fontTools.cffLib`) and treats U+FFFD entries
    like missing ones.
  - `word_spaces` 1.4 keeps a Note together with its Lbl.
* **Check.** Measurement not recorded in the repository; covered by the unit tests of the three modules.
* **Alternatives.** Undocumented.

## D64 Running heads with page number and author names (2026-11-21)

* **Context.** Single book pages (`01030000000006`–`014.pdf`) have no metadata title and no heading. The running head
  was the only title source (D57) and failed: title text and page number were two lines on one baseline, the head lay
  just outside the margin band, or it named only the authors ("Baird", "Al-Ogayyel and Oskay").
* **Decision.** Title text and page number on one baseline count as "title + page number"; the outermost line of a
  page may reach 1.5 × the band if it carries a page number; heads of the form "Name and Name" / "Name et al." are
  recognised as running heads but not taken as title.
* **Alternatives.** Allowing larger running heads in general was tried and reverted: it turned "1 Introduction" in
  `arxiv_1706.03762.pdf` into an artifact.
* **Check.** Trial run on 86 documents: 7 change, all only in their running heads; 008 gets the title "Circulating
  Things, Circulating Stereotypes"; no heading or text lost. pdfa11y 255 tests passed, 1 skipped.

## D65 GenAI title as the last step before the file name (2026-11-21)

* **Context.** After D64, pages such as 006, 009 and 011–014 still had no usable title text without a model.
* **Decision.** New enrich step `genai_title` (`adapters/ai/title.py`), first in `figures` and `hybrid` (D66 extends it):
  it runs only when the title would otherwise be the file name. The LLM receives only the text of page 1 and returns a
  title of at most 12 words built from that text. Guard: at least 60 % of the title's content words must occur in the
  page text, otherwise the file name stays. The title is recorded as GenAI-generated.
* **Consent.** The page texts of these documents (not Test Files) were sent to uniGPT with the author's consent.
* **Check.** 006 "Yolcultac forest municipio of Nentón", 009, 011, 012, 014 titled by the model, 008 by D64, 013 by its
  heading; all model titles fully supported by the page text (support 1.00); pdfeval title judgement 1.0 for all seven;
  OPE-04-D2 passes. pdfa11y 258 tests passed, 1 skipped.

## D66 Route `baseline_title` and generic labels (2026-11-21)

* **Context.** Documents without figures took `baseline` and therefore never reached `genai_title`; titles such as a
  drop cap ("T"), "Contents", "12 Conclusion" or "�" were accepted from the rules.
* **Decision.** Router rules R3/R4 choose the new pipeline `baseline_title` (baseline + `genai_title`) when an LLM is
  available (`RouterConfig.title_genai`); `baseline` stays without GenAI. Generic labels and broken text count as
  unusable titles, so the model step may replace or complete them (e.g. "Amtliche Bekanntmachungen: Richtlinie für die
  Vergabe von Notfallstipendien …").
* **Check.** Part of the batch measurement of D66–D69 (below, D68).

## D67 Dead links in excerpts (2026-11-21)

* **Context.** Excerpts keep links to destinations of the full document; pdfeval OPE-07 reported them.
* **Decision.** `navigation_links` checks whether an existing internal destination resolves in this document. A dead
  link that names a figure, table or section present here ("fig. 4.3", also read with up to four preceding words) is
  led there; otherwise it is removed and its text stays without a Link tag. IR schema 1.3.0 adds
  `Annotation.dest_resolves` and `Annotation.removed` (migration in `ir/io.py`).
* **Check.** Batch of D66–D69: documents with failing OPE-07 12 → 0 (below).

## D68 Structure rules from the 44-document batch (2026-11-21)

* **Context.** In the author's batch of 44 documents (catalogue 1.11.0), 36 did not meet a core requirement; the most
  frequent causes were structural.
* **Decision** (all in `rule_based.py` unless noted):
  - `xycut.py`: a gap inside lines of justified text is not a column gap;
  - an indented first line starts a new paragraph (`PARA_INDENT`);
  - centred or ragged lists stay one list (`CENTRED_LISTS`); a short numbered line between items n−1 and n+1 is an
    item (`NUMBERED_RUNS`);
  - footnotes of a page follow its running text, also on two-column pages (`FOOTNOTES_LAST`);
  - runs of large lines starting with unrelated numbers ("2.260 Studierende", "14 Studiengänge") are key figures, not
    headings (`KEY_FIGURES`); a line that is only an e-mail or web address is no heading.
* **Check** (`tests/Technology Testing/benchmark/results/e23_batch44/`, D66–D69 together, pdfeval catalogue 1.12.0,
  DeepSeek-V4-Flash, quick, one run): documents not meeting the core requirements 36 (author's run) / 34 (old outputs,
  corrected pdfeval) → 19; mean Q 0.862 / 0.891 → 0.912; documents with failing OPE-04 19 → 7, OPE-07 16 / 12 → 0.
  Lower single Q values in 010, GPT, Erstsemester and info_plagiate were traced to judge variance or other sampled
  pages; the compared pages were structurally identical. pdfa11y 266 tests passed, 1 skipped.

## D69 Running heads, side captions, word-space spans (2026-11-21)

* **Decision.**
  - "6 chapter 1" and heads with title and number at opposite page edges ("74" … "BAIRD") are running heads
    (artifacts), never headings.
  - A caption beside its figure, within the figure's height, is associated (`SIDE_CAPTIONS`).
  - `word_spaces` 1.5: blocks with children (links, formulas) get Spans with `/ActualText` for their own runs.
* **Check.** Batch of D66–D69 (D68).

## D70 File name per API key (2026-11-21)

* **Context.** Documents are deduplicated by content. A user who uploaded the same file as another user saw the first
  user's file name (document list, upload response, job comparison, fallback title, report, cached IR). Contents of
  other users' runs were never visible.
* **Decision.** `key_grants.label` stores the file name per key; listings, runs, reports and cache hits use only the
  name of the current key (`engine._cache_get` replaces the cached file name). The column is added to existing
  databases on start.
* **Check.** Test: key B with the same file never sees A's name and cannot read A's runs; pdfa11y 267 tests passed,
  1 skipped. Deployed to the VM on 2026-11-22 with a database backup.

## D71 Scanner identifiers are no titles (2026-11-21)

* **Context.** `Mietvertrag.pdf` carried the metadata title `S25C-0i25052715100`, written by the scanner; metadata
  titles were taken unchanged; pdfeval judged the title 0.
* **Decision.** One-token identifiers as written by scanners and copiers (`S25C-0i25052715100`, `SCAN_20250527_1015`,
  `IMG_4711`, `DOC000123`) are placeholders (`rule_semantics`); the title chain continues (heading, D65 model title).
  Real titles such as "ISO 9001:2015", "Bericht 2025" or "DIN EN ISO 14289-1" are kept.
* **Check.** Unit tests; pdfa11y 268 tests passed, 1 skipped.

## D72 TableFormer for scanned tables (2026-11-21)

* **Context.** The rules find tables by drawn lines, which a scan does not have; the LLM tables (D31) ran only in
  `hybrid` and discarded a whole table when one word was used twice. All five tables of the scanned `Mietvertrag.pdf`
  became paragraphs or images.
* **Decision.** New structure adapter `tableformer_tables` (`adapters/structure/tableformer.py`): TableFormer
  (accurate mode, Docling's table model) runs locally in Docling's isolated environment on pages whose text is mostly
  OCR text (`min_ocr_share` 0.5); it supplies only the cell grid, the words come from the own OCR and are placed by cell
  box (≥ 2 rows, ≥ 2 columns, ≥ 4 filled cells). In `baseline`, `baseline_title`, `figures` and `hybrid`; in
  `hybrid` `genai_tables` runs afterwards and may add missed tables. `genai_tables` now treats a segment repeated in
  the next cell of the same row as one spanning cell.
* **Check.** `Mietvertrag.pdf`: 5 of 5 tables (pp. 6, 7 twice, 11, 33) in about 15 s; the ruled form on p. 27 is not
  taken for a table. GPT.pdf: the scanned table on p. 13 is found. First use on the VM: 85 s for environment and model
  download. pdfa11y 270 tests passed, 1 skipped.

## D73 RapidOCR `tiny` as default (2026-11-21)

* **Context.** OCR with PP-OCRv6 `medium` took about 10.5 min of a 34-page contract.
* **Measurement** (4 pages of `Mietvertrag.pdf`, author's Mac, agreement with `medium`/300 dpi, not with a reference
  text): `medium`/300 dpi 62 s; `medium`/200 dpi 46 s, 99.5 % same words; `tiny`/300 dpi 5.8 s, 99.2 % same words,
  umlaut words 123/125; `tiny`/200 dpi 4.3 s, 99.3 %. `small` measured 117 s, probably including a model download.
* **Decision.** `model_size: tiny` at 300 dpi in all pipelines and as the code default (author's decision).
* **Check.** Full run `run-fe451c274f90` (hybrid): OCR 44 s instead of about 10.5 min; whole run 6.7 min instead of
  about 16 min without cache.
* **Consequence.** In the E8 measurement of 2026-11-17 `tiny` had scored lower in the complete remediation run, which
  was why `medium` had been kept (D47); letter confusions on `Mietvertrag.pdf` p. 31 may come from `tiny` (not measured).

## D74 Struck-out text and list numbering from all labels (2026-11-21)

* **Context.** Struck clauses of `Mietvertrag.pdf` were read as valid text; lists continued after a page break at "c."
  were tagged LowerRoman.
* **Decision.**
  - New enrich step `strikethrough` (`adapters/enrich/strikethrough.py`): finds strike lines through the middle band of
    a text line in the page render (150 dpi); a struck segment must bridge a word gap, so a single struck word is not
    detected. Each struck run becomes a Span with the Layout attribute `TextDecorationType /LineThrough` (ISO 32000-1
    14.8.5.4.3), written by `pikepdf_writer`; with `announce: true` (default) it is read as "Gestrichen: … (Ende
    gestrichen)" / "Struck out: …". In `baseline`, `baseline_title`, `figures`, `hybrid`.
  - `list_numbering` / `settle_list_numbering`: the numbering type is decided from all labels of a list; single letters
    that are Roman numerals count as Roman only if the list has a label of more than one Roman digit.
* **Check.** `Mietvertrag.pdf`: 340 words in 32 lines on pp. 4, 12, 16–19 and 29, about 1.3 s; veraPDF accepts the
  attribute; no detection in 98 other documents with stored runs (excluded: lines under a struck line, white text on a
  grey bar, long bold words, very small chart text). 14 lists LowerRoman → LowerAlpha; four lists mixing a letter with
  digits are now decimal. pdfa11y 272 tests passed, 1 skipped.
* **Not tested.** How screen readers announce the attribute alone.

## D75 TeX math fonts and order jumps in word spaces (2026-11-22)

* **Context.** `01030000000029.pdf` and `030.pdf` (TeX excerpts) were capped at Q 0.40 (PER-19). Their Computer Modern
  symbol font is re-encoded for Windows: `/onequarter` draws "=", `/thorn` "+", `/onehalf` "[", `/C0` "−"; the
  ToUnicode maps them to "¼", "þ" or U+FFFD; Math Italic has no ToUnicode. The glyph-name repair of D63 would keep the
  wrong names. Three paragraphs of 029 also stayed without word spaces because TeX draws math symbols before the
  surrounding words and `word_spaces` skipped blocks against the stream order.
* **Decision.**
  - `adapters/parsing/math_glyphs.py`, called by `pikepdf_parser` 1.1 before any text is read (parameter
    `math_glyph_unicode`, default on): for fonts named TeX/CM/LMMath, every shown glyph is rasterised (64 × 64, window
    1200 units around its centre) and compared by IoU with Latin Modern Math (bundled in `resources/fonts/`, GUST Font
    License), with a penalty 0.6 for a vertical offset > 120 units. A mapping is replaced only if IoU ≥ 0.9 with a
    margin ≥ 0.1, or IoU ≥ 0.75 with a margin ≥ 0.2, and the current character is missing, U+FFFD, private use, a
    Latin-1 letter or fraction, or a reference character whose own shape fits ≥ 0.3 worse. The corrected ToUnicode is
    written into a copy of the working PDF (`working_fonts.pdf`); Decision `parse.math_glyph_unicode` with scores.
  - `word_spaces` 1.6: blocks against the stream order are split into runs; glyphs drawn behind the main flow get runs
    of their own (no ActualText); LBody is excluded only in nested lists.
* **Alternatives.** Glyph-name repair (insufficient, see context); a fixed table for these two PDFs (rejected:
  document-specific).
* **Check.** 029 and 030 (`baseline`): PER-19-D1/D3, PER-20-D1 and UND-03-D1/D2/D3 pass, no blocker, veraPDF compliant;
  pdfeval without semantic part T 0.9815 (029) and 0.9479 (030). Scan of 279 PDFs: changes only in 12 TeX excerpts
  (17 kinds of mapping, e.g. ¼→=, þ→+, U+FFFD→−, ":"→"." in Math Italic, ϵ/π/∥ for missing entries); none elsewhere.
  pdfa11y 277 tests passed, 1 skipped.

## D76 Robust availability check of model services (2026-11-22)

* **Context.** In the author's batch of 2026-11-22 13:40 the uniGPT probe (`GET /models`) failed for the first 7 of 44
  documents; 4 of them were routed to `baseline` instead of `baseline_title`, without a visible reason.
* **Decision.** `OpenAICompatibleProvider.model_ids` retries network errors, HTTP 429 and 5xx twice (pause 2 s ×
  attempt), raises immediately on 401/403, and caches a successful answer for 300 s per endpoint and key hash within a
  process. The router records `genai_unavailable` with the reason when a configured provider is not used.
* **Check.** `tests/test_ai_availability.py` (2 tests). Not re-measured on a batch.

## D77 Heading guards also for LLM proposals (2026-11-22)

* **Context.** In `lehrreich_deutsch_web.pdf` (hybrid, run-8af629bf33fb, p. 48 of the brochure) the info-box figures
  ("816 Studierende", "14 Studiengänge" …) and the icon "i" were tagged H2–H5. The rules had marked them as key figures
  (D68); `llm_refine` changed their role afterwards, unchecked. pdfeval PER-08-S1 scored the page 0.
* **Decision.** `rule_based.heading_veto` names why a block must not become a heading: rule evidence `key_figure`,
  fewer than two letters, or a line that is only an address. `llm_refine` rejects a proposal to turn a non-heading into
  a heading when the veto applies (`role_rejected_guard`, evidence `llm_role_rejected` with the reason).
* **Alternatives.** Changing the prompt was not chosen: the guard is deterministic and also covers other models.
* **Check.** Unit test `test_heading_guard_holds_for_every_proposal`. Not yet measured on a run.
