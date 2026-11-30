# Architecture

Status: describes the code as of 2026-11-14 (package `pdfa11y` 0.1.0, IR schema 1.1.0). Historical development is
recorded in [development-log.md](development-log.md); the rationale of individual choices is in
[design-decisions.md](design-decisions.md).

## 1. Overview

The repository contains two independent Python packages:

| Package | Location | Role | Depends on the other? |
|---|---|---|---|
| **pdfa11y** | `src/pdfa11y/` | Remediation framework: parses a PDF, infers or reuses a logical structure, writes a tagged PDF, validates it. Exposed as CLI, REST API and worker processes. | No |
| **pdfeval** | `pdfeval/src/pdfeval/` | Evaluation framework: scores *any* PDF against the 43 requirements of the thesis catalogue (deterministic T, semantic S, combined Q). | No (ADR-0001 in `pdfeval/docs/adr/`) |

The separation is deliberate: the evaluator must not share code with the system it evaluates, so that evaluation
results are not an artefact of the remediation code (see [design-decisions.md](design-decisions.md), D1, and
pdfeval ADR-0001). pdfa11y also contains a smaller internal evaluation (structural checks, veraPDF, ground truth)
that runs inside each pipeline. After every run, `application/services.py::execute_run` starts the deterministic part
of pdfeval as an external program on the output (`adapters/validation/pdfeval_runner.py`, D40); pdfeval still imports
nothing from pdfa11y. See [evaluation.md](evaluation.md) for how the two relate.

Architectural style of pdfa11y: a **modular monolith with ports and adapters**. Each processing stage is a port
(`ports/stage.py::StageAdapter`); every technology is an adapter registered by name
(`pipeline/registry.py`). Pipelines are declarative YAML files that select one adapter (plus fallbacks) per step.
All entry points share one application service (`application/services.py::Service`).

```mermaid
flowchart TB
    subgraph Entry["Entry points"]
        CLI["CLI (typer)<br/>cli.py"]
        API["REST API (FastAPI)<br/>api/app.py + api/auth.py"]
        WK["Worker pool<br/>workers/worker.py"]
    end
    SVC["Application service<br/>application/services.py · experiments.py"]
    ENG["Pipeline engine<br/>pipeline/engine.py"]
    RT["Router (auto)<br/>pipeline/router.py"]
    CFG["Pipeline YAML + validation<br/>config/pipelines/*.yaml · pipeline/config.py · registry.py"]
    AD["Stage adapters<br/>adapters/*"]
    IR["Intermediate Representation<br/>ir/models.py · validation.py · io.py"]
    AI["AI gateway<br/>adapters/ai/gateway.py"]
    EXT["External tools<br/>veraPDF · Tesseract · Java/OpenDataLoader ·<br/>isolated uv envs (RapidOCR, PaddleOCR, EasyOCR, Docling, DocLayout-YOLO)"]
    DB[("SQLite / SQLAlchemy<br/>infrastructure/db.py")]
    ST[("Content-addressed storage<br/>infrastructure/storage.py")]
    CLI --> SVC
    API --> SVC
    WK --> SVC
    SVC --> ENG
    SVC --> DB
    SVC --> ST
    ENG --> CFG
    ENG --> RT
    ENG --> AD
    AD <--> IR
    AD --> AI
    AD --> EXT
    AI --> PROV["Providers: unigpt · anthropic · openai · gemini · ollama · litellm"]
```

## 2. Module responsibilities

| Module | Responsibility | Key types / functions |
|---|---|---|
| `cli.py` | Command line (`process`, `fix`, `evaluate`, `batch`, `compare`, `rerun`, `show`, `inspect`, `capabilities`, `pipelines`, `ir`, `experiment`, `serve`, `worker`, `fixtures`, `cleanup`, `keys`) | `process`, `_print_summary`, `_publish_pdf` |
| `api/app.py`, `api/auth.py` | REST API (21 routes), API keys with grants, quotas and rate limit | `create_app`, `KeyStore` |
| `application/services.py` | Ingest, job/run creation, run execution, manifests, reruns, comparisons | `Service.execute_run`, `Service.rerun` |
| `application/experiments.py` | Experiment matrix (documents × pipelines × repeats) | `run_experiment` |
| `workers/worker.py` | DB-backed queue, one spawned subprocess per run with hard timeout | `WorkerPool`, `run_isolated`, `recover_stale` |
| `pipeline/config.py` | Pydantic schema of pipeline YAML, step conditions, router section | `PipelineConfig`, `StepConfig`, `RouterConfig`, `CONDITIONS` |
| `pipeline/registry.py` | Adapter registry, capability check, static pipeline validation | `register`, `validate_pipeline` |
| `pipeline/engine.py` | Executes steps: conditions, capability checks, fallbacks, caching, IR validation, snapshots, auto-routing | `Engine.run`, `Engine._run_step` |
| `pipeline/router.py` | Content-driven choice of baseline / baseline_title / hybrid / figures / preserve; records why a configured model is not used (`genai_unavailable`, D76) | `document_features`, `select_route`, `math_font_chars` |
| `pipeline/execution_report.py` | Human/machine-readable report per run | `build_execution_report`, `render_text` |
| `ports/stage.py` | Stage enum, adapter base class, result type | `Stage`, `StageAdapter`, `StageResult` |
| `ir/` | Typed, versioned IR; invariant validation; JSON I/O with migrations | `DocumentIR`, `validate_ir`, `migrate` |
| `adapters/parsing/` | Stage 1 | `PikePDFParser` |
| `adapters/ocr/` | Optional text recovery | `RapidOCRText`, `PaddleOCRText`, `EasyOCRText`, `TesseractOCR`, `text_layer.add_text_layer` |
| `adapters/layout/` | Stage 2: grounded glyph/graphic extraction, lines, XY-cut regions | `grounded.iter_page_primitives`, `PdfminerGroundedLayout`, `xycut` |
| `adapters/structure/` | Stage 3: rule-based, existing tags, external layout tools | `RuleBasedStructure`, `ExistingTagsStructure`, `regions.build_from_regions` |
| `adapters/enrich/` | Stage 4: language, title, alt-text policy, formulas, navigation links | `RuleSemantics`, `FormulaRecognition`, `NavigationLinks` |
| `adapters/ai/` | GenAI adapters and providers | `GenAIAltText`, `GenAILongDescription`, `LLMStructureRefiner`, `GenAITables`, `VLMPageStructure`, `AIGateway` |
| `adapters/writer/` | Stage 5: content tagging, structure tree, PDF/UA repairs, PDF/UA-2, footnotes, ToUnicode, standard-font substitutes, bookmarks | `PikePDFStructWriter`, `content_tagger.tag_page`, `ua_fixups.apply`, `ua2.apply`, `std_fonts`, `outline_titles.bookmark_title` (D39) |
| `adapters/validation/` | Stage 6: independent structural checker, veraPDF, ground truth, conformance gate, report aggregation | `run_structural_checks`, `run_verapdf`, `ConformanceGate`, `aggregate` |
| `adapters/external/` | Runner scripts executed in isolated environments (no pdfa11y imports) | `paddle_runner.py`, `docling_runner.py`, ... |
| `infrastructure/` | Settings (`.env`), capability discovery, database, storage, in-memory user AI keys | `get_settings`, `get_capability`, `Database`, `LocalStorage`, `secrets.VAULT`, `secrets.redact` |
| `devtools/` | Synthetic fixtures, structure-tree inspector | `generate_all`, `structure_tree` |

Implementation-level detail per module: [implementation.md](implementation.md).

## 3. Processing architecture

### 3.1 Stages

The engine knows seven stage identifiers (`ports/stage.py::STAGE_ORDER`). They map onto the seven processing stages
used in the thesis as follows; the full description of each stage is in
[processing-pipeline.md](processing-pipeline.md).

| Thesis stage | Engine stage(s) | Default adapters |
|---|---|---|
| 1 PDF Parsing | `parse` (+ optional `text_recovery`) | `pikepdf_parser` (incl. Unicode of TeX math fonts by glyph shape, D75); OCR `rapidocr` (`tiny`, D73) → `paddleocr` → `tesseract_ocr` → `none` (D47) |
| 2 Layout and Feature Extraction | `layout` | `pdfminer_grounded` |
| 3 Document Structure Analysis | `structure` | `rule_based`, `existing_tags`, `llm_refine`, `tableformer_tables` (D72), `genai_tables` |
| 4 Semantic Tagging and Enrichment | `enrich` (chain) | `rule_semantics`, `genai_title` (D65), `contrast_repair`, `formula_recognition`, `genai_alt_text`, `genai_long_description`, `navigation_links`, `strikethrough` (D74), `word_spaces` |
| 5 Structure Tree Construction and Reading Order | `write` | `pikepdf_struct_writer` |
| 6 Accessibility Remediation | `write` (inside the writer) | `ua_fixups`, `tounicode`, `footnotes`, `ua2`, `conformance_gate` |
| 7 Validation and Evaluation | `validate` | `structural_checks`, `verapdf`, `ground_truth`; after every run the deterministic part of `pdfeval` (D40; switched off locally and on the VM via `PDFA11Y_PDFEVAL=off`); semantic `pdfeval` separately |

Stages 5 and 6 are one engine stage because the repairs operate on the written PDF object graph; they are separate
modules, not separate adapters.

### 3.2 Data flow

```mermaid
flowchart LR
    SRC["source.pdf<br/>(read-only, SHA-256)"] --> P["parse"]
    P -->|DocumentIR: metadata, fonts,<br/>page features, existing tree| O{"needs_ocr?"}
    O -->|yes| OCR["text_recovery<br/>→ working.pdf with<br/>invisible text layer"]
    O -->|no| L
    OCR --> L["layout"]
    L -->|spans, lines, graphics,<br/>regions, content digest| R{"auto?"}
    R -->|router| S
    R -->|fixed pipeline| S["structure"]
    S -->|elements tree<br/>(proposed)| E["enrich chain"]
    E -->|alt, lang, title,<br/>formulas, links| W["write"]
    W -->|output.pdf + write_mapping.json| G["conformance_gate"]
    G --> V["validate"]
    V --> REP["evaluation_report.json<br/>verapdf_report.json"]
    W -.->|operator digest check| L
```

All information between stages travels in the **IR** (`ir/models.py`, documented in [ir.md](ir.md)). After the
`layout`, `structure` and `enrich` stages the engine validates the IR (`ir/validation.py`); an invalid IR fails the
stage and is never written. After every stage a snapshot is written (`snapshots/NN_<stage>_<adapter>.json`), which
enables reruns from any stage (`pdfa11y rerun`, `POST /runs/{id}/rerun`).

### 3.3 Supported processing approaches

| Pipeline | Approach | GenAI | Status |
|---|---|---|---|
| `auto` (default) | Prelude parse → OCR → layout, then the router selects `preserve`, `hybrid`, `figures`, `baseline_title` or `baseline` | depending on route | implemented |
| `baseline` | Deterministic/heuristic rebuild of the structure tree | no | implemented |
| `baseline_title` | Baseline + GenAI title when no usable title exists (D66) | yes (LLM, title only) | implemented |
| `figures` | Baseline + GenAI title + VLM alt text and long descriptions (D56) | yes (LLM, VLM) | implemented |
| `hybrid` | Baseline + LLM structure refinement + VLM formulas + VLM alt text | yes (LLM, VLM) | implemented |
| `preserve` | Keep a usable existing structure tree; selective verified repairs | optional (VLM alt text) | implemented |
| `image_first` | VLM segments rendered pages; regions aligned to PDF lines | yes (VLM) | experimental; rejected in the benchmark |
| `opendataloader`, `docling`, `doclayout_yolo`, `paddle_layout` | External layout model as structure source, grounded by pdfa11y | no | implemented; rejected in the benchmark |
| `opendataloader_tagged` | External tool writes the tagged PDF itself | no | implemented; rejected in the benchmark |
| `easyocr`, `paddleocr`, `rapidocr`, `formulas` | Baseline variants (OCR engine, local formulas) | no | implemented |
| `fix_metadata` | Document-level fixes only | no | implemented |
| `evaluate` | Validation only | no | implemented |

"Rejected in the benchmark" means measured worse than the default on the benchmark corpus
([technology-benchmark.md](technology-benchmark.md)); the pipelines remain available for comparison.

## 4. Core invariants

### 4.1 Grounding

1. Analysis adapters (rules, external layout tools, LLM, VLM) may propose roles, order, alt text and grouping only
   by referring to **existing IR primitives** (span, line, graphic and annotation IDs).
2. Spans are tied to `(page, op_index, glyph range)` of the content stream parsed by pikepdf; graphics to operator
   ranges; annotations to `/Annots` indices (`adapters/layout/grounded.py`).
3. The writer is the only component that modifies PDF objects. It re-parses each page, compares the operator digest
   with the IR and refuses to write on mismatch (`GroundingError`), then wraps exactly the claimed operators or
   glyph ranges in marked content.
4. The independent checker (`adapters/validation/structural.py`, which imports nothing from the writer) verifies the
   MCID ↔ structure ↔ ParentTree round trip and that all painted content is tagged or an artifact.

Consequence: model output cannot introduce text that is not in the PDF; an invented ID or text has nothing to bind
to and is rejected (recorded as a `Decision`).

### 4.2 No silent substitution

A missing capability or a crashing adapter leads either to a declared fallback (recorded as `Decision` with
`fallback=true` and in the stage record's `fallback_from`) or to the run status `unavailable` / `failed`. An
optional step that fails is rolled back to the IR before the step (`Engine.run`). The status `partial` signals that
an optional step did not apply.

### 4.3 Evidence-gated conformance claims

The writer never writes a PDF/UA identification. `conformance_gate` adds `pdfuaid:part` to a candidate copy and keeps
it only if veraPDF (`ua1` for PDF 1.x, `ua2` for PDF 2.0) reports zero failed rules for that exact file. This claim
covers the machine-checkable rules only (see [accessibility-requirements.md](accessibility-requirements.md)).
When the candidate is kept, the later `verapdf` validation step reuses this run for the identical bytes instead of
validating them again (D42).

## 5. Automatic routing

The router runs once, after the `layout` step of the `auto` prelude (`Engine.run`). It computes document features
(`router.document_features`) and evaluates rules in order; the first match wins. The rule set was revised on
2026-11-07 based on the pipeline benchmark ([technology-benchmark.md](technology-benchmark.md), decision D25).

| Rule | Condition | Route |
|---|---|---|
| R0 `no_text` | no text even after OCR | baseline (graphics only) |
| R1 `usable_existing_tags` | existing tree usable (`TaggingState.usable`: ParentTree consistent, no untagged MCIDs, no dangling MCIDs, ≥ 99 % of text pages tagged, no untagged visible glyphs, only standard or role-mapped roles) | preserve |
| R2 `genai_benefit` | (uncaptioned large images ≥ `uncaptioned_figures_min` **or** characters in math fonts ≥ `formula_chars_min`) and LLM **and** VLM available with consent | hybrid |
| R2b `genai_benefit_without_genai` | the same benefit, but no provider or no consent | baseline, recorded as fallback from hybrid |
| R2c `captioned_figures` | figure captions or large images on at least one digital (non-scan/non-OCR) page, VLM available with consent, `captioned_figures_genai` (default true) (D56) | figures (baseline + `genai_alt_text`, `genai_long_description`) |
| R3 `scanned_after_ocr` | scanned or OCR pages | `baseline_title` if an LLM is available (D66), else baseline |
| R4 `default_deterministic` | otherwise (no figures, or figures without a VLM: the caption stays the provisional alt text, `needs_review`) | `baseline_title` if an LLM is available (D66), else baseline |

Availability of the `llm` and `vlm` roles comes from the capability check; for remote providers it queries the model
list with two retries on network errors, 429 and 5xx and a 300-s cache (D76). When a configured provider is not used,
the routing decision carries `genai_unavailable` with the reason.

"Uncaptioned figures" is a heuristic: number of images covering more than 1 % of the page area minus the number of
caption-like strings ("Abbildung 3", "Fig. 2", ...) in the text (`document_features`). The feature `complexity` is
still computed and stored, but no longer used for routing.

Every run writes `execution_report.json` (`pipeline/execution_report.py`): requested and selected pipeline, rule and
reason, document characteristics, technology and status per stage, decisions, fallbacks and GenAI usage.

## 6. Run lifecycle and persistence

```mermaid
sequenceDiagram
    participant C as Client (CLI/API)
    participant S as Service
    participant DB as Database
    participant W as Worker
    participant E as Engine
    C->>S: ingest(file)
    S->>DB: Document (sha256, immutable copy in storage)
    C->>S: submit(pipeline, options)
    S->>DB: Job + Run(status=queued)
    W->>DB: atomic claim (UPDATE ... WHERE status='queued')
    W->>W: spawn subprocess (hard timeout)
    W->>S: execute_run(run_id)
    S->>E: Engine.run(pipeline, context)
    E-->>S: RunOutcome (status, stages, IR, artifacts, route)
    S->>DB: Run status, metrics, StageRun rows, Artifact rows
    S-->>C: run dir: output.pdf, ir.json, snapshots/, manifest.json,<br/>execution_report.json, evaluation_report.json,<br/>verapdf_report.json, write_mapping.json, ai_calls.json
```

- Database tables (`infrastructure/db.py`): `Document`, `Job`, `Run`, `StageRun`, `Artifact`, `ApiKey`, `KeyGrant`.
  SQLite by default; PostgreSQL via `PDFA11Y_DATABASE_URL` (not tested).
- Storage (`infrastructure/storage.py`): content-addressed, read-only sources (`storage/sources/<sha256>.pdf`), one
  directory per run. An S3 adapter exists only as the `ArtifactStorage` protocol, not as an implementation.
- Caching (`Engine._cache_get/_cache_put`): IR and working PDF of the stages `parse`, `text_recovery`, `layout`,
  keyed by source hash, upstream key, adapter name, version, parameters and a hash of the package source. Adapters
  with `deterministic = False` (all GenAI adapters) are never cached. The cache is keyed by content, so a hit takes the
  file name of the current run, not of the run that filled it (D70).
- Documents are stored once per content hash; `key_grants.label` keeps the file name per API key, so a key never sees
  the name under which another key uploaded the same file (D70).
- The CLI additionally copies remediated PDFs to `out/` (`PDFA11Y_AUTO_OUT`, default `out`).
- Runs with a user's own AI key carry only `byok: {ref, provider, model}` in `Run.options`. When the embedded worker
  claims such a run, it takes the key from `secrets.VAULT` and passes it to the spawned child as a start argument;
  the child sets it as the provider's environment variable for itself only. Without the key (other worker process,
  restart, expiry) the run fails with a message to resubmit (D27).

## 7. Deployment

The same code reaches users in two ways (D41). The API calls are identical; only the address, the authentication and
the source of AI keys differ.

| | Shared API on the university VM | Local container |
|---|---|---|
| Status | implemented, in operation since 2026-11-09 | implemented (D41); built and run on macOS only (L-OPS-12) |
| Host | OpenStack VM `pdfa11y-uni`, Ubuntu 24.04, x86-64; reachable only from the university network or VPN | the user's computer: Docker on Linux, Docker Desktop on macOS, Docker inside WSL 2 (Ubuntu) on Windows |
| Installation | native: `uv` environments under `/opt/pdfa11y/app` (and `app/pdfeval`), systemd services, updated with `deploy/server/update.sh` (rsync allowlist) | image `pdfa11y:local` from `Dockerfile` (`ubuntu:24.04`, `linux/amd64`), started with `docker-compose.yml` |
| Entry point | `pdfa11y serve` behind a reverse proxy with TLS | `pdfa11y serve` on `127.0.0.1:8000`; CLI via `docker compose run` with the folder `./work` mounted at `/work` |
| Worker | embedded worker, concurrency 2 since 2026-11-20 (`PDFA11Y_WORKER_CONCURRENCY=2`, before 1; oldest queued run first; L-OPS-18) | embedded worker, concurrency 1 |
| Authentication | API keys required (`api/auth.py`), issued by the author | off (`PDFA11Y_API_AUTH=off`); the port is bound to the loopback interface only |
| AI | shared uniGPT key behind LiteLLM (budgeted virtual key) for keys with GenAI permission (default since D49); users' own OpenAI, Anthropic or Gemini keys per request (D27) | off unless the user puts their own key and consent into `.env` |
| Data | `/var/lib/pdfa11y` | Docker volume `pdfa11y-data` mounted at `/data` |
| Documentation | `deploy/server/README.md` (German) | [ANLEITUNG.md](ANLEITUNG.md) section 12 (German), D41 |

```mermaid
flowchart LR
    U["User (curl, browser, scripts)"]
    subgraph VM["University VM (Ubuntu 24.04, x86-64)"]
        PX["Reverse proxy (TLS)"] --> API1["pdfa11y serve<br/>API keys required"]
        API1 --> LL["LiteLLM proxy<br/>shared uniGPT key, budget"]
    end
    subgraph PC["User's computer"]
        subgraph CT["Container pdfa11y:local (Ubuntu 24.04, linux/amd64)"]
            API2["pdfa11y serve<br/>auth off"]
        end
        VOL[("volume /data")]
        WRK[("./work → /work")]
        API2 --- VOL
        API2 --- WRK
    end
    U -->|"university network/VPN<br/>X-API-Key"| PX
    U -->|"127.0.0.1:8000"| API2
    LL --> UG["uniGPT"]
    API2 -.->|"only with the user's own key in .env"| UG
```

Both variants use the same toolchain:

- Ubuntu 24.04 packages for Python 3.12, OpenJDK 21, Tesseract 5 (deu, eng) and libgl1;
- veraPDF 1.30.3;
- `uv` environments built from the same lock files;
- pdfeval next to pdfa11y for the hook of D40.

The container is pinned to `linux/amd64` because PaddlePaddle 3.3.1 has no Linux ARM wheels. The oneDNN handling of
R-24 therefore applies in both variants. On the VM, D40 is not yet deployed (see `deploy/server/README.md`).

## 8. Cross-cutting concerns

| Concern | Mechanism | Where |
|---|---|---|
| Configuration | Environment variables, `.env` loaded at start | `infrastructure/settings.py`, `.env.example` |
| Capability discovery | Probes binaries, isolated environments, AI roles; cached | `infrastructure/capabilities.py` |
| Consent for external AI | `PDFA11Y_ALLOW_EXTERNAL_AI=true` required for remote providers | `adapters/ai/gateway.py` |
| Cost control | `PDFA11Y_MAX_CREDITS`, `PDFA11Y_MAX_COST_USD` checked before each AI call; on a public server additionally the budget of the LiteLLM virtual key for the shared uniGPT key | `AIGateway._check_budget`, `deploy/server/litellm/` |
| User AI keys (REST API) | `X-AI-Key` for OpenAI, Anthropic, Gemini; kept in the API process's memory, passed to the run's child process as a start argument, never stored; redacted from AI errors (D27) | `api/app.py::_byok`, `infrastructure/secrets.py`, `workers/worker.py` |
| Provenance | `Provenance` and `Evidence` on every element; `Decision` list; `history` per stage | `ir/models.py` |
| Logging | Python logging; document text is not logged; AI ledger stores hashes, not content | `cli._setup_logging`, `AIGateway.call` |
| Isolation of heavy or differently licensed tools | Separate `uv run --no-project --with <tool>==<version>` processes exchanging JSON | `adapters/external/`, `adapters/structure/external.py` |
| Security of inputs | `%PDF-` header check, size and page limits, spawned processes with timeout, prompt fencing | [security.md](security.md) |

## 9. Related documents

- [processing-pipeline.md](processing-pipeline.md): each stage in detail.
- [ir.md](ir.md): IR schema.
- [pipelines.md](pipelines.md): YAML reference.
- [adapters.md](adapters.md): how to write an adapter.
- [api.md](api.md): REST API.
- [technology-stack.md](technology-stack.md): libraries, tools and models.
