# Architecture

## Two complementary views

### Functional view: the six processing stages (thesis Figure 11)

```
 source.pdf (immutable)
     │
 ① PDF Parsing ──────────── adapters/parsing/pikepdf_parser.py
     │  metadata, fonts, annotations, page features, scanned evidence,
     │  existing StructTreeRoot + ParentTree consistency
     │  (optional) Text recovery ── adapters/ocr/tesseract.py (invisible OCR layer -> new working PDF)
 ② Layout Extraction ────── adapters/layout/{grounded,pdfminer_layout,xycut}.py
     │  glyphs -> word spans (op_index, glyph range), lines, graphics per operator unit,
     │  XY-cut regions/columns, orientation handling
 ③ Structure Analysis ───── adapters/structure/{rule_based, existing_tags}.py
     │                         adapters/ai/stage_adapters.py: llm_refine, vlm_page_structure
     │  reading order, headings/levels, paragraphs (+continuations), lists, ruled tables,
     │  figures + captions, artifacts, links
 ④ Semantic Enrichment ──── adapters/enrich/rule_semantics.py, ai: genai_alt_text
     │  language, title, alt text policy, decorative verification
 ⑤ Structure Construction ─ adapters/writer/{pikepdf_writer, content_tagger}.py
     │  BDC/EMC + MCIDs, StructElems, ParentTree, OBJR, attributes, metadata, bookmarks
     │  conformance_gate: evidence-gated pdfuaid identification
 ⑥ Validation & Evaluation ─ adapters/validation/{structural, verapdf, ground_truth, evaluation}.py,
        ai: genai_semantic_eval  -> requirement-level EvaluationReport
```

Stages ② to ⑤ pass information through the **IR** (`ir/models.py`), which is
versioned, validated and snapshotted after every stage. These are the "green
transitions" of Figure 11, implemented as data rather than log messages.
Integrated remediation tools would be adapters covering several stages. None
is bundled; see `docs/decisions.md` D5.

### Logical view: responsibilities (thesis Figure 13)

```
          ┌──────────────┐   ┌──────────────────┐
          │  CLI (typer) │   │ REST API (FastAPI)│  api/app.py, cli.py
          └──────┬───────┘   └────────┬─────────┘
                 └──────────┬─────────┘
                    Application services            application/services.py, experiments.py
             (ingest, runs, rerun, compare, batch, experiments, manifests)
                 │                         │
      Orchestration / Engine        Job & run tracking           pipeline/engine.py, router.py
  (conditions, fallbacks, routing,   (SQLAlchemy: documents,      infrastructure/db.py
   caching, snapshots, timing)        jobs, runs, stages, artifacts)
                 │                         │
   Configurable pipelines (YAML)     Worker pool (spawned          config/pipelines/*.yaml
   + adapter registry/capabilities    subprocess per run)           pipeline/{config,registry}.py
                 │                                                  workers/worker.py
   Stage adapters (ports & adapters) ─── IR ─── Artifact storage    adapters/*, ir/*, infrastructure/storage.py
                 │
   AI provider gateway (roles, consent, schema validation, ledger)   adapters/ai/{gateway,anthropic_provider,ollama_provider}.py
   Evaluation (structural, veraPDF, ground truth, GenAI judge)       adapters/validation/*
```

Remediation, deterministic fixing and evaluation can each be called on their own:

| Capability | CLI | API | Pipeline |
|---|---|---|---|
| End-to-end remediation | `pdfa11y process` | `POST /jobs/remediate` | `auto`, `baseline`, `hybrid`, `image_first`, `preserve` |
| Deterministic fixing only | `pdfa11y fix` | `POST /jobs/fix` | `fix_metadata` |
| Evaluation only | `pdfa11y evaluate` | `POST /jobs/evaluate` | `evaluate` |

## The grounding invariant

1. Analysis adapters may propose roles, order, alt text and grouping, but only
   by referring to **existing IR primitives** (span, line, graphic and
   annotation IDs).
2. Spans are tied to `(page, op_index, glyph range)` of the pikepdf-parsed
   content stream. Graphics are tied to operator ranges, and annotations to
   `/Annots` indices.
3. The writer (`pikepdf_writer`) is the only component that edits PDF objects.
   It re-parses each page, checks the operator digest against the IR (and
   refuses on mismatch), and wraps exactly the claimed operators or glyph
   ranges.
4. The independent checker (`validation/structural.py`, no writer imports)
   then verifies:
   * MCID ↔ structure ↔ ParentTree round trip;
   * that all painted content is tagged or marked as artifact;
   * nesting, roles, alt text, tables, lists, links, language, title, fonts
     and bookmarks.

## Run lifecycle

```
POST /jobs/remediate ──> documents (sha256, immutable copy) ──> runs(status=queued)
worker: claim (atomic) ──> spawn subprocess ──> Service.execute_run
   engine: parse ─> [OCR] ─> layout ─> (auto: route) ─> structure ─> enrich ─> write ─> gate ─> validate
   outputs per run dir: output.pdf, ir.json, snapshots/*.json, evaluation_report.json,
                        verapdf_report.json, write_mapping.json, ai_calls.json, manifest.json
DB: runs(status, metrics, route), stage_runs(timing, status, cache_hit, usage), artifacts(sha256)
```

## Automatic routing rules (`pipeline/router.py`)

These are evaluated after parse, OCR and layout; the first match wins. Each
decision is stored with the features it used.

| Rule | Condition | Route |
|---|---|---|
| R0 | no text even after OCR | baseline (graphics only) |
| R1 | existing tree usable (ParentTree consistent, no untagged visible text, standard roles) | preserve |
| R2 | complex (multi-column, ruled tables, or uncaptioned figures) **and** a GenAI provider is available with consent | hybrid |
| R2b | complex but no provider / no consent | baseline, recorded as a fallback from hybrid |
| R3 | scanned pages (OCR layer added) | baseline |
| R4 | otherwise | baseline |

Per page, the `needs_ocr` condition decides OCR (image coverage ≥ 50 %, < 10
visible characters). Pages with perpendicular text are analysed in unrotated
user space; that decision is also recorded.
