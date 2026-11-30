# Pipeline configuration reference

Pipelines are YAML files validated by `pipeline/config.py` (Pydantic) and
`pipeline/registry.py`. Validation checks that every adapter exists and
implements the declared stage, that parameters validate against the adapter's
`Params` model, that stages are in order and present where required, and that
capabilities are available. Built-in pipelines live in
`src/pdfa11y/config/pipelines/`; any path ending in `.yaml` can also be passed
with `--pipeline`.

```yaml
name: baseline                 # unique name
version: "1"
strategy: deterministic        # free label used in reports
kind: standard                 # standard | auto
description: ...
steps:                         # executed in order; stages must be non-decreasing
  - stage: text_recovery       # parse|text_recovery|layout|structure|enrich|write|validate
    adapter: tesseract_ocr     # registry name (see `pdfa11y capabilities`)
    params: {dpi: 300, lang: eng}   # validated against the adapter's Params model
    when: needs_ocr            # always|needs_ocr|has_figures|has_tables|complex|tagged|untagged|maybe_formulas
    optional: false            # unavailable capability -> recorded, run continues (status partial)
    fallback: [none]           # alternative adapters tried in order; each use is recorded as a Decision
    timeout_s: 600             # informative; external processes and AI calls have their own bounded timeouts
    cache: true                # override the cache policy for this step
cache: {enabled: true, stages: [parse, text_recovery, layout]}
router:                        # only for kind: auto
  routes: {baseline: baseline, hybrid: hybrid, preserve: preserve, figures: figures, baseline_title: baseline_title}
  uncaptioned_figures_min: 1
  formula_chars_min: 20
  prefer_genai: true
  captioned_figures_genai: true  # D56: captioned figures -> route "figures" when a VLM is available (R2c)
  title_genai: true              # D66: R3/R4 -> route "baseline_title" when an LLM is available
```

A stage may hold several steps (a chain). For example, `enrich` can be
`rule_semantics` followed by `genai_alt_text`, and `write` can be
`pikepdf_struct_writer` followed by `conformance_gate`.

## Built-in pipelines

| Name | Strategy | Structure | Enrich | Writer mode | Needs |
|---|---|---|---|---|---|
| `baseline` | deterministic | `rule_based` + `tableformer_tables` (OCR pages, D72) | `rule_semantics` + `contrast_repair` + `formula_recognition` (optional, `maybe_formulas`) + `navigation_links` + `strikethrough` (D74) + `word_spaces` (D52) | rebuild | nothing (veraPDF, RapidOCR/PaddleOCR/Tesseract, TableFormer optional) |
| `baseline_title` | deterministic + LLM title (D66) | as `baseline` | as `baseline`, plus `genai_title` (only when no usable title exists, D65) | rebuild | `llm` role for the title step; the router chooses it only when an LLM is available |
| `hybrid` | native + LLM/VLM | `llm_refine` (rules + LLM, ID-grounded; heading guard D77) + `tableformer_tables` (D72) + `genai_tables` (optional; LLM table cells behind drawn cues, D31) | `rule_semantics` + `genai_title` + `contrast_repair` + `formula_recognition` (VLM; PP-FormulaNet only if the VLM fails, D50; `maybe_formulas`) + `genai_alt_text` + `genai_long_description` (both optional) + `navigation_links` + `strikethrough` + `word_spaces` | rebuild | `llm` role (else **unavailable**) |
| `figures` | deterministic + VLM for figures (D56) | `rule_based` + `tableformer_tables` | as `baseline`, plus `genai_title` and `genai_alt_text` + `genai_long_description` (both optional, `has_figures`) after `formula_recognition` | rebuild | `vlm` role for the figure steps; without it they are skipped and the result equals `baseline_title` |
| `image_first` | multimodal, experimental | `vlm_page_structure` (VLM regions aligned to lines/graphics) | `rule_semantics` + `contrast_repair` | rebuild | `vlm` role (else **unavailable**) |
| `preserve` | keep existing tags | `existing_tags` (+ verified improvements) | `rule_semantics` + `genai_alt_text` + `genai_long_description` (both optional) | preserve | a usable structure tree |
| `auto` | routing (default) | chosen by the router | chosen | chosen | — |
| `fix_metadata` | deterministic fixing | — | `rule_semantics` | metadata | — |
| `evaluate` | evaluation only | — | — | — | — |
| `formulas` | deterministic, formula test | `rule_based` | `rule_semantics` + `formula_recognition` + `navigation_links` | rebuild | Tesseract for OCR |
| `rapidocr`, `paddleocr`, `easyocr` | OCR comparison | `rule_based` | `rule_semantics` + `navigation_links` | rebuild | the named OCR engine |
| `docling`, `opendataloader`, `doclayout_yolo`, `paddle_layout` | structure-source comparison | the named tool, grounded on the own lines | `rule_semantics` + `navigation_links` | rebuild | the tool's isolated environment; OCR via Tesseract |
| `opendataloader_tagged` | external writer comparison | `rule_based` (IR only) | `rule_semantics` + `navigation_links` | `opendataloader_tagged_pdf` writes the PDF | OpenDataLoader (Java) |

All rebuild pipelines with OCR use `rapidocr` (`model_size: tiny` since D73) with the fallbacks `paddleocr`,
`tesseract_ocr`, `none`; `formulas`, `image_first` and the structure-source comparisons use Tesseract, the OCR
comparisons their named engine. 18 pipelines in total
(state 2026-11-25). API keys may use `auto`, `baseline`, `hybrid`, `preserve`, `fix_metadata` and `evaluate` by
default (`api/auth.py::DEFAULT_PIPELINES`).

## Run options (CLI flags / API `options` JSON)

| Option | Effect |
|---|---|
| `pdfeval` | `false` skips the deterministic pdfeval run after the pipeline (code default on, D40; globally `PDFA11Y_PDFEVAL=off`, which is set locally and on the university VM) |
| `validation_profile` | veraPDF profile: `auto` (ua1 for PDF 1.x, ua2 for PDF 2.0), `ua1`, `ua2`, `wt1a`, `wt1r` |
| `no_ocr` | replaces text recovery with `none` (reports pages without text) |
| `no_cache` | disables stage caching |
| `no_conformance_claim` | removes the conformance gate |
| `ground_truth` | dict with `headings`, `lang`, `lists`, `tables`, `figures`, used by the `ground_truth` validator |

## Adapter parameters

Run `pdfa11y capabilities` to list the adapters. `GET /capabilities` includes
each adapter's JSON schema for its parameters. The most relevant are:

* `rule_based`: `heading_size_ratio`, `margin_ratio`, `sections`,
  `merge_continuations`, `detect_tables`, `min_figure_area_ratio`,
  `vector_figure_min_paths`, `running_line_artifacts` (D58, true), `vector_glyph_runs` (D59, true).
* `pikepdf_parser`: `math_glyph_unicode` (true; D75, ToUnicode of TeX math fonts by glyph shape).
* `rapidocr`: `model_size` (`tiny` since D73), `dpi` (300), `lang`.
* `tableformer_tables` (D72): `min_ocr_share` (0.5), `min_rows` (2), `min_cols` (2), `min_filled_cells` (4),
  `timeout_s` (1200).
* `genai_title` (D65/D66): `max_words` (12), `min_grounding` (0.6), `min_confidence` (0.5), `max_chars` (3000),
  `replace_generic` (true).
* `strikethrough` (D74): `dpi` (150), `band` (0.3, 0.75), `min_word_gap_pt` (1.0), `announce` (true).
* `rule_semantics`: `alt_text_fallback: caption|none`, `default_lang`,
  `min_lang_confidence`, `correct_catalog_lang` (true), `catalog_lang_min_conf` (0.9),
  `catalog_lang_min_words` (50) (D37).
* `pikepdf_struct_writer`: `mode: auto|rebuild|preserve|metadata`,
  `figure_bbox`, `generate_bookmarks`, `set_tabs_order`.
* `contrast_repair` (D34): `normal_ratio` (4.5), `large_ratio` (3.0), `large_pt` (18), `large_bold_pt` (14), `margin` (0.3), `min_uniform_share` (0.6), `render_px` (1800), `pad_pt` (2).
* `rule_semantics`: `split_mixed_languages` (true), `line_lang_min_words` (4) (D33).
* `genai_long_description` (D32): `min_kind_confidence` (0.6), `min_facts` (3), `max_figures` (20), `min_page_share` (0.08), `strips` ([4, 6]), `render_px` (2400), `max_chars` (4000), `extend_author_alt` (true).
* `genai_tables`: `min_confidence` (0.7), `min_rule_coverage` (0.6), `caption_distance_pt` (40), `segment_gap` (1.2), `use_image` (false), `replace_existing` (true), `max_pages` (60), `cue_first` (true), `cue_band_tolerance_pt` (14).
* `llm_refine`: `min_role_confidence`, `min_order_confidence`,
  `max_blocks_per_call`, `refine_reading_order`.
* `vlm_page_structure`: `min_text_similarity`, `render_px`, `use_rule_tables`.
* `genai_alt_text`: `replace_caption_alt`, `overwrite_existing` (default
  false), `min_confidence`, `decorative_min_confidence`.
* `verapdf`: `profile`, `timeout_s`.
