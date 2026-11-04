# Architecture decision log

Each entry: context → decision → consequences. Dates refer to the initial
implementation (2026-11-03).

## D1 — Python modular monolith, ports & adapters

* **Context.** The thesis needs exchangeable technologies per stage, controlled
  experiments and a simple local setup.
* **Decision.** A single Python package (`pdfa11y`) with explicit ports
  (`ports/stage.py`, `adapters/ai/base.py`, `infrastructure/storage.py`), adapters
  per stage, a declarative pipeline engine and one application service used by
  the CLI, the REST API and the workers.
* **Consequences.** One process can run everything; adapters can wrap external
  processes (veraPDF/Java, Tesseract) or remote APIs behind the same interface.
  There are no microservices.

## D2 — Grounding by content-stream operator index (core invariant)

* **Context.** Semantic analysis (rules, LLM, VLM) must not be the PDF writer,
  and tags must be attached to exactly the content they describe. Geometry alone
  is ambiguous: text can overlap, appear in Form XObjects, or be drawn in a
  different order from its visual position.
* **Decision.** pdfminer.six's page interpreter is driven with the **exact
  operator list parsed by pikepdf**
  (`adapters/layout/grounded.py`). Every glyph, image and path carries the
  index of the operator that painted it. For text it also records each glyph's
  position inside the operands (TJ element and byte offset). IR spans reference
  `(page, op_index, char_start, char_end)`. Before writing, the writer re-parses
  the page, compares a SHA-256 digest of the operator list with the one stored
  in the IR, and refuses to write on mismatch (`GroundingError`).
* **Consequences.** MCIDs are verifiably connected to content. The structure
  tree is checked by an independent checker (S03) and veraPDF. An AI proposal
  can only reference existing IR IDs or lines; text the model invents has
  nothing to bind to.

## D3 — Glyph-level splitting of text operators

* **Context.** One `Tj`/`TJ` often contains content of several elements: a list
  label plus its body, a link inside a sentence, or text spanning columns in
  LaTeX output.
* **Decision.** Split `Tj`, `TJ`, `'` and `"` at glyph boundaries when the font
  is simple or Identity-H/V. Rendering is unchanged because text-space advances
  are cumulative; a pixel-comparison test checks this
  (`tests/test_tagging.py::test_text_operator_split_preserves_rendering`). For
  other CMaps and for Form XObjects the majority owner is used and a warning is
  recorded. An element that loses all its content this way is not written.

## D4 — Marked-content nesting rule

* **Decision.** A marked-content sequence never crosses `q/Q`, `BT/ET`,
  `BX/EX` or pre-existing `BMC/BDC/EMC`, and never starts inside a path object.
  A path is one unit, from construction through clipping to painting.
* **Consequences.** There are more MCIDs than strictly necessary (one element
  may own several fragments), but the result is always well nested.
  `ParentTree` entries are created per fragment.

## D5 — Library choices and licences

| Need | Choice | Licence | Reason |
|---|---|---|---|
| Low-level PDF write | **pikepdf** (qpdf) | MPL-2.0 (qpdf Apache-2.0) | Robust object model; content-stream parse/unparse; widely used |
| Glyph geometry, fonts, encodings | **pdfminer.six** | MIT | Mature text decoding; interpreter can be driven op by op |
| Ruled tables | **pdfplumber** | MIT | Line-based table finder on top of pdfminer |
| Rendering | **pypdfium2** | Apache-2.0 / BSD-3 | Fast, permissive; used for VLM input, OCR and visual tests |
| OCR | **Tesseract** (external) | Apache-2.0 | Local, text-only PDF output with a glyphless font |
| Validation | **veraPDF** (external) | GPLv3+ / MPL-2.0 | Reference PDF/UA-1, PDF/UA-2 and WTPDF validator; invoked as a process |
| API | FastAPI / Uvicorn | MIT / BSD | OpenAPI out of the box |
| Persistence | SQLAlchemy + SQLite | MIT / PD | Durable job status without extra services; PostgreSQL via URL |
| GenAI | `anthropic` SDK; Ollama REST via httpx | MIT / BSD | Official SDK; local path without data egress |

* **Rejected.** **PyMuPDF** (AGPL-3.0 or commercial): too restrictive for a
  permissively usable core. **Docling** and **OpenDataLoader**: useful layout
  models, but they produce document models, not tagged PDFs. They would need
  the same alignment step as the VLM pipeline and add heavy dependencies; they
  are listed as future adapters. **LiteLLM**: the gateway needed here is small,
  and provider-specific features such as structured output and refusal
  fallbacks are easier to use directly.

## D6 — Evidence-gated conformance identification

* **Context.** Tagging is not PDF/UA conformance, and `pdfuaid:part` must not
  be a label added "just in case".
* **Decision.** The writer never writes `pdfuaid`. The `conformance_gate` step
  adds `pdfuaid:part=1` to a candidate copy and keeps it only if veraPDF `ua1`
  reports zero failed rules for that exact file. Otherwise the identification
  is withheld and the blocking rules are recorded. The report explains that
  veraPDF covers only the machine-checkable rules.
* **Consequences.** A run may say "PDF/UA-1 identification added" only with
  validator evidence. If veraPDF is absent, nothing is claimed.

## D7 — Target standard

The writer targets PDF 1.7 structure types and PDF/UA-1 semantics: standard
roles only, no RoleMap needed, and `Figure` elements get `/Alt` and a BBox.
PDF/UA-2 and WTPDF can be **validated** (`--profile ua2|wt1a`), but writing
PDF 2.0 namespaces is not implemented and is reported as unsupported in the
capability matrix.

## D8 — Existing structure: preserve and improve before replacing

* **Decision.** The parser validates an existing tree: MCID↔ParentTree round
  trip, dangling references, untagged visible text, and RoleMap. A *usable*
  tree is routed to `preserve`. There the tree is kept, and the IR is improved
  only where an independent rule-based analysis matches the **same MCID
  content exactly**:
  * generic P/Span roles become headings or captions;
  * alt text is derived from captions;
  * high-confidence decorative Figures and pagination become artifacts;
  * untagged annotations get Link/Annot elements;
  * untagged non-text graphics are wrapped as artifacts.

  An unusable tree is rebuilt, and the original structure is still kept in the
  IR (`original_elements`) for comparison.

## D9 — GenAI integration rules

* Provider-independent ports (`AIProvider`), configured per role (`llm`, `vlm`,
  `evaluator_llm`, `evaluator_vlm`), so evaluation can use a different model
  from remediation.
* Remote providers require `PDFA11Y_ALLOW_EXTERNAL_AI=true` (explicit consent);
  Ollama is local.
* Outputs are schema-constrained (`output_config.format`) and validated with
  Pydantic. A schema violation gets one corrective retry.
* All outputs are grounded:
  * IDs must exist and reading orders must be permutations, otherwise the
    proposal is rejected;
  * VLM regions must match PDF lines geometrically **and** textually;
  * low-confidence proposals are recorded but not applied.
* A ledger records model, prompt version and hash, usage, cost and latency, but
  never document text.
* No mock provider exists in production code. Tests use a scripted HTTP stand-in
  for the Messages API, so the real SDK client path is exercised.
* `claude-opus-5-5` is the default Anthropic model. `temperature` is not sent
  because current models reject it, so repeated runs are not deterministic;
  experiments therefore support repeats and report the variance.

## D10 — Jobs and workers

A DB-backed queue with atomic claim (`UPDATE … WHERE status='queued'`). Each
run executes in a **spawned subprocess** with a hard timeout (terminate/kill)
for crash isolation. The API embeds a worker pool by default; standalone
`pdfa11y worker` processes can share the same database. Celery, Redis and
MinIO were not needed for the required scale; the storage and queue ports
allow adding them later.

## D11 — Caching

Stage outputs (IR plus working PDF) for parse, text recovery and layout are
cached under a key built from the source hash, the upstream key, the adapter
name, version and parameters, and a hash of the package source code. Cache use
is reported per stage (`cache_hit`). Non-deterministic (GenAI) adapters are
never cached, so paid calls are never silently replaced by old answers.

## D12 — Datasets

The fixtures are synthetic and reproducible (`pdfa11y fixtures`). They are
split into `pilot` (used while developing heuristics) and `eval` (held out:
different text, page size, fonts and layout). The held-out set must not be used
for tuning. Its results are small-sample indications, not benchmark claims.
Real-world PDFs (for example arXiv papers) can be added under
`fixtures/external/`, which is ignored by git.
