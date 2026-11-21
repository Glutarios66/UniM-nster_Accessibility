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
  routes: {baseline: baseline, hybrid: hybrid, preserve: preserve, figures: figures}
  uncaptioned_figures_min: 1
  formula_chars_min: 20
  prefer_genai: true
  captioned_figures_genai: true  # D56: captioned figures -> route "figures" when a VLM is available (R2c)
```

A stage may hold several steps (a chain). For example, `enrich` can be
`rule_semantics` followed by `genai_alt_text`, and `write` can be
`pikepdf_struct_writer` followed by `conformance_gate`.

## Built-in pipelines

| Name | Strategy | Structure | Enrich | Writer mode | Needs |
|---|---|---|---|---|---|
| `baseline` | deterministic | `rule_based` | `rule_semantics` + `contrast_repair` + `formula_recognition` (optional, `maybe_formulas`) + `navigation_links` + `word_spaces` (D52) | rebuild | nothing (veraPDF, RapidOCR/PaddleOCR/Tesseract optional) |
| `hybrid` | native + LLM/VLM | `llm_refine` (rules + LLM, ID-grounded) + `genai_tables` (optional; LLM table cells behind drawn cues, D31) | `rule_semantics` + `contrast_repair` + `formula_recognition` (VLM; PP-FormulaNet only if the VLM fails, D50; `maybe_formulas`) + `genai_alt_text` + `genai_long_description` (both optional) + `navigation_links` + `word_spaces` (D52) | rebuild | `llm` role (else **unavailable**) |
| `figures` | deterministic + VLM for figures (D56) | `rule_based` | as `baseline`, plus `genai_alt_text` + `genai_long_description` (both optional, `has_figures`) after `formula_recognition` | rebuild | `vlm` role for the figure steps; without it they are skipped and the result equals `baseline` |
| `image_first` | multimodal, experimental | `vlm_page_structure` (VLM regions aligned to lines/graphics) | `rule_semantics` + `contrast_repair` | rebuild | `vlm` role (else **unavailable**) |
| `preserve` | keep existing tags | `existing_tags` (+ verified improvements) | `rule_semantics` + `genai_alt_text` + `genai_long_description` (both optional) | preserve | a usable structure tree |
| `auto` | routing (default) | chosen by the router | chosen | chosen | — |
| `fix_metadata` | deterministic fixing | — | `rule_semantics` | metadata | — |
| `evaluate` | evaluation only | — | — | — | — |

## Run options (CLI flags / API `options` JSON)

| Option | Effect |
|---|---|
| `pdfeval` | `false` skips the deterministic pdfeval run after the pipeline (default on, D40; globally `PDFA11Y_PDFEVAL=off`) |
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
