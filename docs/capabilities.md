# Capability matrix

> **Historical (state of 2026-11-03/04).** Several rows are outdated: Tesseract `deu`, PaddleOCR/EasyOCR, lingua,
> formulas, TOC detection, PDF/UA-2 writing, font embedding, uniGPT live runs and API authentication were added later;
> the Docker image was rebuilt and run on 2026-11-14 (D41).
> The current state is in [technology-stack.md](technology-stack.md), [processing-pipeline.md](processing-pipeline.md)
> and [limitations.md](limitations.md).

The **Verified here** column says how each row was checked in this environment
(macOS 26.6 arm64, Python 3.12, veraPDF 1.30, Tesseract 5.5 eng). "Tests"
means automated pytest coverage; "run" means executed on fixtures or real PDFs
(see `verification.md`).

| Area | Feature | Status | Verified here |
|---|---|---|---|
| Parsing | metadata, fonts, annotations, page features, scanned detection | implemented | tests, run |
| Parsing | existing StructTreeRoot read + ParentTree/MCID consistency + usability | implemented | tests (tagged_partial / tagged_broken) |
| Parsing | encrypted PDFs | partial: opened if no user password; password-protected → explicit error | — |
| Text recovery | Tesseract OCR as an invisible text layer (glyphless font) merged into the page content | implemented | tests (scanned) |
| Text recovery | OCR on rotated scanned pages | **unsupported** (reported) | — |
| Text recovery | additional OCR languages | depends on installed tessdata (only `eng` here) | — |
| Layout | operator-grounded spans/lines/graphics, Form XObjects, inline images, rotation (incl. perpendicular text) | implemented | tests, run (arXiv paper) |
| Layout | XY-cut columns, header/footer bands | implemented | tests |
| Structure | headings (size/bold clusters + numbering) & levels, paragraphs + column/page continuations, lists (bullets, enumerators, bare numbers, nesting), captions, figures (raster + vector clusters), artifacts, links, sections | implemented (heuristic) | GT checks on fixtures |
| Structure | ruled tables (pdfplumber), TH scope, row/col spans | implemented | table fixture |
| Structure | borderless tables, complex headers (`/Headers` IDs), TOC, notes, formulas | **unsupported** deterministically (hybrid/VLM can propose; formulas none) | — |
| Structure | existing-tag preservation + verified improvements | implemented | tagged_partial fixture |
| Semantics | language (stop-word identifier, en/de/fr/es/it/nl/tr/pt), per-paragraph language switches | implemented | german fixture |
| Semantics | caption-derived alt text (flagged `needs_review`) | implemented | tests |
| Semantics | GenAI alt text, decorative classification | implemented (needs VLM) | scripted test server only — **no live model run** |
| Writer | MCIDs, StructElems, ParentTree, OBJR, `/Alt`, `/Lang`, Figure BBox, Table/List attributes, Tabs, DisplayDocTitle, XMP/Info title, bookmarks | implemented | tests, veraPDF |
| Writer | glyph-level splitting of Tj/TJ/'/" (simple + Identity fonts) | implemented | pixel-identical test |
| Writer | splitting for non-identity CMaps / inside Form XObjects | **unsupported**: majority owner + warning | arXiv run |
| Writer | PDF 2.0 / PDF/UA-2 namespaces, `Title`, `FENote` | **unsupported** (validation with the ua2 profile is possible) | — |
| Writer | embedding missing fonts, repairing ToUnicode | **unsupported** (detected and reported) | nonembedded fixture |
| Writer | form fields (Widget) beyond generic `Form` tagging | partial | — |
| Conformance | evidence-gated `pdfuaid:part=1` | implemented | tests |
| Validation | independent structural checker (S01–S15) | implemented | tests |
| Validation | veraPDF ua1/ua2/wt1a/wt1r with explicit profile, clause-level evidence | implemented | tests |
| Validation | PAC | not integrated (Windows GUI; optional per spec) | — |
| Validation | ground truth comparison | implemented | experiments |
| Validation | GenAI semantic evaluator (separate role) | implemented (needs evaluator model) | scripted test server only |
| AI | Anthropic provider (official SDK, structured output, refusal fallback, cost) | implemented | scripted test server only (no key available) |
| AI | Ollama local provider (JSON-schema format, images) | implemented | **not executed** (Ollama not installed) |
| Pipelines | baseline / hybrid / image_first / preserve / auto / fix_metadata / evaluate | implemented | tests; hybrid and image_first live runs need providers |
| Orchestration | YAML validation, fallbacks, conditions, caching, snapshots, reruns | implemented | tests |
| Jobs | SQLite queue, process-isolated workers, timeouts, stale recovery, batch, compare | implemented | tests, run |
| Jobs | PostgreSQL | supported via SQLAlchemy URL (not tested here) | — |
| Storage | local content-addressed, read-only sources, per-run dirs, cleanup | implemented | tests |
| Storage | S3/MinIO adapter | **not implemented** (port only) | — |
| API | FastAPI + OpenAPI (`docs/openapi.json`) | implemented | tests, curl |
| Experiments | matrix, repeats/variance, CSV/JSON, manifest | implemented | run |
| Deployment | Dockerfile + compose | provided, **not built** (Docker not installed here) | — |
