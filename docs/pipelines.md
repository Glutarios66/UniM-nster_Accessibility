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
  routes: {baseline: baseline, hybrid: hybrid, preserve: preserve}
  uncaptioned_figures_min: 1
  formula_chars_min: 20
  prefer_genai: true
```

A stage may hold several steps (a chain). For example, `enrich` can be
`rule_semantics` followed by `genai_alt_text`, and `write` can be
`pikepdf_struct_writer` followed by `conformance_gate`.

## Built-in pipelines

| Name | Strategy | Structure | Enrich | Writer mode | Needs |
|---|---|---|---|---|---|
| `baseline` | deterministic | `rule_based` | `rule_semantics` + `formula_recognition` (optional, `maybe_formulas`) | rebuild | nothing (veraPDF, PaddleOCR/Tesseract optional) |
| `hybrid` | native + LLM/VLM | `llm_refine` (rules + LLM, ID-grounded) + `genai_tables` (optional; LLM table cells behind drawn cues, D31) | `rule_semantics` + `formula_recognition` (VLM + PP-FormulaNet, `maybe_formulas`) + `genai_alt_text` (optional) | rebuild | `llm` role (else **unavailable**) |
| `image_first` | multimodal, experimental | `vlm_page_structure` (VLM regions aligned to lines/graphics) | `rule_semantics` | rebuild | `vlm` role (else **unavailable**) |
| `preserve` | keep existing tags | `existing_tags` (+ verified improvements) | `rule_semantics` + `genai_alt_text` (optional) | preserve | a usable structure tree |
| `auto` | routing (default) | chosen by the router | chosen | chosen | — |
| `fix_metadata` | deterministic fixing | — | `rule_semantics` | metadata | — |
| `evaluate` | evaluation only | — | — | — | — |

## Run options (CLI flags / API `options` JSON)

| Option | Effect |
|---|---|
| `semantic_eval` | appends `genai_semantic_eval` (optional step, `evaluator_vlm` role) |
| `semantic_repeats` | repeated judgments, so their variance is reported |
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
  `vector_figure_min_paths`.
* `rule_semantics`: `alt_text_fallback: caption|none`, `default_lang`,
  `min_lang_confidence`.
* `pikepdf_struct_writer`: `mode: auto|rebuild|preserve|metadata`,
  `figure_bbox`, `generate_bookmarks`, `set_tabs_order`.
* `genai_tables`: `min_confidence` (0.7), `min_rule_coverage` (0.6), `caption_distance_pt` (40), `segment_gap` (1.2), `use_image` (false), `replace_existing` (true), `max_pages` (60).
* `llm_refine`: `min_role_confidence`, `min_order_confidence`,
  `max_blocks_per_call`, `refine_reading_order`.
* `vlm_page_structure`: `min_text_similarity`, `render_px`, `use_rule_tables`.
* `genai_alt_text`: `replace_caption_alt`, `overwrite_existing` (default
  false), `min_confidence`, `decorative_min_confidence`.
* `verapdf`: `profile`, `timeout_s`.
