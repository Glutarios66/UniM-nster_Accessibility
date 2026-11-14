# pdfa11y — open-source PDF accessibility remediation framework

`pdfa11y` remediates **existing PDF files** (no LaTeX, Word or other source
files needed) into new PDFs that contain a **real logical structure**:
* a `StructTreeRoot`;
* marked content with MCIDs;
* a consistent `ParentTree` and OBJR links;
* `/Alt`, `/Lang`, title and bookmarks.

It then evaluates the result with an independent structural checker, veraPDF
and optional GenAI judges. It supports the Master's thesis *Design and
Implementation of an Open-Source API Framework for PDF Accessibility Using
GenAI*.

* **Six-stage architecture:** parse → layout → structure → semantics → write →
  validate, with optional OCR. Every stage is an exchangeable adapter that
  communicates through a typed, versioned **IR**.
* **Grounded writing:** every tag is bound to the exact content-stream
  operator (and glyph range) that paints the content. AI models can only
  *propose* structure for existing content, and only the writer edits the PDF.
* **Strategies:**
  * `baseline`: deterministic, offline, no keys;
  * `hybrid`: rules plus LLM refinement plus VLM alt text;
  * `image_first`: VLM page segmentation aligned back to the PDF;
  * `preserve`: keeps and improves usable existing tags;
  * `auto`: content-driven routing with logged decisions.
* **Honest reporting:**
  * PDF/UA-1 identification is added only when veraPDF validates the
    identified file;
  * unavailable providers or validators are reported as `unavailable` or
    `not_run`, never as success;
  * the experimental WCAG 3-inspired score is labelled as a research metric.
* The **CLI and REST API** share one application core. The API adds jobs,
  batches, reruns from cached IR, pipeline comparisons and experiment matrices
  with reproducible manifests.

## Requirements

* Python ≥ 3.12 and [uv](https://docs.astral.sh/uv/). Tested on macOS 26
  (Apple Silicon); the Linux equivalents are noted below.
* Optional:
  * **veraPDF** (`brew install verapdf`, or the veraPDF installer on Linux) for
    PDF/UA validation and the evidence-gated conformance claim;
  * **Tesseract** (`brew install tesseract` / `apt install tesseract-ocr`) for
    scanned pages.
* Optional GenAI: an Anthropic API key, or a local Ollama with a vision model.

**Two ways to use the API:** the shared instance on the university VM (university network or VPN, API key;
`deploy/server/README.md`), or locally in the Ubuntu container: `docker compose up --build -d` →
`http://127.0.0.1:8000` (Windows via WSL 2; image with the VM's toolchain, D41; build not yet tested). Details in
German: [docs/ANLEITUNG.md](docs/ANLEITUNG.md), section 12.

## Quick start (executed; see [docs/verification.md](docs/verification.md))

```bash
uv sync                                    # install (lockfile: uv.lock)
uv run pdfa11y fixtures                    # (re)generate synthetic pilot + held-out PDFs
uv run pdfa11y capabilities | head -40     # what is available here (veraPDF, Tesseract, AI roles)

# remediate one PDF (automatic routing), copy outputs to out/report
uv run pdfa11y process fixtures/pilot/report_figure.pdf -p auto \
       --gt-manifest fixtures/manifest.json -o out/report
uv run pdfa11y inspect out/report/remediated.pdf     # structure tree with the text behind each MCID

# deterministic fixing only / evaluation only
uv run pdfa11y fix fixtures/pilot/german.pdf -o out/fix
uv run pdfa11y evaluate fixtures/pilot/german.pdf

# edit the IR (review step) and re-run only writing + validation
uv run pdfa11y ir show out/report/ir.json | head
uv run pdfa11y ir set out/report/ir.json e34 --alt "Bar chart: remediated documents per quarter" -o out/edited.json
uv run pdfa11y rerun <run-id> --from-stage enrich --ir out/edited.json -o out/report_edited

# batch, comparison, experiments
uv run pdfa11y batch fixtures/pilot -p auto --concurrency 3
uv run pdfa11y compare fixtures/eval/paper.pdf --pipelines baseline,auto,hybrid,image_first -o out/compare
uv run pdfa11y experiment run experiments/heldout.yaml -o out/experiments/heldout

# REST API (OpenAPI at http://127.0.0.1:8000/docs)
uv run pdfa11y serve --port 8000
curl -s -X POST localhost:8000/jobs/remediate -F file=@fixtures/pilot/report_figure.pdf -F pipeline=auto

uv run pytest -q                           # unit, integration and end-to-end tests
```

The output of a run, in `var/storage/runs/<run-id>/` and downloadable via the
API:

| File | Content |
|---|---|
| `output.pdf` | the remediated PDF |
| `ir.json` | final IR; per-stage IR in `snapshots/` |
| `evaluation_report.json` | requirement-level report |
| `verapdf_report.json` | raw veraPDF findings |
| `write_mapping.json` | element → MCID mapping |
| `ai_calls.json` | ledger: hashes, usage and cost, no document text |
| `manifest.json` | code and dependency versions, pipeline config, stage timings, decisions, route |
| `execution_report.json` | selected pipeline and reason, document characteristics, technology per stage, decisions, fallbacks |
| `pdfeval_report.json` / `.html` | independent evaluation by pdfeval after every run, deterministic part only (T, integrity, failing requirements; D40; off with `PDFA11Y_PDFEVAL=off`) |

## Enabling GenAI

```bash
export ANTHROPIC_API_KEY=...                # never commit keys; see .env.example
export PDFA11Y_ALLOW_EXTERNAL_AI=true       # explicit consent: document content is sent to the provider
export PDFA11Y_LLM_PROVIDER=anthropic PDFA11Y_VLM_PROVIDER=anthropic      # default model claude-opus-5-5
uv run pdfa11y process paper.pdf -p hybrid

# uniGPT (Universität Münster, OpenAI-compatible; key in the git-ignored .env as UNIGPT_API_KEY)
export PDFA11Y_ALLOW_EXTERNAL_AI=true
export PDFA11Y_LLM_PROVIDER=unigpt PDFA11Y_LLM_MODEL=gemma-4-31B-it
export PDFA11Y_VLM_PROVIDER=unigpt PDFA11Y_VLM_MODEL=gemma-4-31B-it            # vision: gemma-4-31B-it, DeepSeek-V4-Flash, gemma-3-27b-it
uv run pdfa11y process paper.pdf -p hybrid

# LiteLLM proxy in front of all models: one endpoint, central spend and budgets (deploy/litellm/README.md)
deploy/litellm/run_local.sh            # or: cd deploy/litellm && docker compose --env-file ../../.env up -d
export PDFA11Y_LLM_PROVIDER=litellm PDFA11Y_LLM_MODEL=unigpt/gemma-4-31B-it
export PDFA11Y_VLM_PROVIDER=litellm PDFA11Y_VLM_MODEL=unigpt/gemma-4-31B-it    # PDFA11Y_LITELLM_KEY in .env

# local alternative (no data egress): ollama pull qwen2.5vl:3b
export PDFA11Y_VLM_PROVIDER=ollama PDFA11Y_VLM_MODEL=qwen2.5vl:3b PDFA11Y_LLM_PROVIDER=ollama PDFA11Y_LLM_MODEL=qwen2.5vl:3b
```

Without a provider, `hybrid` and `image_first` end with status `unavailable`
and produce no output. `auto` records a fallback to `baseline` instead of
silently substituting it.

## Documentation

Index: [docs/README.md](docs/README.md). Main documents:

* [Architecture](docs/architecture.md) · [Processing pipeline](docs/processing-pipeline.md) ·
  [Implementation](docs/implementation.md) · [Technology stack](docs/technology-stack.md).
* [Design decisions](docs/design-decisions.md) · [Limitations](docs/limitations.md).
* [Accessibility requirements](docs/accessibility-requirements.md) · [Evaluation](docs/evaluation.md) ·
  [Technology benchmark](docs/technology-benchmark.md) (German).
* [Research notes](docs/research-notes.md) · [Development log](docs/development-log.md).
* Reference: [IR](docs/ir.md), [pipelines](docs/pipelines.md), [adapters](docs/adapters.md), [REST API](docs/api.md),
  [experiments](docs/experiments.md), [security](docs/security.md), [licensing](docs/licensing.md),
  [user guide (German)](docs/ANLEITUNG.md).
* Historical: [verification log](docs/verification.md), [capability matrix](docs/capabilities.md).

## Repository layout

```
src/pdfa11y/
  ir/            typed IR, validation, JSON IO + migrations
  ports/         stage adapter port
  adapters/      parsing, ocr, layout, structure, enrich, writer, validation, ai
  pipeline/      YAML config, registry/capabilities, engine, router, context
  application/   services (CLI/API core), experiments
  infrastructure settings, capabilities, db (SQLAlchemy), storage
  workers/       DB-backed queue, process-isolated execution
  api/           FastAPI app
  config/        pipelines/*.yaml, requirements.yaml
  devtools/      fixture generator, structure-tree inspector
tests/           pytest (includes a scripted test-only Messages API stand-in)
fixtures/        pilot/ and eval/ synthetic PDFs + manifest.json (ground truth)
experiments/     experiment specs
examples/        actual outputs of example runs
docs/            documentation
```
