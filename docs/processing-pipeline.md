# Processing pipeline

Status: 2026-11-08. This document describes each processing stage as implemented. The engine and YAML mechanics are
in [architecture.md](architecture.md) and [pipelines.md](pipelines.md); data structures in [ir.md](ir.md).

## 0. Classes of operations

Throughout this document every operation is labelled with one of four classes. The distinction matters for
reproducibility (same input → same output?) and for the thesis question where GenAI adds value.

| Class | Meaning | Reproducible | Examples |
|---|---|---|---|
| **Deterministic** | Follows from the PDF specification or exact data; no estimation | yes | ParentTree construction, ToUnicode from a font `cmap`, removing `/CIDSet` |
| **Heuristic** | Hand-written rules with thresholds that estimate document semantics | yes (same code + parameters) | heading detection by font size, XY-cut reading order, caption regexes |
| **Learned (non-generative ML)** | Trained models with fixed weights, run locally | yes in practice (CPU inference) | RapidOCR/PaddleOCR (PP-OCRv6), PP-DocLayout, PP-FormulaNet, lingua, Tesseract LSTM |
| **GenAI** | LLM/VLM generating free text or structured proposals | no (sampling; models change server-side) | alt text, LLM structure refinement, formula LaTeX via VLM, semantic evaluation |

GenAI output is never written directly: every proposal is validated against a JSON schema, grounded to existing IR
primitives, and applied only above a confidence threshold. Rejected proposals are recorded as `Decision`s
([architecture.md](architecture.md), section 4.1).

## 1. PDF parsing (`parse`, optional `text_recovery`)

**Objective.** Read the document without modifying it and decide which pages need text recovery.

**Input / output.** Source PDF (read-only copy) → `DocumentIR` with `source`, `metadata`, `fonts`, `pages[]` (size,
rotation, boxes, annotations, page features), `tagging`, `profile`, and the existing structure tree as
`original_elements`.

**Approach** (`adapters/parsing/pikepdf_parser.py::PikePDFParser`, deterministic):

1. Open with pikepdf; record SHA-256, PDF version, page count, encryption, producer.
2. Read metadata (Info + XMP title, language, `pdfuaid`, `DisplayDocTitle`, outlines) and fonts (subtype, embedded,
   ToUnicode, pages).
3. Read the existing `StructTreeRoot` (if any) into `original_elements`, resolving MCIDs per page and the ParentTree
   (`_read_structure`).
4. Run one grounded pdfminer pass (`grounded.iter_page_primitives`) for page features: visible and invisible
   (render mode 3) characters, image coverage, existing MCIDs, text not covered by marked content.
5. Classify pages: `is_scanned` = image coverage ≥ 0.5 and fewer than 10 visible characters; `needs_ocr` =
   scanned and fewer than 10 invisible characters (parameters `scanned_image_coverage`, `min_visible_chars`).
6. Assess the existing tree (`_check_parent_tree`): `usable` only if the ParentTree maps every MCID back, no content
   MCID is unreferenced, no tree MCID is dangling, ≥ 99 % of text pages carry MCIDs, no visible glyph is outside
   marked content, there are structure elements, and no non-standard role lacks a RoleMap entry. Every failed
   condition is stored in `tagging.problems`.
7. Profile: `category` = born_digital / scanned / mixed / empty.

**Text recovery** (`when: needs_ocr`, learned): the default chain is `rapidocr` → `paddleocr` → `tesseract_ocr` → `none`
(D47). `PDFA11Y_OCR_ENGINE` moves another engine to the front per machine (e.g. `paddleocr` on the author's Mac).

- RapidOCR (PP-OCRv6 medium on ONNX Runtime, `model_size: medium`; no downscaling, no text-line classifier),
  PaddleOCR (PaddleOCR 3.7.0 default models, the same PP-OCRv6 medium) and EasyOCR return text lines with boxes from an
  isolated process. RapidOCR is about 7 times faster on the university VM because Paddle runs there without oneDNN
  (R-24); the PP-OCRv5 mobile detector was rejected because it splits lines (technology-benchmark.md §15).
- Tesseract returns TSV word boxes.
- In all three cases pdfa11y writes the invisible text layer itself (`adapters/ocr/text_layer.py::add_text_layer`):
  - an embedded glyphless TrueType font as Type0/Identity-H, so `.notdef` is never used;
  - ToUnicode 1:1;
  - render mode 3, font size = box height, `Tz` scales the word to the box width;
  - a real space after every word.
- The result is a new **working PDF**; the original operators stay untouched.
- If an engine is missing or crashes, the engine falls back to the next candidate and records `adapter_crashed` or
  `capability` decisions.

**Interactions.** Parse features drive the `needs_ocr` condition, the router (R0, R1, R3) and the `preserve` path
(only a usable tree can be preserved).

**Errors and limitations.**
- Password-protected files raise an error.
- OCR on rotated scanned pages is unsupported.
- The scanned-page threshold is a heuristic: pages with a full-page image and a few words are classified as scanned.

**Configuration.** `ParseParams`; OCR `dpi`, `lang` (Tesseract language codes; `deu+eng` default); `--no-ocr`.

**Accessibility relevance.** PER-19 (real, Unicode-mappable text); without a text layer no structure can be built.

## 2. Layout and feature extraction (`layout`)

**Objective.** Turn every painted object into a grounded primitive with geometry and style.

**Input / output.** IR + working PDF → per page `spans` (word level), `lines`, `graphics`, `regions`,
`content_digest`, `layout_rotation`.

**Approach** (`adapters/layout/grounded.py`, `pdfminer_layout.py::PdfminerGroundedLayout`):

1. **Grounding (deterministic).**
   - pikepdf parses the content stream into an operator list.
   - pdfminer's interpreter is driven with exactly that list (custom `_Interpreter`/`_Device`).
   - Every glyph, image, path and shading carries the index of the operator that painted it.
   - For text-showing operators, the glyph's position inside the operands (TJ element, byte offset) is kept as
     `OpCharMap`.
   - A SHA-256 digest of the operator list is stored for the writer.
2. **Spans (heuristic).** Glyphs are grouped into word spans at a gap of 0.18 em (`word_gap_em`). Each span records
   `op_index`, `char_start`/`char_end`, font, size, bold/italic (font-name regexes), `existing_mcid`,
   `in_form_xobject`, `invisible`, `unicode_ok`.
3. **Lines (heuristic).** Spans with ≥ 50 % vertical overlap form lines (`line_overlap`).
4. **Regions and columns (heuristic).** Recursive XY-cut (`xycut.py`). A vertical gutter of at least 1.2 em
   (`col_gap_em`) is preferred over horizontal cuts, so columns are not interleaved. The leaf order is the base
   reading order.
5. **Rotation.** Pages whose glyphs are mostly perpendicular are analysed in unrotated user space (decision
   `layout.unrotated_space`).
6. **Existing structure.** Original elements are grounded to spans via MCIDs (`_ground_original_structure`).

**Errors and limitations (observed).**
- Line building can join words across a narrow gutter (< 1.2 em). XY-cut then finds no column gap: Erstsemester page 8
  (T6b, D23).
- Vertical text is read as single letters in reverse order (Erstsemester page 32, T6b).
- Missing space characters in the source cannot be recovered (UND-03-D2, D23).

**Accessibility relevance.** PER-09 (reading order), PER-19, and the precondition for every tag.

## 3. Document structure analysis (`structure`)

**Objective.** Propose a logical structure (roles, nesting, order) that refers only to existing primitives.

**Input / output.** Layout IR → `elements{}` + `root_id` (Document root; artifacts as children of the root in the IR,
never emitted as structure elements).

### 3.1 Rule-based (`rule_based`, heuristic; default in baseline and hybrid)

Sequence in `_Analyzer.analyze`:

1. **Artifacts.**
   - Text and graphics drawn completely outside the visible page area (crop box within the media box) become one
     Layout artifact per page, before every other rule (`offpage_artifacts`, D51).
   - Ruled grids that are charts (>= 12 cells, >= 70 % empty, numbers only) are not tables (`chart_table_filter`, D54).
   - After the tree is built: small-print paragraphs in the footnote area that start with a superscript number, or a
     number with exactly one superscript mark above, become Note + Lbl (`footnotes`, D55).
   - Lines in the top/bottom 7 % band (`margin_ratio`) that repeat on ≥ 2 pages (digits normalised) or match a
     page-number pattern become `Pagination` artifacts. Since D58 also a single "running title + page number" line
     (number of 1-4 digits at start or end, no leading zero, no year; 1-12 words; at most two lines in that band;
     font ≤ body size; gap to the body ≥ one line height), even on a one-page document (`running_line_artifacts`).
   - Text the author marked as `/Artifact` inside a Form XObject stays an artifact.
   - Margin graphics, repeated images and background shadings become artifacts.
2. **Tables.**
   - Ruled tables from pdfplumber (lines strategy) with row/column spans.
   - Header row = first row with all cells bold, or a ruled-background first row.
3. **Figures.**
   - Raster images above `min_figure_area_ratio` (0.4 % of the page).
   - Vector clusters of ≥ 4 paths and ≥ 2500 pt².
   - **Glyph runs** (D59, `vector_glyph_runs`): smaller clusters whose paths are all glyph-sized (height ≤ 1.6 ×,
     width ≤ 2.5 × body size) are joined along a line (vertical overlap ≥ 50 %, gap ≤ 3 × body size). A run with
     ≥ 4 paths, at most a third straight lines, width ≥ 2 × and height ≤ 3.5 × body size, no text inside and outside
     the header/footer band becomes a Figure (`rule:vector-glyph-run-figure`). Typical case: a display equation drawn
     as outlines; before D59 each glyph became a Layout artifact and the equation was lost. The Figure on white
     makes the page a formula candidate (D45/D50), so `formula_recognition` can turn it into a Formula.
   - **Vector logo candidates** (only with `vector_logo_candidates`, which `llm_refine` sets in `hybrid`): a cluster
     with fewer paths but ≥ 2500 pt², < 60 % of the page, not a line, not over a raster image (≥ 10 % overlap), and a
     path of ≥ 16 operators (an outlined logo; a rule or border has 1-5) becomes a candidate Figure without text and
     without caption. `genai_alt_text` keeps
     it only if the VLM returns an alt text with confidence ≥ 0.7 and does not call it decorative; otherwise, and
     when no VLM step ran, it is written as the artifact it was before (`pikepdf_writer._revert_unconfirmed_candidates`).
   - A cluster absorbs at most 150 characters of text (`FIGURE_MAX_LABEL_TEXT`), so body text stays reflowable.
4. **Segmentation.** Lines are grouped into blocks.
5. **Classification.**
   - **Headings:** at most 3 lines and 160 characters, and either font size ≥ 1.12 × body size or (≥ 90 % bold, size
     ≥ 0.95 × body, no sentence-final punctuation). Text starting with a list marker counts as a heading only if it
     is numbered like "2.1" or larger than body text. Levels are ranked by
     (size, bold), with numbering depth ("2.1.3") as tie-breaker. Then normalised: first heading H1, no skipped
     levels; every heading is at most one level below the previous one, so a run H1, H4, H4, H4 becomes H1, H2, H3, H4
     (L-SEM-23; the D38 stack rule was reverted, R-25). Styles larger than the first heading's all become H1; within
     a run of consecutive headings (no other block in between), one of these headings whose font is at most 0.9 × the
     size of the run's larger heading becomes H2 (D48; GPT.pdf p. 13: "SCANNED DOCUMENT PAGE" 3.3 ×, "Research note"
     2.3 × body size).
   - **List items:** bullets (including PUA/Wingdings code points), enumerators, bare numbers. Nesting comes from the
     marker x-position.
   - **Captions:** "Figure/Abbildung/Tabelle N" patterns.
   - **TOC entries:** dot leaders + page number, at least 3 entries; or (brochures) lines that start with a page number
     and carry an internal link of the source, at least 3 on the page and the majority of the block
     (`toc_linked_entries`). A numbered line then starts the next TOCI.
6. **Continuations.** Paragraphs split across columns or pages are merged (`merge_continuations`).
6b. **Blocks** (D44): display lines (bold, or ≥ 1.25 × body size) of the same size continue a block up to
   1.0 × font size (body text 0.45), except numbered headings and lines ending with ":"; a line that starts like a
   list item continues a wrapped paragraph (full previous line, no sentence end, same left edge); an item marked with
   a number, letter, dash or asterisk without a neighbouring item of the same kind (same indent, or the previous/next
   number on this or a neighbouring page) is text.
7. **Captions** are associated with the nearest figure or table: per page, all caption–object pairs within
   4 × body size are assigned in order of increasing distance (ties in reading order), each caption and object at
   most once (since 2026-11-16; before, captions took the nearest *free* object in reading order, so a caption-like
   title above a chart could push the real caption below it onto a decorative dot strip, GPT.pdf p. 5). A caption
   without an object stays a standalone Caption.
8. **Tree building.**
   - One reading-ordered stream per page.
   - `Sect` per heading (`sections: true`).
   - `L > LI > Lbl/LBody`; `TOC > TOCI`; `Table > TR > TH/TD`.
9. **Links.** Link annotations become `Link` elements over the covered words (OBJR in the writer).
10. **Remaining content** and the reading order indices are assigned (`tree_ops.assign_reading_order`).

Every element carries `Provenance` (`rule:<name>`) and `Evidence`, so errors can be attributed to rules.

### 3.2 Existing tags (`existing_tags`, deterministic; preserve)

- **Precondition.** Copies `original_elements`; fails (exit code 2 in the CLI) if no tree exists or
  `tagging.usable` is false (`require_usable`).
- **Verified improvements:**
  - generic roles are upgraded only where the rule-based analysis matches the same MCID content (overlap ≥ 0.95);
  - empty P (MCIDs but no text or children) become artifacts;
  - a first table row becomes TH when the layout probe sees ≥ 70 % header-styled cells;
  - decorative Figures become artifacts only at confidence ≥ 0.8.
- **Uncovered text** is reported (`structure.untagged_in_existing`, PER-06), not re-tagged.

### 3.3 LLM refinement (`llm_refine`, GenAI; hybrid)

1. Runs the rule-based analysis without sections.
2. Sends the top-level P, Caption and heading blocks in chunks of ≤ 120 to the `llm` role. Each block is sent as
   `id | page | position | size | bold | role | text`, fenced as untrusted content.
3. The model may change roles and propose a per-page order:
   - **Role changes** are accepted at confidence ≥ 0.7.
   - **Orders** are accepted only if they are a permutation of **all** top-level blocks of that page (including
     figure, list and table groups) and have confidence ≥ 0.7.
4. A failed chunk keeps the rule result (`llm.refine.chunk_failed`).
5. Sections and heading levels are normalised afterwards.
6. **Parallel chunks (D45):** all chunk requests are built first (a request depends only on the rule result of its own
   chunk), sent with up to `PDFA11Y_AI_CONCURRENCY` calls at a time and applied in chunk order.

Answer format: gemma-4-31B-it often returns `blocks` as an object keyed by ID instead of a list; the gateway then
sends one corrective second request (343 of 656 local refine calls until 2026-11-16, L-OPS-15). Accepting the first
answer after a lossless conversion was tried and not adopted (D45). An experimental option `answer: changes`
(refine-1.1) asks only for corrections: 60–80 % shorter step, no second attempts, but pdfeval Q 0.835 → 0.827 on five
documents, so it is not the default (D46).

Measured on the benchmark corpus:
- 98 of 110 order proposals in `fh_hybrid` were rejected as non-permutations
  ([technology-benchmark.md](technology-benchmark.md), 8.3).
- **Hypothesis, untested:** the prompt shows the model only the P/Caption/heading blocks of a chunk, but asks it to
  order all blocks of the page.

### 3.3a LLM table structure (`genai_tables`, GenAI; hybrid, D31)

The rules find only tables drawn with lines in both directions (pdfplumber `lines/lines`). `genai_tables` runs after
`llm_refine`:

1. **Candidate pages** (no AI): a page with an existing Table, a caption "Table/Tabelle N", a scanned page with an OCR
   text layer, or ≥ 3 heights at which ≥ 2 text segments stand side by side. **Cue first** (since 2026-11-13,
   `cue_first: true`): a page of the last kind is sent only if a ruling line or fill spans ≥ 60 % of one of its
   side-by-side bands within 14 pt (`cue_band_tolerance_pt`); without such a cue every proposal would be rejected in
   step 3 anyway. On the stored IRs of the 12 Test Files this leaves 36 of 99 pages (all GPT.pdf table pages); in the final regression 39 pages were sent for 14 documents.
2. **One `llm` call per candidate page** (`tables-1.0`, text only; `use_image: false`): the page's text segments
   (words of a line, split at gaps > 1.2 × font size) with IDs and 0-1000 boxes, fenced as untrusted content. The
   model returns tables whose cells list segment IDs, with header flags, colspan and rowspan. The requests of all
   candidate pages are built first and sent with up to `PDFA11Y_AI_CONCURRENCY` calls at a time; the answers are
   applied in page order (D45).
3. **A new table is accepted only if:** IDs exist and are used once; ≥ 2 rows and columns; confidence ≥ 0.7; ≥ 1 data
   cell; rows top to bottom and cells left to right; all text comes from P, Span, LI, Lbl or LBody (never headings,
   links, captions, figures, artifacts); and a **drawn cue** exists: a ruling line or fill spanning ≥ 60 % of the
   table width, a "Table/Tabelle N" caption within 40 pt, or a raster image under the table (scan).
4. **An existing rule table is revised only if** the proposal covers exactly its text, has the same number of rows,
   and keeps every header position of the rule version; then header cells and merged cells change
   (`genai.table.replaced`); an identical proposal is `confirmed`.
5. Applying a table moves the spans from their paragraphs into TR/TH/TD (Scope Column for header rows, Row
   otherwise; `header_ids` from the column and row headers), drops emptied P/list elements, and makes a directly
   preceding "Table N" paragraph the table's Caption. Every proposal is a Decision (`genai.table.accepted|rejected|
   replaced|confirmed`). A failed page keeps the rule result; the step is optional.

Measured (GPT.pdf, 2026-11-12, one run): all 5 reference tables, cell accuracy 1.0, header F1 1.0, merged cells 2/2,
no false positive (technology-benchmark.md §14 and D31).

### 3.4 Region-based structure (external tools, VLM)

`adapters/structure/regions.py::build_from_regions` maps typed regions from OpenDataLoader, Docling, DocLayout-YOLO,
PP-DocLayout or the VLM (`vlm_page_structure`) onto pdfa11y lines:

- **Matching:** geometric overlap **and** text similarity (`SequenceMatcher`); tables are taken from the
  deterministic extractor.
- **Order and levels:** detectors without reading order are ordered by XY-cut; heading levels are normalised.
- **Ownership:** every span has one owner. Matched rule tables and the rule pass's artifacts for author-marked
  /Artifact text in form XObjects are reserved before the other regions are built (R-09, R-12 in
  [limitations.md](limitations.md)); lines no aligned region covers become a low-confidence P.
- **Fallback:** pages without a result fall back to the rule-based structure.
- **Alt text language (`vlm_page_structure`, D29):** the page prompt (`page-1.2`) names the document language
  (catalog `/Lang` unless clearly contradicted (D37), else lingua over the page text, Decision `vlm.prompt_language`); the VLM's figure alt texts then
  pass the same language check as in `genai_alt_text`.
- **Benchmark:** all region-based sources lost against `rule_based` on dev (5.1 in the benchmark; measured before
  R-09/R-12, see L-EVAL-10). With claude-opus-5-5 or gpt-5.5 the VLM path reached T 0.958/0.957 against hybrid 0.971
  and the best reading order on the reference documents (TB 13).

**Limitations of stage 3.** See [limitations.md](limitations.md):
- borderless tables;
- complex table headers;
- heading-level offset against reference documents (title as H1);
- notes and bibliography not structured in rebuild mode;
- the T-score does not detect lost tables (ISCED).

## 4. Semantic tagging and enrichment (`enrich`, chain)

**Objective.** Add the semantic attributes that structure alone does not give: language, title, alternative texts,
formula semantics, navigation.

| Step | Class | What it does | Condition |
|---|---|---|---|
| `rule_semantics` | heuristic + learned | Document language: catalog `/Lang`, replaced by the detected language when lingua contradicts it with confidence ≥ 0.9 over ≥ 50 words of running text (D37); otherwise detection (lingua, restricted to expected languages; stop words as fallback; ≥ 0.35, or the best match with a warning from 8 words); passage `Lang` from 6 words at confidence ≥ 0.9; paragraphs whose lines are in different languages are split into Span children with `/Lang` when each run is confirmed (D33); title from metadata > cover display text (+ adjacent subtitle, D35) > first H1 (rejected if it mixes sizes > 1.5×) > largest line on page 1 > text of a running header or footer (a Pagination Artifact on ≥ 50 % of the pages, 3–20 words (4–20 before D58), page numbers removed, no copyright/URL/date/page or chapter label; D57) > file name, generator placeholders ("Untitled", "Microsoft Word - …", file names) rejected; caption-derived alt text (`alt_text_fallback: caption`, flagged `needs_review`); very small or repeated images → artifact | always |
| `contrast_repair` | deterministic | Text below 4.5:1 (3:1 large) against a uniform rendered background gets a colour moved away from the background (smallest mix with black/white); the writer sets it before the text operator and restores the original after it; not repairable cases reported (D34) | baseline, hybrid, image_first (optional) |
| `formula_recognition` | learned (+ GenAI in hybrid) | PP-DocLayout finds formula boxes, only on pages with a Figure, a math font or a non-ASCII math character (`candidate_pages_only`, D45), since D50 without Figures that render mostly non-white (`photo_white_min` 0.5) and without pages whose only math characters are arrows (`skip_arrow_only`); boxes are matched to Figures or to text inside the box; LaTeX from the VLM (hybrid) or PP-FormulaNet (baseline); with `cross_check: true` both are compared and a disagreement is flagged (`enrich.formula_disagreement`), off in hybrid since D50, where PP-FormulaNet runs only if the VLM fails; `/Alt` from the VLM or the deterministic reader `latex_speech.py` (end markers for compound fractions and roots, D60); MathML via latex2mathml; labels "(1) …" become the formula's Caption; inline formulas (detector confidence ≥ 0.75) become Formula children of the P; since D51 they also take words of the same layout line, and math-font operator glyphs overlapping the box by ≥ 15 %, whose centre lies in the box (`inline_tolerant`) | `maybe_formulas` (figures > 0 or math-font characters > 0; since D51 also fonts whose name contains "math") |
| `genai_alt_text` | GenAI (pipelines `hybrid`, `preserve`, `figures` (D56)) | For each Figure: page render + crop + surrounding text (a Figure drawn completely outside the visible page is not sent and gets the warning `enrich.figure_outside_page`, since 2026-11-20) → `{decorative, alt_text, figure_type, confidence, rationale}`; author alt text is never overwritten (`overwrite_existing: false`); caption-derived alt is replaced; decorative only at confidence ≥ 0.85; below 0.5 nothing is applied. The prompt names the document language. **Language check (D29):** an accepted alt text of ≥ 4 words that lingua assigns to another language with confidence ≥ 0.9 gets one text-only translation request (`alt-lang-1.0`); the translation is used only if lingua no longer sees another language and it is at most twice as long (+40 characters); otherwise the alt text stays and the Figure gets `/Lang` of its language. If the alt text is in the language of the page text and only the catalog `/Lang` differs, nothing is translated (Figure `/Lang` only). **Parallel requests (D43):** all requests are built first in document order, from the structure before this step; up to `PDFA11Y_AI_CONCURRENCY` (default 2) calls run at the same time; the answers are applied in document order | `has_figures` |
| `genai_long_description` | GenAI | Complex figures only (D32): VLM classifies grid / chart / flow / simple; two readings with different framings (grid: 4 and 6 strips, header repeated; chart, flow: 2 % and 12 % margin); only facts on which both agree (labels also checked against a text layer); text composed by the code in the document language and appended to /Alt ("Einzelheiten: …"); dropped facts announced; Figure `needs_review`; ≥ 3 facts or no change | `has_figures` (hybrid, preserve) |
| `navigation_links` | heuristic | URLs split into two touching runs on one line are joined (2026-11-21). Footnote marks recorded by the structure stage are linked to their Note, with /Ref both ways (D55). Invisible links (no border, no appearance stream) for cross-references ("Kapitel 3.2", "Abbildung 4"), TOC lines and plain URLs/e-mails; only unique targets; skipped and unresolved candidates are counted. TOC entries that the source already links are not linked again: the link is marked with its heading, and the writer corrects its destination when it lies on another page, is a whole-page destination or is not between 2 pt below and 36 pt above the heading's top (own rule; PAC's tolerance is unpublished); TOC leaders `...` and `. . .` (since 2026-11-10) | always (optional) |
| `word_spaces` | heuristic | `/ActualText` = glyph text plus spaces for text blocks whose word gaps have no space character, only when exact (D52; conditions in `adapters/enrich/word_spaces.py`) | baseline, hybrid; optional |

**Accessibility relevance.**
- PER-01/02 (alt text), PER-03 (decorative), PER-14 (formulas), UND-01 (language), OPE-04 (title).
- OPE-05/OPE-07 (navigation, links). The links are beyond conformance (D13).

**Limitations.**
- Without a VLM, figures without caption keep no alt text; this is the most frequent remaining veraPDF failure
  (7.3).
- Formula detection runs on every document with figures (cost: median +25 s in the baseline).
- Spoken formula text from rules is unambiguous rather than natural.

## 5. Structure tree construction and reading order (`write`)

**Objective.** Write a tagged PDF whose marked content corresponds exactly to the IR.

**Input / output.** IR + working PDF → `output.pdf`, `write_mapping.json`.

**Modes** (`WriterParams.mode`):
- `rebuild`: existing MCIDs and tags are replaced.
- `preserve`: the existing tree is kept; only grounded changes to existing elements are applied.
- `metadata`: document level only.
- `auto`: preserve when ≥ 90 % of elements come from the existing tree.

**Rebuild sequence** (`pikepdf_writer.py::_rebuild`, deterministic):

1. **Claims.** Per page, the claims are derived from the IR content references, the only source of grounding.
2. **Verification.** Per-glyph byte maps are re-derived and their alignment with the IR is verified. A digest
   mismatch raises `GroundingError`.
3. **Content stream rewrite** (`content_tagger.tag_page`):
   - every painting operator ends up in exactly one marked-content sequence, either a structure MCID or `/Artifact`
     with type/subtype;
   - sequences never cross `q/Q`, `BT/ET`, `BX/EX` or existing `BMC/BDC/EMC`, and never start inside a path object
     (D4);
   - shared text operators are split at glyph level for simple and Identity-H/V fonts (D3); otherwise the majority
     owner takes the operator and a warning is recorded.
4. **Structure elements** in reading order, with:
   - `/Alt`, `/ActualText`, `/Lang`;
   - Figure `/BBox`;
   - table attributes (Scope, ColSpan, RowSpan, Headers) and list attributes (`ListNumbering`).
5. **ParentTree** (page arrays indexed by MCID, plus annotation keys), OBJR for links and annotations.
6. **Remaining annotations** (non-link, widgets) are tagged as `Annot`/`Form` or attached to the Document.
7. **Document level** (in all modes; in `PikePDFStructWriter.run` it runs after `footnotes` and `ua_fixups` of
   stage 6 and before `ua2`):
   - `MarkInfo`, `Lang`, XMP/Info title, `DisplayDocTitle`;
   - `Tabs /S` on pages with annotations and on pages whose `/Tabs` value is not defined for the file's PDF
     version (PDF 2.0 `/A`, `/W` in a 1.x file; D36);
   - bookmarks from headings (multi-page) when the document has no outline, or when fewer than 50 % of its
     resolvable bookmarks are grounded: a bookmark is grounded if ≥ 60 % of its title words occur on its target page
     or a neighbouring page (D38; file-name bookmarks of merged PDFs are not); the title is rebuilt from the
     heading's spans (D39: content-stream order where the given order interleaves text runs, overprint duplicates and
     text below 0.75 × the dominant size removed, letter spacing, drop caps and line-end hyphenation joined; Decision
     `writer.bookmark_titles`); the structure tree is not changed;
   - removal of `/CIDSet` (not for PDF/A-1).

**Reading order** in the output is the order of structure elements in the tree, i.e. the IR order from stage 3
(XY-cut, rule tree building, optional LLM permutation, or the existing tree in preserve).

## 6. Accessibility remediation (inside `write`)

Repairs on the written object graph. Each is deterministic, targets one veraPDF/Matterhorn condition, changes nothing
visible, and is counted in `write_mapping.json`.

| Module | Repairs (rule) |
|---|---|
| `ua_fixups.py` | LI children into LBody (7.2-20); short table rows completed by geometry or ColSpan (7.2-42/43); TH Scope (7.5-1); skipped heading levels closed up (7.4.2-1); annotation `/Contents` (7.18.1-2, 7.18.5-2); optional-content names (7.10); Type 1 `/CharSet` removal (7.21.4.2); `.notdef` references removed with an equal TJ offset (7.21.8); missing font programs embedded from a same-family subset or an installed font with the same PostScript name, if widths match and `fsType` allows (7.21.4.1); non-embedded standard fonts (Helvetica, Times, Courier and their Arial/Times New Roman/Courier New names) get a Liberation subset only if every shown glyph keeps its advance width within 1/1000 em (D30); Wingdings/Symbol PUA → Unicode (UA-2 8.4.3); Caption placement (UA-2 8.2.5.27); single Document root (UA-2 8.2.5.2); P around Hn; orphan MCIDs in Form XObjects; `/F` and `/UF` of embedded-file specifications completed from each other (7.11-1); path-painting operators without a current path removed (ISO 32000-2 8.2, PAC "operator not allowed in this current state"), with a marked-content sequence without MCID that held only them |
| `tounicode.py` | ToUnicode CMaps for Identity-encoded TrueType CID fonts and simple fonts. Sources in order: font `cmap`, `post` glyph names, Mac standard order. The last is accepted only if OCR of the rendered glyphs agrees ≥ 0.85 (7.21.7). Simple Type 1 fonts whose existing ToUnicode misses codes are completed from their glyph names (`/Differences` or the program's built-in encoding), only for glyphs present in the embedded program; names outside the Adobe Glyph List only from `TEX_GLYPH_UNICODE` (wasysym faces), others reported (since 2026-11-10) |
| `footnotes.py` (preserve) | `Lbl` for the note number, Link + `/Ref` from the reference mark to the Note, one Note per footnote; in rebuild the structure stage and `navigation_links` do this in the IR (D55), the writer sets `/Ref` from `ref_ids` |
| `ua2.py` (PDF 2.0 input) | Namespaces and `/NS`; RoleMap resolution; Note → FENote; structure destinations `/SD`; TOCI `/Ref`; MathML associated files for formulas |
| `conformance_gate` (separate `write` step) | Adds `pdfuaid:part` 1 or 2 (rev 2024) to a candidate copy, keeps it only if veraPDF reports zero failures for that copy |

**Implication.** These repairs explain most of the step from "tagged" to "veraPDF-compliant" for born-digital
Office exports. They do not establish semantic correctness.

## 7. Validation and evaluation (`validate`, and pdfeval)

Validation runs on the **output PDF**, never on the IR.

| Step | Class | What it checks |
|---|---|---|
| `structural_checks` | deterministic | S01–S15 (independent re-parse): tree and MarkInfo, roles, MCID/ParentTree/OBJR round trip, all content tagged or artifact (+ plausibility of the artifact share), Figure alt, heading hierarchy, paragraphs, lists, tables, annotations/links, language, title, fonts, bookmarks, text on image pages |
| `verapdf` | deterministic | Official rules; profile `auto` = ua1 for PDF 1.x, ua2 for PDF 2.0; `wt1a`/`wt1r` on request; clause-level evidence. If `conformance_gate` accepted its candidate, the output is that candidate: the step then reuses the gate's veraPDF result instead of validating the same bytes again, but only if SHA-256, profile, veraPDF version and failure limit are the same (`reuse_gate_run`, default on; D42). The summary then ends with "(gate run reused)" and `methods.verapdf.reused_from` is set |
| `ground_truth` | deterministic | Against dataset annotations (headings F1 and order, language, list/table/figure counts) when a manifest is passed |
| **pdfeval**, deterministic part (after every run, D40) | deterministic | started by `execute_run` after the pipeline on the output with the original; T, integrity, failing requirements in `metrics.pdfeval`; no GenAI |
| **pdfeval** (separate package, own call) | deterministic + GenAI | 43 requirements, 116 rules (catalogue 1.7.0), T/S/Q, integrity against the original |

The internal GenAI judge `genai_semantic_eval` (rubric 0–3) was removed by D40; semantic judgments come only from
pdfeval (rubric 0–4).

Details, metrics and results: [evaluation.md](evaluation.md).
