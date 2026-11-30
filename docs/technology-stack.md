# Technology stack

Status: 2026-11-08, with additions up to D75 (2026-11-25). Versions in the column "Version" were read from the installed environment
(`importlib.metadata`, `verapdf --version`, `tesseract --version`, `pdfa11y capabilities`) on the development machine
(macOS, Apple Silicon, Python 3.12.15). Pins of isolated environments are taken from the source code that starts them.
"Used" means exercised by a default pipeline or by tests; "configured only" means integrated but not used in any
measurement.

Comparative measurements that justify the choices are in [technology-benchmark.md](technology-benchmark.md) (T1–T9 and
the pipeline benchmark). Licences: [licensing.md](licensing.md).

## 1. PDF processing libraries (in-process)

| Technology | Version | Purpose | Stage | Integration | Selection rationale (source) | Limitations | Status |
|---|---|---|---|---|---|---|---|
| **pikepdf** (qpdf) | 10.17.0 | Object model, content-stream parse/unparse, writing structure trees, metadata | parse, write, validate | `adapters/parsing/pikepdf_parser.py`, `adapters/writer/*`, `adapters/validation/structural.py` | T1: only candidate with full read/write access to structure tree and content operators; 7 ms for 32 pages (D5, T1) | No layout/text geometry of its own | used |
| **pdfminer.six** | 20260107 | Glyph decoding, fonts, encodings, glyph geometry | layout (also parse page features) | Interpreter driven operator by operator with pikepdf's operator list (`adapters/layout/grounded.py`) | Only library whose interpreter can be driven per operator, giving the glyph ↔ operator mapping needed for tagging (D2, T2) | Slow on large documents; Form XObject text cannot be split per glyph (D3) | used |
| **pdfplumber** | 0.11.10 | Ruled-table detection (lines strategy) | structure | `adapters/structure/rule_based.py` | Line-based table finder on top of pdfminer (D5) | Borderless tables are not detected | used |
| **pypdfium2** (PDFium) | 5.14.0 | Rendering pages to images | OCR input, VLM input, formula/layout input, visual tests; independent text reference for the bookmark-title check (D39, evaluation only) | `adapters/ai/render.py`, OCR and external adapters | T5: equivalent to PyMuPDF, faster, permissive licence | – | used |
| **Liberation Fonts** | 2.1.5 | Metric-compatible substitutes for non-embedded standard fonts | write | `adapters/writer/std_fonts.py`, `resources/fonts` | Free (SIL OFL 1.1) and designed to match the metrics of Arial/Helvetica, Times and Courier; checked: Mono identical to Courier, Sans/Serif differ from Helvetica/Times in 5 glyphs (D30) | substitute used only when all shown glyphs keep their width; shapes differ slightly; no Symbol/ZapfDingbats | used |
| **fontTools** | 4.67.0 | Glyphless OCR font; reading `cmap`/`post` for ToUnicode repair; subsetting the Liberation substitutes | text_recovery, write | `adapters/ocr/text_layer.py`, `adapters/writer/tounicode.py`, `ua_fixups.py` | Undocumented beyond the D15/D22 descriptions | – | used |
| **Pillow** | 13.0.0 | Image handling | various | – | Undocumented | – | used |
| PyMuPDF | – | – | – | – | Rejected: AGPL-3.0 licence (D5) | – | not used |
| pypdf | – | – | – | measured in T1/T2 only | No operator mapping (T1, T2) | – | not used |

## 2. Text recovery (OCR)

| Technology | Version / model | Purpose | Integration | Measured (benchmark, scan variants) | Limitations | Status |
|---|---|---|---|---|---|---|
| **PaddleOCR** | paddleocr 3.7.0, paddlepaddle 3.3.1; loads `PP-OCRv6_medium_det`/`_rec` (default of 3.7.0, checked on the VM 2026-11-16; earlier entries named PP-OCRv5) | First OCR fallback in `baseline`, `hybrid`, `auto` (default until D47); pipeline `paddleocr` | Isolated uv environment (`adapters/external/paddle_runner.py`), words + boxes as JSON; pdfa11y writes the text layer (`text_layer.add_text_layer`) | Word F1 0.999, umlaut recall 1.0, ~225 s/document, 11–13 GB RSS | High memory (6.7 GB RSS for one page on the university VM); not installed on the 1&1 server; on x86 CPUs run without oneDNN (R-24) | used (fallback) |
| **Tesseract** | 5.5.3 (local), language data tessdata_fast 4.1.0 `deu`, `eng`, `osd` in `var/models/tessdata` | Fallback OCR | External process, TSV output; text layer written by pdfa11y (`adapters/ocr/tesseract.py`) | deu+eng F1 0.976; eng only F1 0.837 with 0 % umlauts | Needs `deu` language data (`TESSDATA_PREFIX`); missing languages are dropped with issue `ocr.language_missing` | used (fallback) |
| **RapidOCR** | rapidocr 3.10.0, onnxruntime 1.31.0; PP-OCRv6 det/rec (ONNX; the models PaddleOCR 3.7.0 loads for German), `model_size` tiny/small/medium, default `tiny` since D73 (before `medium`) | Default OCR in `baseline`, `baseline_title`, `figures`, `hybrid`, `auto` (D47, D73); pipeline `rapidocr` | Isolated uv environment (`adapters/external/rapidocr_runner.py`), text lines + boxes as JSON; pdfa11y writes the text layer | E8 (VM): F1 0.994/0.993 like PaddleOCR, 63 s instead of 453 s per 4-page scan; pipeline A/B: veraPDF and pdfeval T equal on 7 inputs, reference score 2 wins / 1 loss ([technology-benchmark.md](technology-benchmark.md) §15) | PP-OCRv5 mobile detector splits lines (rejected); default RapidOCR settings downscale to 2000 px; models downloaded from ModelScope on first use (SHA-256 checked) | used (default) |
| **EasyOCR** | 1.7.2 (PyTorch) | Alternative OCR (pipeline `easyocr`) | Isolated environment (`easyocr_runner.py`) | F1 0.989 (benchmark); E8 on the VM: F1 0.993/0.990, 87 s per 4-page scan | 5.6–12.5 GB RSS | used in benchmark only |
| Apple Vision (ocrmac) | – | Reference OCR in T2/T3 | test scripts only | T3: better than Tesseract | macOS only | not integrated |

## 3. Layout and structure analysis

| Technology | Version / model | Purpose | Integration | Measured | Status |
|---|---|---|---|---|---|
| **Own rule set** (XY-cut, font statistics, regular expressions) | pdfa11y 0.1.0 | Columns, headings, lists, TOC, captions, figures, artifacts, tables | `adapters/layout/xycut.py`, `adapters/structure/rule_based.py` | Best structure source in the benchmark | used (default) |
| OpenDataLoader PDF | 2.5.15 (Java), optional extra `opendataloader` | Regions + reading order; alternative writer | `adapters/structure/external.py`, `adapters/writer/opendataloader_writer.py` | Lost on 5/6 dev documents; as writer lost on 6/6 | implemented, rejected |
| Docling | 2.142.0 (isolated environment) | Layout model + reading order | `docling_runner.py` | Lost on 5/6 | implemented, rejected |
| Docling TableFormer | 2.142.0, mode `accurate` | Table structure on OCR pages: adapter `tableformer_tables` in `baseline`, `baseline_title`, `figures`, `hybrid` (D72); before: experiment | Isolated uv environment (`--with docling==2.142.0`), `adapters/external/docling_runner.py` tables mode; only the cell grid is used, words from the own OCR | GPT.pdf (experiment, TB 14): 5/5 tables with own OCR, cell accuracy 0.984, header F1 0.714, merged cells 0/2, 2 false positives; `Mietvertrag.pdf` (D72): 5/5 scanned tables in about 15 s, ruled form p. 27 not taken | used (scanned pages only) |
| Latin Modern Math | 1.959 (`latinmodern-math.otf`, SHA-256 `6075562b…be0f`) | Reference glyph shapes for the Unicode repair of TeX math fonts (D75); not embedded in output | `resources/fonts/`, rendered with fontTools in `adapters/parsing/math_glyphs.py` | 029/030 pass the deterministic text rules; on 279 PDFs only 12 TeX excerpts changed; only fonts named TeX/CM/LMMath are examined | used |
| PaddleOCR TableRecognitionPipelineV2 | 3.7.0 (`paddleocr[doc-parser]`) | Table structure (experiment) | `tests/Technology Testing/benchmark/tables/paddle_tables_runner.py` | GPT.pdf: 4/5, cell accuracy 0.754, no header cells (TB 14) | experiment only |
| DocLayout-YOLO | 0.0.4, weights `doclayout_yolo_docstructbench_imgsz1024.pt` (user-supplied, `PDFA11Y_DOCLAYOUT_YOLO_WEIGHTS`) | Region detection | `doclayout_yolo_runner.py` | Lost on 4/6 | implemented, rejected |
| PP-DocLayout | PP-DocLayout_plus-L (PaddleOCR 3.7.0) | Region detection (`paddle_layout`); formula boxes (`formula_recognition`) | `paddle_runner.py layout` | As structure source lost on 4/6; as formula detector 5/5 (T9) | used for formulas |

## 4. Semantic enrichment

| Technology | Version / model | Purpose | Integration | Measured | Status |
|---|---|---|---|---|---|
| **lingua** (lingua-language-detector) | 2.2.0 | Document and passage language | `adapters/enrich/langdetect.py`, default of `rule_semantics.lang_detector` | T4: 100 % accuracy vs 71 % (stop words) on 84 segments | used |
| Stop-word identifier | own | Fallback language detection | `langdetect.detect_language` | T4: 71 % | fallback |
| **PP-FormulaNet** | PP-FormulaNet_plus-M | Formula image → LaTeX without AI (`baseline`, `formulas`); in `hybrid` only if the VLM fails (cross-check off since D50) | `paddle_runner.py formula` | T9: 4/5; benchmark: 3/5 exact | used |
| **latex2mathml** | 3.81.1 | LaTeX → MathML (associated file in PDF/UA-2) | `adapters/enrich/formulas.py::to_mathml` | – | used |
| Own LaTeX reader | `latex_speech.py` | Deterministic spoken text for formulas (en, de) | `formula_recognition` with `speech: rules` | not separately measured | used (baseline) |

## 5. Generative AI

Access to all models goes through `adapters/ai/gateway.py::AIGateway` (roles, consent, budget, schema validation,
ledger). Roles: `llm`, `vlm` (the evaluator roles were removed with the internal GenAI judge, D40; pdfeval has its own provider configuration).

| Model | Provider | Role(s) | Where used | Evidence | Status |
|---|---|---|---|---|---|
| **gemma-4-31B-it** | uniGPT (Universität Münster, OpenAI-compatible) | `llm`, `vlm` | `llm_refine`, `genai_alt_text`, `formula_recognition` (VLM), `vlm_page_structure` | T6, T7, T9, pipeline benchmark | used (default of `unigpt` provider) |
| **DeepSeek-V4-Flash** | uniGPT | evaluator in pdfeval | semantic rules (S) of pdfeval | pdfeval evaluation report, pipeline benchmark | used for evaluation only |
| gemma-3-27b-it | uniGPT | `vlm` | T7 comparison | T7 | measured, not default |
| Llama-3.3-70B, mistral-small, gpt-oss-120b | uniGPT | `llm` | T6 comparison | T6 | measured, not default |
| claude-opus-5-5 (default model of the provider) | Anthropic SDK (`anthropic` 2.4.0) | `vlm` | `vlm_page_structure` (image-first experiment) | live check and experiment 2026-11-08 (`v_anthropic`); tests with a scripted stand-in (`tests/fake_anthropic.py`) | experimental (image-first only) |
| gpt-5.5 (served as `gpt-5.5-2026-04-23`) | OpenAI Chat Completions | `vlm` | `vlm_page_structure` (image-first experiment) | live check and experiment 2026-11-08 (`v_openai`) | experimental (image-first only) |
| gemini-3.5-flash | Gemini OpenAI-compatible endpoint | `vlm` | `vlm_page_structure` (image-first experiment) | live check and experiment 2026-11-08 (`v_gemini`): free-tier quota exhausted after 12 of 112 pages (HTTP 429), not evaluated (TB 13.2); `gemini-3.1-pro-preview` returned HTTP 429 (no quota for the key) | experimental (image-first only) |
| Ollama models (default `qwen2.5vl:3b`) | local Ollama | any | – | not executed (Ollama not installed) | configured only |
| LiteLLM proxy | `deploy/litellm/` (local), `deploy/server/litellm/` (public server, uniGPT only; D27); LiteLLM 1.105.3, separate process | any | – | provider tests; server config checked locally 2026-11-08 without Postgres (model info, one uniGPT call) | configured, optional; server setup prepared, not deployed |

Model parameters: the uniGPT client sends JSON-mode requests and retries once without `response_format` when a
model rejects it (D20). OpenAI reasoning models and Gemini 3 are sent without `temperature`, OpenAI with
`max_completion_tokens` (see implementation.md §7). Prompt versions are constants in `adapters/ai/prompts.py`: `alt-1.1`, `formula-1.0`,
`refine-1.0`, `page-1.2` (1.1 since 2026-11-08: coordinate convention per provider; 1.2 since 2026-11-12: document language in the user text), `alt-lang-1.0` (translation of an alt text in another language, D29), `tables-1.0` (D31), `longdesc-1.2` (D32). Each call records `prompt_version`, `prompt_hash` and `content_hash` in
`ai_calls.json`.

## 6. Validation and evaluation

| Technology | Version | Purpose | Integration | Status |
|---|---|---|---|---|
| **veraPDF** | 1.30.0 (Java; OpenJDK 26.0.2.1 locally; 1.30.3 on the server) | PDF/UA-1 (`ua1`), PDF/UA-2 + ISO/TS 32005 (`ua2`), WTPDF 1.0 (`wt1a`, `wt1r`) | External process (`adapters/validation/verapdf.py`), profile chosen by PDF version | used |
| Own structural checker | pdfa11y | Checks S01–S15 on the output PDF (independent of the writer) | `adapters/validation/structural.py` | used |
| **pdfeval** | 1.0.0 framework, catalogue 1.10.0 (43 requirements, 116 rules; 1.10.0 PER-19-S1 1.2.0 also sees Formula elements (ADR-0020); 1.9.0 PER-19-S1 1.1.0 sees tagged figures and their Alt (ADR-0019); 1.8.0 PER-07-S1 1.1.0 sees content blocks (ADR-0018); 1.6.0 UND-03-D2 honours ActualText/Alt (ADR-0016), 1.7.0 adds PER-09-D3, PER-13-D3, UND-03-D3 (ADR-0017); 1.2.0 adds PER-13-S2, pdfeval ADR-0011; 1.3.0 revises PER-08-S1 and PER-13-S1, ADR-0013; 1.4.0 and 1.5.0 fewer false positives, ADR-0015), report schema 1.4.0 | Requirement-level evaluation T/S/Q | separate package, CLI `pdfeval` | used |
| PAC 2024 | – | – | not integrated (Windows only) | not used |
| Apache Tika | 3.3.3 | Considered as independent reader view | rejected after measurement (D23) | not used |

## 7. Application infrastructure

| Technology | Version | Purpose | Where |
|---|---|---|---|
| FastAPI / Uvicorn | 0.162.0 / 0.54.0 | REST API, OpenAPI | `api/app.py` |
| python-multipart | 0.0.33 | Uploads | `api/app.py` |
| Typer | 0.27.3 | CLI | `cli.py` |
| Pydantic | 2.14.2 | IR models, YAML and parameter validation, AI output schemas | everywhere |
| SQLAlchemy | 2.1.7 | Job/run tracking, API keys | `infrastructure/db.py` |
| httpx | 0.28.1 | HTTP clients for OpenAI-compatible providers and Ollama | `adapters/ai/*` |
| PyYAML | 6.0.3 | Pipeline files | `pipeline/config.py` |
| uv | 0.12.23 | Environment, lockfile, isolated tool environments | `pyproject.toml`, `uv.lock` |
| reportlab | 5.1.0 (dev) | Synthetic fixtures | `devtools/fixtures.py` |
| pytest (+ pytest-timeout) | 9.2.0 | Tests | `tests/` |
| Caddy, systemd | server only | HTTPS reverse proxy and services for the public API | `deploy/server/` |
| Docker / compose | Ubuntu 24.04 base, uv 0.13.7 image `ghcr.io/astral-sh/uv:0.13.7` | Local API and CLI in the same toolchain as the university VM (D41): Python 3.12, OpenJDK 21, veraPDF 1.30.3 (IzPack unattended install, GPG signature checked against fingerprint 13DD…7FE7), Tesseract 5 deu/eng, libgl1/libglib/libgomp for Paddle, project `.venv` and `pdfeval/.venv` from the lock files; platform `linux/amd64` (PaddlePaddle has no Linux ARM wheels); Windows via WSL 2 | used: built and run on macOS (Docker Desktop 4.93.0), Windows not tested |

## 8. How heavy tools are isolated

Docling, DocLayout-YOLO, EasyOCR and PaddleOCR have dependency sets that conflict with the project (for example
Docling pins `typer < 0.27`, D21) or are much larger. They run as
`uv run --no-project --with <tool>==<version> python <runner>.py` in a separate process
(`adapters/structure/external.py::_run_isolated`, `adapters/ocr/external_ocr.py`). The runner scripts in
`adapters/external/` import nothing from pdfa11y and exchange JSON files. `PDFA11Y_<TOOL>_CMD` can point to a prepared
Python interpreter; the values `false`/`off` disable a tool (`infrastructure/capabilities.py`). DocLayout-YOLO
(AGPL-3.0) stays in its own process for licence separation.
