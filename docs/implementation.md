# Implementation

Status: 2026-11-08. Implementation-level description of the main components of `pdfa11y`. Paths are relative to
`src/pdfa11y/`. For the module overview see [architecture.md](architecture.md); for the stage semantics see
[processing-pipeline.md](processing-pipeline.md). The evaluator `pdfeval` is documented in `pdfeval/README.md` and
`pdfeval/docs/`.

## 1. Stage adapter contract

`ports/stage.py`

- `StageAdapter` (abstract): class attributes `name`, `stage`, `version`, `description`, `requires` (capability
  names), `uses_genai`, `deterministic`, `Params` (a Pydantic model with `extra="forbid"`).
- The single method `run(ir, ctx, params) -> StageResult`.
- `StageResult`: the new IR, `status` (`ok | partial | skipped | unavailable | failed`), `summary`, `counts`,
  `artifacts`, `usage` (AI tokens/cost).
- Raising `AdapterUnavailable` lets the engine try the next fallback.
- `version` is part of the cache key and the manifest; it must be bumped on behavioural change.
- How to write an adapter: [adapters.md](adapters.md).

Registration: `pipeline/registry.py::_load_builtin` imports all built-in adapters (32 registered names, state 2026-11-25); `register(cls)` adds
more. `validate_pipeline` checks adapter existence, stage match, parameter schemas, stage order and capabilities
before a run.

## 2. Pipeline engine

`pipeline/engine.py::Engine`

- **Step loop** (`run`): for each `StepConfig` in order:
  1. Evaluate `when` (`_condition`: `always`, `needs_ocr`, `tagged`, `untagged`, `has_figures`, `has_tables`,
     `maybe_formulas`, `complex`).
  2. Try `[adapter, *fallback]`.
  3. Record a `StageRecord`.
- **Status aggregation.**
  - A required step that fails sets the run to `failed`; a required unavailable step sets `unavailable`.
  - An optional failure or unavailability sets `partial`.
  - An optional step that raises is **rolled back**: the deep copy of the IR from before the step, the cache key and
    the working PDF are restored, and a warning issue `<stage>.optional_failed` is added.
- **Fallback semantics** (`_run_step`):
  - missing capability → decision `capability`;
  - `AdapterUnavailable` → `adapter_unavailable`;
  - any other exception while further candidates exist → `adapter_crashed`;
  - a successful fallback → `fallback`.
- **IR validation** after `layout`, `structure`, `enrich` (`ir/validation.py::validate_ir`); failure fails the stage.
- **Caching.**
  - Key = SHA-256 of `upstream_key : stage : params_hash`.
  - `params_hash` covers adapter name, version, parameters and `_code_hash()` (SHA-256 over all `.py` files of the
    package).
  - Only deterministic adapters in the cached stages are cached; the working PDF is cached alongside the IR.
- **Routing.**
  - For `kind: auto`, after the last `layout` step, `router.select_route` returns a `RouteDecision` (rules R0–R4;
    R2c selects `figures` for born-digital documents with captions or large images when a VLM is available,
    `RouterConfig.captioned_figures_genai`, D56).
  - The engine appends the steps after `layout` of the selected pipeline and records `route` and `fallback`
    decisions.
- **Snapshots** after each step: `snapshots/NN_<stage>_<adapter>.json`.

## 3. Intermediate Representation

`ir/models.py` (schema 1.1.0), `ir/validation.py`, `ir/io.py`; documented in [ir.md](ir.md).

- `DocumentIR` holds `source`, `metadata`, `tagging`, `fonts`, `profile`, `pages[]`, `elements{}` + `root_id`,
  `original_elements{}` + `original_root_id`, `issues[]`, `decisions[]`, `history[]`, `stage_state{}`.
- **Primitives:** `TextSpan` (page, `op_index`, `char_start`/`char_end`, bbox, nbox, font, flags), `GraphicObject`
  (`op_start..op_end`), `Annotation` (`annot_index`, generated flag for navigation links).
- **`Element`:**
  - `role` (`Role` enum of ISO 32000-1 standard types plus `Artifact`);
  - `content: list[ContentRef]`, `children`;
  - `alt`, `actual_text`, `lang`, `heading_level`, `list_info`, `table_cell`, `table_shape`;
  - `confidence`, `needs_review`, `provenance[]`, `evidence[]`, `existing_objgen`.
- **Invariants checked by `validate_ir`:**
  - unique IDs;
  - valid pages and bboxes;
  - `op_index` within the operator count;
  - acyclic tree reachable from the root;
  - content references resolve to the right page, and every primitive has exactly one owner;
  - unique reading-order indices;
  - table cells inside the table shape.
- **I/O:**
  - deterministic JSON (sorted keys), so diffs and hashes are stable;
  - `migrate()` applies registered one-step migrations (0.9.0 → 1.0.0 → 1.1.0); unknown versions raise
    `IRVersionError`.

## 4. Grounded extraction

`adapters/layout/grounded.py`

- `parse_page_ops` parses a page's content stream with pikepdf; `content_digest` hashes the operator list.
- `_Interpreter(PDFPageInterpreter)` executes exactly these operators and tags the current operator index.
- `_Device(PDFPageAggregator)` collects `GlyphRec` (text, bbox, font, size, render mode, operator index, position in
  operands, marked-content stack) and `GraphicRec` (kind, bbox, operator range).
- Form XObjects are followed (with pdfminer's circular-reference protection); `in_form_xobject` is set.
- `extract_char_maps` produces `OpCharMap`, the byte offset of every glyph inside a text-showing operator. The writer
  uses it to split operators.
- `iter_page_primitives(pdf, unrotated=...)` yields `PagePrimitives` per page. It is used by the parser (page
  features), the layout adapter and the writer (verification).

## 5. Rule-based structure

`adapters/structure/rule_based.py`

- `RuleBasedStructure.run` delegates to `_Analyzer.analyze`; see [processing-pipeline.md](processing-pipeline.md),
  section 3.1.
- **Module-level regular expressions** carry most of the domain knowledge (German and English):
  - `TOC_ENTRY_RE`, `CAPTION_RE`, `BULLET_RE`, `ENUM_RE`;
  - `NUMBERED_HEADING_RE`, `PAGE_NUM_RE`, `BARE_NUM_RE`, `SENT_END_RE`.
- **Switches and thresholds of `_Analyzer`:** `LIST_FIXES` (D44), `SUBHEADING_FIX` with `SUBHEADING_SIZE_RATIO = 0.9`
  (D48: in a run of consecutive headings larger than the first heading, a clearly smaller one becomes H2; evidence
  `subheading_of_larger_heading`). Since D68/D69 also `CENTRED_LISTS`, `NUMBERED_RUNS`, `PARA_INDENT`
  (`_first_line_indent`), `FOOTNOTES_LAST`, `KEY_FIGURES` (`_key_figures`, evidence `key_figure`) and `SIDE_CAPTIONS`;
  `ADDRESS_ONLY_RE` (D68: an address line is no heading). All are class attributes so that old/new comparisons can
  switch them off.
- **Module-level functions:** `list_numbering(labels, first)` and `_Analyzer.settle_list_numbering` (D74: numbering type
  from all labels of a list); `heading_veto(text, evidence_kinds)` (D77: key figure, fewer than two letters, address
  only), also called by `llm_refine`. Running heads with page number and author names: `_running_line` and the band
  logic around it (D64, D69).
- **Tunable parameters:** `RuleStructureParams`, among them `heading_size_ratio=1.12`, `margin_ratio=0.07`,
  `min_figure_area_ratio=0.004`, `vector_figure_min_paths=4`, `offpage_artifacts=True` (D51: `visible_box`,
  `detect_offpage`), `chart_table_filter=True` (D54: `_chart_like`, `NUMBER_CELL`, `chart_regions`), `footnotes=True` (D55: `detect_footnotes`),
  `running_line_artifacts=True` (D58: `_running_line`, `RUNNING_PNUM_RE`), `vector_glyph_runs=True` (D59: `_glyph_runs`).
- **Layout (`adapters/layout/pdfminer_layout.py`, `xycut.py`):** a gap inside justified lines is no column gap
  (D68, `xycut.py`); `LayoutParams.col_gap_em=1.2`,
  `narrow_col_gap_em=0.6` (D53: `xycut(narrow_gap_em)` with `_side_by_side_rows`, `_rows`, `_row_fill`,
  `_running_text`); spans record `space_char_after` / `space_char_before` (D52).
- **Tree utilities:** `adapters/structure/tree_ops.py` (`flatten_sections`, `normalize_heading_levels` (first
  heading H1, at most previous level + 1; the D38 `consistent_levels` was reverted on 2026-11-14, R-25),
  `regroup_sections`, `assign_reading_order`, `resequence_content`). They are shared by the rule-based, LLM and
  region-based adapters.
- **Region-based structure** (`regions.py::build_from_regions`): every span has exactly one owner. A table region
  that matches a rule-based table (≥ 50 % of its cell spans) owns all cell spans of that table, also those outside
  the detector's box; other regions and the fallback P for unclaimed lines skip them. The table's page is taken from
  its cells, because the `Table` element itself has no content (fix of 2026-11-08; before, no table region was ever
  matched and tables were written as P).
- **Author artifacts in form XObjects** (`regions.py`, `_RuleReference.form_artifacts`): if a page has text that the
  author marked as /Artifact inside a form XObject, the rule pass's Artifact elements holding such spans are grafted
  first and their spans reserved like table spans (stat `form_artifacts_from_rules`). A form `Do` cannot be split,
  so tagging part of it would nest an Artifact inside tagged content (PDF/UA-1 7.1-1/-2). Fix of 2026-11-08 (R-12).

## 6. Writer

`adapters/writer/pikepdf_writer.py::PikePDFStructWriter`

- `run` selects the mode, opens the working PDF and calls `_rebuild`, `_preserve` or metadata-only.
- **Post-processing:**
  - `footnotes.apply` (preserve);
  - `ua_fixups.apply` (its font repairs call `tounicode.repair`, `repair_simple`, `repair_incomplete`, `repair_pua`;
    `repair_incomplete` completes an existing ToUnicode of a simple Type 1 font for codes whose glyph exists in the
    embedded program, using AGL or `TEX_GLYPH_UNICODE`; counter `tounicode_entries_completed`).
    `_embed_missing_fonts` calls `std_fonts` (D30) for non-embedded standard fonts: `std_fonts.check(font, codes)`
    maps each shown code (encoding → glyph name → Unicode; unused WinAnsi codes → bullet) to a Liberation glyph and
    compares its advance width with the font's /Widths or the Adobe core metrics of pdfminer.six
    (`WIDTH_TOLERANCE` 1/1000 em); `std_fonts.embed` writes a TrueType subset (`FontFile2`), /Widths from the
    program and `/WinAnsiEncoding` with AGL `/Differences`; a font object that is also in AcroForm `/DR` is copied
    first (`_dr_font_objgens`). Decision `writer.font.substitute`, counter `fonts_embedded_substitute`; otherwise
    issue `write.font_not_embedded` (now with requirement ROB-04, before ROB-05). Fonts: `src/pdfa11y/resources/fonts`
    (Liberation 2.1.5, README with source and SHA-256);
  - `_document_level` (MarkInfo, Lang, title, DisplayDocTitle, Tabs, bookmarks, CIDSet); bookmarks: `_bookmarks`
    with `_outline_items` (titles and target pages, named destinations resolved) and `outline_grounding`
    (`OUTLINE_TITLE_TOKEN_SHARE` 0.6, `OUTLINE_MIN_GROUNDED` 0.5); Decision `writer.outline_replaced`, issue
    `write.outline_replaced` (D38); titles from `outline_titles.bookmark_title(heading_spans(e, spans), e.text)`
    (D39: `_dedupe`, `_drop_small`, `_interleaved` → `_stream_key`, `_lines`, `_join_line`, `_assemble`; constants
    `DUP_TOL_PT` 0.6, `DOMINANT_SHARE` 0.25, `SMALL_RATIO` 0.75, `DROP_CAP_RATIO` 1.8, `LETTER_SPACED_MIN_SPANS` 4,
    `LETTER_SPACED_SHORT_SHARE` 0.6, `WORD_GAP_FACTOR` 1.6), Decision `writer.bookmark_titles`; Tabs: `/S` on annotated
    pages and on pages with a value outside `_TABS_PDF17` (`/R`, `/C`, `/S`) or, for PDF 2.0, `_TABS_PDF20`
    (+ `/A`, `/W`); counter `tabs_invalid_for_version_fixed` (D36);
  - `ua2.apply` for PDF 2.0 targets.
- **Saving:** `object_stream_mode=generate`, `min_version="2.0"` for PDF/UA-2.
- `content_tagger.tag_page` rewrites one page:
  - `Owner` is a structure element or artifact; `TextClaim` is the glyph range of an owner;
  - fragments are wrapped with `BDC /<role> <</MCID n>>` or `BDC /Artifact <<...>>` … `EMC`, respecting
    `BOUNDARY_OPS`;
  - `_split_text_op` splits `Tj`/`TJ`/`'`/`"` at glyph offsets;
  - `marked_content_state_errors` verifies nesting after the rewrite.
- `write_mapping.json` records per page: MCIDs, splits, majority-owner fallbacks, repairs (`ua_fixups` counters),
  navigation links, structure destinations and `toc_links_retargeted`.
- **Existing TOC links** (`pikepdf_writer._retarget_toc_links`): links marked `nav_kind = "toc_existing"` by
  `navigation_links` (an existing link inside a TOCI whose entry names a unique heading) are resolved, including
  named destinations (`_resolve_dest`). A destination is kept when it is on the heading's page and its top lies within
  `TOC_DEST_BELOW_PT` (2) below and `TOC_DEST_ABOVE_PT` (36) above the heading's top; otherwise it becomes
  `/A GoTo [page /XYZ x top+6 null]` with a structure destination, recorded as Decision `writer.toc_link.retarget`.
- `GroundingError` is raised when the operator digest differs from the IR.

## 7. GenAI integration

`adapters/ai/`

| File | Content |
|---|---|
| `base.py` | `AIProvider` port (`generate_json`, `configured`, `local`, `supports_vision`, `bbox_units`: `norm1000` by default, `pixels` for Anthropic), `AIRequest` (purpose, system, user_text, schema, images, max_tokens, prompt_version; `prompt_hash`, `content_hash`), `AIResponse`, error types (`AIUnavailable`, `AIBudgetExceeded`, `AIRefusal`, `AIOutputInvalid`) |
| `gateway.py` | Role configuration from env (`PDFA11Y_<ROLE>_PROVIDER/_MODEL/_EFFORT`), `provider_status`, `AIGateway.call` |
| `openai_compat.py` | Shared Chat Completions client (JSON mode; retry without `response_format` on HTTP 422; `strip_fence`; hook `sampling_params` for output limit and temperature). `model_ids` (availability probe `GET /models`, D76): `MODELS_RETRIES` 2 with pause `MODELS_BACKOFF_S` 2 s × attempt on network errors, 429 and 5xx; 401/403 not retried; success cached `MODELS_TTL_S` 300 s per base URL and key hash (`_MODELS_CACHE`); the router records `genai_unavailable` |
| `unigpt_provider.py`, `litellm_provider.py`, `openai_provider.py` | Thin subclasses; uniGPT records credits and the cost reported in its response header. `OpenAIProvider`: reasoning models (`gpt-5*`, `o1/o3/o4`) get `max_completion_tokens`, no `temperature`, at least 16 000 output tokens. `GeminiProvider`: strips the `models/` prefix of `/models`; Gemini 3 without `temperature`; Gemini 2.5/3 at least 16 000 output tokens (live check 2026-11-08). OpenAI and Gemini compute no cost (`cost_usd` = None) |
| `anthropic_provider.py`, `ollama_provider.py` | Official SDK, native Ollama `/api/chat` with JSON-schema format |
| `prompts.py` | Versioned system prompts and JSON schemas; `fence()` wraps document text as untrusted content; `page_system(units, w, h)` builds the page-structure prompt (`page-1.2`); `ALT_LANG_*` (`alt-lang-1.0`) with 0-1000 or pixel coordinates |
| `render.py` | pypdfium2 page renders and crops for VLM input; `visible_on_page` (normalised box overlaps the page); `crop_png` clamps the box and never returns an inverted or empty crop (2026-11-20) |
| `stage_adapters.py` | `GenAIAltText`, `LLMStructureRefiner`, `VLMPageStructure` (asks each provider for its `bbox_units`; reads values > 1050 as pixels if 0-1000 was requested, Decision `vlm.bbox.pixels_detected`; document language in the user text, `language_in_prompt`), `GenAISemanticEvaluator`; `LLMStructureRefiner` rejects heading proposals vetoed by `rule_based.heading_veto` (D77, counter `role_rejected_guard`); `ensure_alt_language` and `text_language` (D29: translation or Figure `/Lang`, Decision `genai.alt.language`, issue `enrich.alt_language_mismatch`, counters `alt_lang_mismatch`/`alt_lang_translated`/`alt_lang_tagged`; parameter `check_language` in both stages) |
| `../enrich/contrast.py` | `ContrastRepair` (`contrast_repair`, D34): `parse_color`, `to_rgb`, `luminance`, `ratio`, `repaired` (mix away from the background, rounding safe), `background` (dominant colour, ≥ 60 %); sets `TextSpan.fill_override`; issues `enrich.contrast_repaired`, `enrich.contrast_not_repairable`; Decision `contrast.repair`. Writer: `pikepdf_writer._color_overrides` (set/restore operators; pages with cs/sc/scn skipped, counter `contrast_pages_skipped_colorspace`) and `content_tagger.tag_page(color_overrides=…)` |
| `../enrich/word_spaces.py` | `WordSpaces` (`word_spaces`, version 1.6; D52, D63, D69, D75): `letter_spaced`, `unsuitable` (order, wide gap, vertical), `missing_space_gaps`, `spaced_text`, guards `_pua`, `_unmapped`, `_overprinted`, `_stream_order`; `_wrap_segments` (Spans with ActualText for runs between children, D69; blocks against the stream order split into runs, glyphs behind the main flow in runs of their own, counter `order_split_blocks`, D75); params `min_gap_em` 0.12, `max_gap_em` 3.0, `max_chars` 5000, `segments` |
| `../enrich/strikethrough.py` | `Strikethrough` (`strikethrough`, D74): page render at `dpi` 150, ink below `dark_level` 140, strike row in `band` (0.3, 0.75) of the line height, runs ≥ `min_run_lines`/`min_segment_lines`, a segment must bridge a word gap ≥ `min_word_gap_pt`; struck runs become Spans with `decoration="LineThrough"`, `announce` adds "Gestrichen: … (Ende gestrichen)" / "Struck out: …"; writer: Layout attribute `TextDecorationType` in `pikepdf_writer` |
| `title.py` | `GenAITitle` (`genai_title`, D65/D66): `TitleParams` (`max_chars` 3000, `max_words` 12, `min_grounding` 0.6, `min_confidence` 0.5, `sources` (`filename`), `replace_generic`, `refine_sources`); acts only when the title source is replaceable; grounding check on content words; Decision with the source; `rule_semantics` marks generic labels (D66) and scanner identifiers (D71) as unusable |
| `../enrich/rule_semantics.py` (D33, D35) | `_split_languages`: line-wise lingua, runs confirmed as a whole, Span children with `/Lang`, Decision `lang.mixed_paragraph`; `cover_title`, `_join_display`, `_coherent_heading`: title from cover display type, Decisions `title.from_cover`, `title.h1_rejected` |
| `long_description.py` | `GenAILongDescription` (`genai_long_description`, D32): `_candidates`, `figure_box` (bbox from graphics for adopted figures), `strips`, readings via `_grid`/`_one`, `agree_grid`/`agree_chart`/`agree_nodes`/`agree_flow`, `same` (normalised text, numbers within 1 %), `_grounded`, `_compose` (`LABELS`, `FIELD_NAMES`, `CONNECTED`, `tidy`); prompts `LONGDESC_*` (`longdesc-1.2`); Decisions `genai.long_description.add|skip` |
| `tables.py` | `GenAITables` (`genai_tables`, D31; D72: a segment repeated in the next cell of the same row is one spanning cell): `_candidate_pages` (with `_bands`, `_band_has_cue`: cue first, counter `pages_skipped_no_cue`), `page_segments`, one `llm` call per page (`TABLES_*`, `tables-1.0`), `_apply` (checks), `_cue` (ruling/fill ≥ 60 % width, caption, raster image), `_create` (spans out of P/list parts into TR/TH/TD, empty owners dropped, preceding "Table N" → Caption), `_replace` (existing table: same text and rows, header positions kept) |
| `../enrich/langdetect.py` (D29, D37 helpers) | `overrides_catalog(catalog, lang, conf, words, method)` (D37: other primary language, lingua only, `CATALOG_OVERRIDE_MIN_CONFIDENCE` 0.9, `CATALOG_OVERRIDE_MIN_WORDS` 50); `prompt_language(ir)` (catalog `/Lang` unless `overrides_catalog`, else lingua over the page text, confidence ≥ 0.35); `alt_language_mismatch(alt, doc_lang)` (lingua only; ≥ 4 words, `ALT_LANG_MIN_WORDS`; confidence ≥ 0.9, `ALT_LANG_MIN_CONFIDENCE`; returns None when unsure) |

`AIGateway.call(role, request, model_cls, stage)`:

1. Resolves the provider. A remote provider without `PDFA11Y_ALLOW_EXTERNAL_AI=true` raises `AIUnavailable`.
2. Checks the budget (`PDFA11Y_MAX_CREDITS`, `PDFA11Y_MAX_COST_USD`). Credits are the higher of uniGPT's documented
   credits and the header-reported cost.
3. Calls the provider and validates the answer with Pydantic. On a schema error it retries once with the error
   message appended.
4. Appends a ledger entry: role, stage, purpose, provider, model, prompt version and hash, content hash, number of
   images, latency, usage, cost, status. No document text is stored; the ledger becomes `ai_calls.json`.

`adapters/ai/parallel.py::call_all(fn, items, stop_on)` runs at most `ai_concurrency()` calls at a time
(`PDFA11Y_AI_CONCURRENCY`, default 2, clamped to 1–8; 1 = the sequential loop) and returns results or exceptions in
item order; after a `stop_on` exception (`AIBudgetExceeded`, `AIUnavailable`) requests not yet started are
cancelled (`NotSent`). The gateway's ledger is guarded by a lock. Users: `genai_alt_text` (D43), `genai_tables` and
`llm_refine` (D45). When the gateway sends a corrective second request after a schema error, the ledger entry sums
latency, tokens and cost of both attempts (`gateway._add_usage`, D45); before 2026-11-16 only the second attempt was
recorded and counted towards the budget.

GenAI adapters set `deterministic = False`, so they are never cached, and attach `Provenance(method="genai:<purpose>",
model=…, prompt_hash="<version>:<hash>")` to every element they change.

## 8. Formula recognition

`adapters/enrich/formulas.py::FormulaRecognition` (stage `enrich`, version 1.1)

1. Renders pages at 300 dpi and runs PP-DocLayout (`paddle_runner.py layout`) or uses formula regions of the
   structure stage (`detector: structure`).
2. Matches boxes to Figures (area overlap ≥ 0.6) or to text elements inside the box; inline formulas become Formula
   children of the paragraph.
3. Recognises LaTeX:
   - `recognizer: vlm` uses the gateway with `FORMULA_SYSTEM` (`formula-1.0`); `fix_json_escapes` repairs LaTeX
     backslashes lost to JSON escapes;
   - `pp_formulanet` runs the local model;
   - with `cross_check: true` the cross-check compares `norm_latex` of both (off in `hybrid` since D50).
   - candidate pages: `formula_candidate_pages(ir, pdf, photo_white_min, skip_arrows)` with `figure_white_share`
     (pypdfium2 at 72 dpi; share of pixels whose darkest channel is > 230); parameters `photo_white_min` (0.5) and
     `skip_arrow_only` (true) of `FormulaParams` (D50); adapter version 1.1.
4. Spoken text: VLM or `latex_speech.latex_to_speech`, a recursive reader for fractions, roots, scripts, sums,
   integrals, limits, functions and Greek letters in English and German; since D60 ", end fraction," / ", end root,"
   (`_Reader._end`) when a compound fraction or root is followed by more terms. The rule-based result is flagged for
   review.
5. MathML via `to_mathml` (latex2mathml); written as an associated file by `ua2.py` for PDF 2.0.

## 9. OCR text layer

`adapters/ocr/text_layer.py`

- `glyphless_ttf()` builds a TrueType font with one empty glyph (fontTools). `glyphless_font` embeds it as
  Type0/CIDFontType2, Identity-H, with a ToUnicode CMap mapping each UTF-16 code unit to itself.
- `add_text_layer(pdf, page_words)` appends per page one content stream: `BT`, `3 Tr`, per word `Tf` with size = box
  height, `Tz` so the advance fills the box width, `Tj`, then a space, `ET`.
- Used by RapidOCR, PaddleOCR, EasyOCR and (since 2026-11-07) Tesseract (`_tsv_words`).

`adapters/ocr/external_ocr.py::RapidOCRText` (adapter `rapidocr`, default since D47) runs
`adapters/external/rapidocr_runner.py` in an isolated uv environment (`rapidocr==3.10.0`, `onnxruntime==1.31.0`,
command overridable with `PDFA11Y_RAPIDOCR_CMD`, `false`/`off` disables). `RapidOCRParams` adds
`model_size: tiny | small | medium` (default and pipelines `tiny` since D73, before `medium`) to `ExternalOCRParams` (`dpi` 300, `lang`, 
`min_mean_confidence` 60, `timeout_s` 1800). The language code is the first language (`deu` → `de`), which routes
RapidOCR's multilingual PP-OCRv6 models; the runner passes it as an ad-hoc `Enum` because RapidOCR's own enums have no
`de`. Runner settings: `Global.max_side_len` 10000 (no downscaling), `Global.use_cls` false, `Det.unclip_ratio` 1.5 (as
PaddleOCR; 2026-11-18), otherwise RapidOCR's own detection thresholds. Models are stored in `var/models/rapidocr` (`PDFA11Y_MODEL_DIR`) and checked against the SHA-256 values of
the RapidOCR release.

`pipeline/config.py::apply_ocr_engine` (called by `load_pipeline`) puts the engine named in `PDFA11Y_OCR_ENGINE`
(`rapidocr`, `paddleocr`, `easyocr`, `tesseract_ocr`; setting `Settings.ocr_engine`) first in every `text_recovery`
step whose candidates contain at least two OCR engines (the chains of `baseline`, `hybrid`, `auto`); the other
candidates stay as fallbacks in their order, parameters only the old first engine accepts (`model_size`) are dropped,
and single-engine pipelines (`paddleocr`, `rapidocr`, `easyocr`) are not changed. The override is part of the pipeline
configuration and therefore of `config_hash`. Unset: the YAML chain (RapidOCR since D47). The author's machine sets
`PDFA11Y_OCR_ENGINE=paddleocr` in its `.env` (2026-11-18); the university VM leaves it unset.

## 10. Validation components

| Component | Implementation |
|---|---|
| `validation/structural.py::run_structural_checks` | Re-opens the output with pikepdf; `_Tree` indexes structure elements, MCRs, OBJRs; `_content_scan` walks content streams (incl. forms) to find painted content outside marked content; returns `CheckResult`s S01–S15 with requirement IDs of the internal catalogue |
| `validation/verapdf.py` | `discover` (binary, version, profiles), `choose_profile` (by PDF version), `run_verapdf` (subprocess, JSON report), `to_checks` (clause → requirement map) |
| `validation/stage_adapters.py::ConformanceGate` | Candidate copy with `pdfuaid:part`/`rev`; veraPDF run (`max_failures_displayed = GATE_MAX_FAILURES` = 20); keep or discard; `claim` recorded in the manifest. An accepted candidate leaves its run in `ctx.shared["verapdf_gate_run"]` (SHA-256 of the candidate, run, failure limit) |
| `validation/stage_adapters.py::VeraPDFValidator` | `_reusable_gate_run` returns the gate's run only if `reuse_gate_run` is on, the failure limit, the veraPDF version and the resolved profile match and the SHA-256 of the target equals the gate's; the raw report gets the output path in `itemDetails.name` and the validator's `profile_reason`. Otherwise `run_verapdf` runs as before (D42) |
| `validation/evaluation.py` | `load_catalogue` (`config/requirements.yaml`), `aggregate` (checks → requirement status, conflicts), `compute_metrics` (incl. `experimental_wcag3_inspired_score`) |
| `validation/ground_truth.py` | `extract_logical_structure`, `compare` (heading P/R/F1, Kendall-like order, language, counts) |

## 11. Application service, manifests, reports

`application/services.py::Service`

- `ingest`:
  - checks the header, size and page count;
  - stores the file content-addressed;
  - creates a `Document` row.
- `execute_run`:
  1. resolves the pipeline, including options such as `no_ocr`;
  2. runs the engine;
  3. aggregates checks into `evaluation_report.json`;
  4. runs the deterministic part of pdfeval on the output with the original
     (`adapters/validation/pdfeval_runner.run_pdfeval`, D40): command `PDFA11Y_PDFEVAL_CMD` or
     `pdfeval/.venv/bin/pdfeval`, no `--provider`, `PDFEVAL_*` provider variables removed (`STRIP_ENV`), working
     directory `<run>/pdfeval`, timeout `PDFA11Y_PDFEVAL_TIMEOUT_S` (900); `summarize` → `metrics.pdfeval`; artifacts
     `pdfeval_report`, `pdfeval_report_html`; off with `PDFA11Y_PDFEVAL=off` or option `pdfeval: false`; the
     `evaluate` pipeline judges its input without an original; a missing installation or error never fails the run;
  5. writes `ai_calls.json`, `manifest.json` and `execution_report.json` (section `independent_evaluation`);
  6. persists stage rows and artifacts.
- **`manifest.json` keys:** `run_id`, `pipeline`, `pipeline_hash`, `status`, `error`, `source`,
  `output_pdf_sha256`, `rerun_of`, `from_stage`, `options`, `route`, `stages`, `metrics`, `decisions`,
  `conformance_claim`, `ai`, `code` (package version, source hash), `environment` (dependency, veraPDF and Tesseract
  versions), `artifacts`.
- `execution_report.json` (`pipeline/execution_report.py`, schema 1.0) is derived from the manifest. The CLI prints
  its text form (`render_text`).
- `rerun` loads the latest snapshot at or before `from_stage` (or an edited IR) and executes the later stages.

## 12. REST API and authentication

`api/app.py::create_app`, `api/auth.py::KeyStore`; endpoint list in [api.md](api.md). `api/app.py::run_summary` builds
the short default answer of `GET /runs/{id}` (full record with `?details=true`, 2026-11-18).

- **Keys:**
  - format `pa11y_<43 url-safe characters>`; only the SHA-256 is stored;
  - sent as `X-API-Key` or `Authorization: Bearer`;
  - `PDFA11Y_API_AUTH=required` by default (`off` for local use).
- **Non-admin keys** see only their own documents, jobs and runs. They are limited to allowed pipelines (default
  `auto`, `baseline`, `hybrid`, `preserve`, `fix_metadata`, `evaluate`), runs per day, pages per document and
  requests per minute. GenAI (`allow_ai`) is on by default since D49 (2026-11-19); a key without it is refused
  pipelines with a GenAI step (403) and its runs get `deny_external_ai`.
- Key management: `pdfa11y keys create [--no-ai]|list|revoke`.
- **Own AI keys** (`_byok`, D27): header `X-AI-Key` with `options.ai_provider` (`openai`, `anthropic`, `gemini`) and
  optional `options.ai_model` (pattern `^[A-Za-z0-9._:/\-]{1,80}$`). Checks: both or neither (422), `allow_ai` (403),
  embedded worker (503). `gateway.byok_env` builds the overrides for the roles `llm` and `vlm`
  (`PDFA11Y_LLM_*`, `PDFA11Y_VLM_*` and the provider key variable); `secrets.VAULT.put(env, uses=n_runs)` returns a
  reference that alone is stored in `options.byok`. The vault entry is discarded if submission fails.
  `/capabilities` reports `own_ai_keys`; reruns with an own key are rejected (422).

## 13. Workers

`workers/worker.py`

- `WorkerPool` polls the database. A run is claimed atomically (`UPDATE … WHERE status='queued'`).
- `run_isolated` executes it in a `multiprocessing` spawn subprocess with `PDFA11Y_RUN_TIMEOUT_S` (terminate, then
  kill).
- `recover_stale` resets runs whose worker died.
- The API embeds a pool unless `PDFA11Y_EMBEDDED_WORKER=false`.
- `cli.py::_drain_with_progress` (used by `pdfa11y batch`) runs `drain` in a thread and polls the job every 2 s: `[Start k/n] <file>` and `[fertig k/n] <file>: <status in words>, <duration>` on stderr, every 60 s the running files with their last finished stage (`_last_stage`, from the names of the snapshot files, because stage records reach the database only at the end of a run). Runs that another worker of the same database took (e.g. a running `pdfa11y serve`) are awaited before the summary.
- `cli_text.py`: plain-language German terminal summaries. `run_summary_lines` (result in words, veraPDF result with
  failed rules translated by clause (`VERAPDF_DE`; the withheld PDF/UA identification, clause 5, is explained instead of
  listed), pdfeval result with requirement titles, chosen pipeline with the routing reason, GenAI use, output path; writer
  `partial` explained from `write_mapping.json`) and `batch_table_lines`. The internal requirement counts are shown only
  with `--details` (colliding IDs, L-EVAL-04). pdfeval has its own `report/summary.py` (`summary_lines`, `batch_line`).
- For runs with `options.byok`, `WorkerPool._loop` takes the environment overrides from `secrets.VAULT` and passes
  them to `run_isolated(..., env)`; `_child` sets them in its own environment and registers the key values for
  `secrets.redact`. Without a vault entry the run is marked failed with a resubmit message.
- `infrastructure/secrets.py`: `SecretVault` (reference → overrides, use count, expiry `PDFA11Y_BYOK_TTL_S`,
  default 6 h), `register`, `redact` (registered values and the shapes `sk-…`, `AIza…`, `pa11y_…`).
  `AIGateway.call` redacts every `AIError` text before it enters the ledger or reaches the adapter.

## 14. Configuration

All settings are environment variables, loaded from `.env` in the working directory (`infrastructure/settings.py`);
the template is `.env.example`. The most relevant are listed below.

| Variable | Default | Effect |
|---|---|---|
| `PDFA11Y_HOME`, `PDFA11Y_DATABASE_URL`, `PDFA11Y_STORAGE_DIR`, `PDFA11Y_CACHE_DIR` | `./var/...` | Paths |
| `PDFA11Y_MAX_UPLOAD_MB`, `PDFA11Y_MAX_PAGES`, `PDFA11Y_RUN_TIMEOUT_S`, `PDFA11Y_WORKER_CONCURRENCY` | 100, 500, 1800, 2 | Limits |
| `PDFA11Y_ALLOW_EXTERNAL_AI` | false | Consent for remote AI |
| `PDFA11Y_LLM_PROVIDER/_MODEL`, `PDFA11Y_VLM_PROVIDER/_MODEL`, `PDFA11Y_EVAL_*` | none | AI roles |
| `UNIGPT_API_KEY`, `UNIGPT_BASE_URL`, `ANTHROPIC_API_KEY`, … | – | Provider credentials (never committed) |
| `PDFA11Y_MAX_CREDITS`, `PDFA11Y_MAX_COST_USD` | unset | Budget caps per run |
| `PDFA11Y_AI_CONCURRENCY` | 2 | Parallel GenAI calls within one stage (`genai_alt_text` D43, `genai_tables` and `llm_refine` D45); with the default 2 workers at most 4 requests per uniGPT key |
| `PDFA11Y_BYOK_TTL_S` | 21600 | How long a user's own AI key waits in memory for its run |
| `PDFA11Y_VERAPDF_BIN`, `PDFA11Y_TESSERACT_BIN`, `TESSDATA_PREFIX` | PATH | External tools |
| `PDFA11Y_OCR_ENGINE` | empty (YAML chain: RapidOCR) | first OCR engine of the default chains (`rapidocr`, `paddleocr`, `easyocr`, `tesseract_ocr`) |
| `PDFA11Y_RAPIDOCR_CMD`, `PDFA11Y_PADDLE_CMD`, `PDFA11Y_EASYOCR_CMD`, `PDFA11Y_DOCLING_CMD`, `PDFA11Y_DOCLAYOUT_YOLO_CMD`, `PDFA11Y_DOCLAYOUT_YOLO_WEIGHTS` | isolated uv env | Heavy tools; `false`/`off` disables |
| `PDFA11Y_API_AUTH` | required | API keys |
| `PDFA11Y_AUTO_OUT` | `out` | CLI copy of remediated PDFs |

### 14.1 Local container (D41)

Status: implemented. Built and run on macOS (Docker Desktop, amd64 emulated); Windows/WSL and Linux hosts not tested
(L-OPS-12).

| File | Content |
|---|---|
| `Dockerfile` | Stage `uv`: `ghcr.io/astral-sh/uv:0.13.7`. Stage `base`: `ubuntu:24.04` with python3, OpenJDK 21 JRE, Tesseract (deu, eng), libgl1, libglib2.0-0t64, libgomp1, curl, unzip, gnupg. Then veraPDF 1.30.3: zip and `.asc` from software.verapdf.org; import the signing key; abort unless the fingerprint is `VERAPDF_KEY_FPR`; `gpg --verify`; run `verapdf-izpack-installer-*.jar` with the XML file; link `/usr/local/bin/verapdf`. Stage `app`: `uv sync --frozen --no-dev` for pdfa11y and `pdfeval/` (dependency layer first, then the code); smoke test `pdfa11y --help` and `pdfeval --help`; user `pdfa11y` (uid 10001); `/data` mode 1777; `HEALTHCHECK` on `/health`; `CMD pdfa11y serve --host 0.0.0.0 --port 8000` |
| `deploy/docker/verapdf-auto-install.xml` | IzPack unattended installation: target `/opt/verapdf`, only the pack "veraPDF CLI" |
| `docker-compose.yml` | Service `api`, image `pdfa11y:local`, `platform: linux/amd64`, port `127.0.0.1:8000:8000`, optional `env_file: .env`, volumes `pdfa11y-data:/data` and `./work:/work`, `restart: unless-stopped` |
| `.dockerignore` | Allowlist: `Dockerfile`, `pyproject.toml`, `uv.lock`, `.python-version`, `README.md`, `src/`, `fixtures/` (without `fixtures/external/`), `deploy/docker/`, the pdfeval project files and `pdfeval/src/`. Not in the image: `.env`, `var/`, `out/`, Test Files, experiments, caches |
| `.gitattributes` | LF line endings for `*.sh`, `Dockerfile`, the compose file, `.dockerignore` and `deploy/**`, so that a Windows checkout builds in WSL |
| `.gitignore` | `work/` (exchange folder of the container) |

Settings in the container differ from the defaults above as follows. The image sets the first five; the compose file
sets all of them except `UV_CACHE_DIR` and the `UV_*` build variables.

| Variable | Container value | Why |
|---|---|---|
| `PDFA11Y_HOME` | `/data` | database, storage, caches and models in the volume |
| `UV_CACHE_DIR` | `/data/uv-cache` | the isolated tool environments (PaddleOCR etc.) are built on first use and persist in the volume |
| `PDFA11Y_VERAPDF_BIN` | `/opt/verapdf/verapdf` | fixed install location |
| `PDFA11Y_EMBEDDED_WORKER` | `true` | one process; users' own AI keys need the embedded worker (L-OPS-07) |
| `PDFA11Y_AUTO_OUT` | `off` | CLI batches write to the folder given with `--out`, e.g. `/work/out` |
| `PDFA11Y_API_AUTH` | `off` | local use only; the port is bound to 127.0.0.1 |
| `PDFA11Y_WORKER_CONCURRENCY` | `1` | PaddleOCR (now fallback, D47) and PP-FormulaNet need up to about 13 GB RAM per run |
| `UV_PYTHON`, `UV_PYTHON_DOWNLOADS`, `UV_LINK_MODE`, `UV_COMPILE_BYTECODE` | `/usr/bin/python3.12`, `never`, `copy`, `1` | the environments use Ubuntu's Python, like on the VM |

The pdfeval hook (D40) finds `pdfeval/.venv/bin/pdfeval` at the same relative path as in a local checkout
(`/opt/pdfa11y/app/pdfeval/.venv`).

## 9a. TeX math fonts and scanned tables

- `adapters/parsing/math_glyphs.py` (D75): `repair(pdf)` / `repair_file(src, dst)`; `MATH_FONT_NAME`, `_glyph_drawer`
  (CFF or Type 1 program via fontTools), `_FlatPen`, `_raster` (64 × 64, `WINDOW` 1200), `identify` (IoU with the
  Latin Modern Math references, `DY_TOLERANCE` 120, `DY_PENALTY` 0.6), `decide` (`STRONG` 0.9/`STRONG_MARGIN` 0.1,
  `CLEAR` 0.75/`CLEAR_MARGIN` 0.2, `WORSE_BY` 0.3, `_implausible`, `EQUIVALENT`). Called by `pikepdf_parser`
  (version 1.1, `ParseParams.math_glyph_unicode`); writes `working_fonts.pdf`; Decision `parse.math_glyph_unicode`.
  Reference font `resources/fonts/latinmodern-math.otf` (see `resources/fonts/README.md`).
- `adapters/structure/tableformer.py` (D72): `TableFormerTables` (`tableformer_tables`), `TableFormerParams`
  (`min_ocr_share` 0.5, `min_rows` 2, `min_cols` 2, `min_filled_cells` 4, `timeout_s` 1200), `ocr_pages`; runner
  `adapters/external/docling_runner.py` in tables mode (TableFormer accurate on the given pages, JSON with boxes and
  cells); words placed from the own OCR spans; table creation shared with `tables.py`.
- `adapters/enrich/latex_speech.py`: upright groups (`\mathrm`, `\operatorname`, `STYLE`) read as one word (D62).
- `adapters/writer/tounicode.py`: `_type1_glyphs` reads CFF (Type1C) glyph sets; `repair_incomplete` completes
  U+FFFD entries (D63). `pikepdf_writer._retarget_toc_links` also retargets footnote-mark links (D63);
  `_remove_dead_links` drops links marked `removed` by `navigation_links` (D67, IR 1.3.0).
- `infrastructure/db.py` `KeyGrant.label` and `api/auth.py` (D70): file name per key; `engine._cache_get` replaces the
  cached file name.

## 15. Tests

**Status: removed (2026-11-29).** The pdfa11y unit tests (`tests/*.py`, incl. `conftest.py` and `fake_anthropic.py`) were deleted from the repository on the author's request; a copy is kept outside the repository. Last run before removal: 335 passed, 1 skipped (2026-11-29). `tests/Technology Testing/` and `pdfeval/tests/` remain. The description below documents the removed suite.

`tests/` (pytest; 319 tests passed and 1 skipped on 2026-11-25, about 5 minutes; unit tests run with `PDFA11Y_PADDLE_CMD=false`, `PDFA11Y_RAPIDOCR_CMD=false` and an empty `PDFA11Y_OCR_ENGINE`, so OCR falls back to Tesseract; `PDFA11Y_TEST_REAL_OCR=1` enables the real-RapidOCR regression test). Fixtures are generated by `devtools/fixtures.py`.

| File | Test functions | Covers |
|---|---|---|
| `test_pipelines.py` | 19 | Pipelines end to end (built-in list incl. `figures`), auto routing (R1, R2, R4), execution report, fallback after crash, batch/compare, batch progress messages; evidence-gated claim (substitutes disabled) and the standard-font fixture compliant with Liberation (D30); veraPDF run of the gate reused only for identical bytes, profile and failure limit (D42) |
| `test_parallel_ai.py` | 11 | Bounded parallel GenAI calls (D43, D45): result order, stop after budget/unavailable, `PDFA11Y_AI_CONCURRENCY`; with scripted gateways `genai_alt_text`, `genai_tables` (incl. revised tables on a three-page copy of `table.pdf`) and `llm_refine` (chunks of 4 blocks, different page orders per chunk) give the same IR sequentially and in parallel; budget stop; unavailable provider raised; the gateway ledger sums both attempts |
| `test_outline.py` | 3 | Outline grounding, file-name outline rebuilt from headings, grounded author outline kept (D38) |
| `test_outline_titles.py` | 9 | Bookmark titles: tilted two-line title, overprinted letter-spaced text, letter spacing with word gaps, numbers not taken for letter spacing, drop cap and hyphenation, smaller text dropped, closing quote, text on a curve, plain heading unchanged (D39) |
| `test_pdfeval_hook.py` | 3 | pdfeval after every run with a fake command (no `--provider`, `PDFEVAL_*` removed, working directory, metrics, artifacts, execution report, compare row), switched off and missing command never fail the run, real pdfeval on a fixture (skipped without `pdfeval/.venv`) (D40) |
| `test_writer_tabs.py` | 2 | `/Tabs` values outside the file's PDF version replaced by `/S`; valid values on pages without annotations kept (D36) |
| `test_ua_fixups.py` | 13 | Each deterministic PDF/UA repair (including painting operators without a path and embedded-file names) |
| `test_ir.py` | 9 | IR validation, JSON round trip, migrations |
| `test_navigation.py` | 12 | Cross-reference, TOC and URL links (slug hyphens); existing TOC links retargeted; brochure TOC with leading page numbers; pages visually unchanged; URL split into touching runs on one line |
| `test_tagging.py` | 7 | Content tagging, glyph-level split (pixel-identical rendering), MCID/ParentTree |
| `test_litellm_provider.py`, `test_unigpt_provider.py` | 7, 6 | Provider clients against local HTTP stand-ins |
| `test_api_auth.py`, `test_api.py` | 5, 2 | Keys, grants, quotas; API flow |
| `test_api_byok.py` | 4 | Own AI keys: validation (403/422/503), key used by the run and found in no stored file, worker without the key, redaction |
| `test_external_structure.py`, `test_external_ocr.py` | 5, 6 | Region grounding, external tool adapters (stubbed commands; RapidOCR command, pins, language code and model size; `PDFA11Y_OCR_ENGINE` reorders only default OCR chains; regression for GPT.pdf p. 13: runner settings, opt-in real RapidOCR lines) |
| `test_formulas.py`, `test_offpage.py`, `test_word_spaces.py`, `test_xycut_narrow.py` | 10, 3, 9, 3 | Formula matching, labels, speech, rollback on crash; candidate pages for PP-DocLayout (D45); photo-like Figures and arrow-only pages are no candidates, white share of a rendered Figure (D50); a Figure outside the page breaks neither the white share nor the alt-text stage; operator glyphs of the same line join an inline formula (D51); text and images outside the visible page become an artifact, crop box as visible area (D51); chart grids are no tables (D54); word spaces as ActualText with all guards, real space characters recorded by the layout stage (D52); narrow gutters between running text, not under a larger title or for label/value rows (D53) |
| `test_footnotes_rebuild.py` | 2 | D55: footnote → Note with Lbl, Link with /Ref both ways, Note /ID in the IDTree; small-print numbered list without marks stays no Note |
| `test_running_title.py` | 4 | D57: footer text without the page number becomes the title; at least half of the pages; copyright, URL, short names, chapter labels and dates rejected; only Pagination artifacts |
| `test_running_line.py` | 4 | D58: a single footer “title + page number” on a one-page document becomes Pagination and gives the title; number first; codes with a leading zero, years, sentence ends and table rows in the band are not running lines; a line touching the body or with a larger font is not |
| `test_glyph_runs.py` | 2 | D59: an outlined equation and its number form one Figure; switch off, three glyphs, glyph-large shapes and the header band give none; two equations stay separate |
| `test_genai_title.py`, `test_dead_links.py`, `test_layout_paragraphs_lists.py` | 7, 1, 4 | GenAI title with grounding check, generic labels and scanner identifiers (D65, D66, D71); dead links in excerpts retargeted or removed (D67); first-line indents, centred lists, key figures, heading guard for LLM proposals (D68, D77) |
| `test_tableformer.py`, `test_strikethrough.py`, `test_math_glyphs.py`, `test_ai_availability.py` | 2, 2, 2, 2 | TableFormer cells on OCR pages (D72); struck-out text and LineThrough Spans (D74); TeX math glyph Unicode by shape, incl. the real page of `01030000000029.pdf` (D75); availability probe retried, cached, 401 not retried (D76) |
| `test_router_figures.py` | 6 | D56: R2c chooses `figures` for captions or large images with a VLM; R4 without VLM or figures; R3 for scans; R2 keeps priority; `figures` = baseline steps + the two figure steps |
| `test_ua2.py` | 5 | PDF/UA-2 conversion |
| `test_genai.py` | 26 | GenAI adapters against a scripted Anthropic stand-in (`fake_anthropic.py`); pixel/0-1000 box conventions, table regions with rule cells, author artifacts in form XObjects, OpenAI/Gemini request parameters; vector logo candidates (VLM confirmation, decorative, baseline, not over photos); figure content reservation; alt text language (D29: detection, prompt language, translation, Figure `/Lang` fallback, wrong catalog `/Lang`, language in the image-first prompt); LLM tables (D31: accepted with a ruling cue; without cue not sent (cue first) or, with `cue_first: false`, rejected after the call; rejected with an unknown ID; an existing grid table revised to two header rows); long descriptions (D32: agreement rules, strips; only agreed chart values appended) |
| `test_footnotes.py`, `test_fonts.py`, `test_layout.py`, `test_langdetect.py`, `test_contrast.py` | 3, 8, 2, 7, 4 | Footnotes, font repairs (CIDSet, incomplete ToUnicode of Type 1 fonts, standard fonts → Liberation: form appearance with a shared `/DR` font, differing width not substituted, StandardEncoding kept), layout, language (mixed-language paragraph → Spans, D33; cover title, D35; contradicted catalog `/Lang` replaced, short text keeps it, D37), contrast (repair colour, pale text recoloured and restored, colour-space pages skipped, D34) |

pdfeval has its own suite (`pdfeval/tests`, 158 tests passed on 2026-11-25). Tests that use AI providers use local
stand-ins; no test calls a real model.
