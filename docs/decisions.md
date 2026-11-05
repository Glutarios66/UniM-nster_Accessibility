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
* **Font hygiene (addendum).** Office exports often write an incomplete
  `/CIDSet` (veraPDF 7.21.4.2-2), which alone blocks the identification. The
  writer removes `/CIDSet` from font descriptors (`drop_cidsets`, default on):
  it is optional and does not affect rendering or text. A file that declares
  PDF/A-1, where CIDSet is mandatory, keeps it and gets the issue
  `write.cidset_kept_pdfa1`.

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

## D13 — Navigation enhancement (beyond conformance)

The `navigation_links` adapter (stage `enrich`, in all content pipelines, optional) adds links the
source document lacks. They help every reader, not only screen-reader users: plain-text
cross-references ("Kapitel 3.2", "Kap.9", "Abbildung 4", "Tabelle 2", "Section 2"), table-of-contents
lines with dot leaders, and URLs or e-mail addresses written as text.

- **Content is unchanged.** Links are annotations with `/Border [0 0 0]` and no appearance stream,
  so the pages render pixel-identically (test `test_pages_visually_unchanged`, and the integrity check
  in `pdfeval compare`). Changes to colour, size, layout or wording are out of scope: they would
  change the author's document.
- **Precision before recall.** A link is created only when the target is unique: exactly one heading
  with that number, or exactly one caption "Abbildung 4". The following are never linked:
  - references followed by "des/der/of" ("Kap. 7 des Antrags" points to another document);
  - enumerations with a number that does not exist ("Kap. 7 und 12");
  - ranges ("Kap. 6–7");
  - self-references (the heading or caption itself);
  - text already covered by a link;
  - rotated pages.

  Letter-spaced numbers ("Kap.1 0" = 10) are joined only when there is no word gap. Unresolved
  references are reported as `enrich.nav_unresolved_reference`.
- **Tagging.**
  - `rebuild` mode: the reference words move into a new `Link` element (MCIDs + OBJR); inside `TOCI`
    the chain is `TOCI > Reference > Link` (ISO 32005).
  - `preserve` mode: the existing tree is kept, and the writer nests a `Link` (OBJR) into the element
    that owns the text (with a `Reference` wrapper under `TOCI`).
- **Destinations.** There are two:
  - a page destination (`/D`, for all viewers);
  - a structure destination (`/SD`, PDF/UA-2 8.8).

  Bookmarks whose title uniquely names a heading also get `/SD`.
- **Link text** for assistive technology (`/Contents`): "Gehe zu Abschnitt 7. Diskussion … (PDF-Seite 33)".
- **Measured independently.** `pdfeval` reports a separate, informative *Navigationsprofil*. It is not
  part of T/S/Q, because the 43 requirements do not demand cross-reference links.
- **URLs broken across lines.**
  - Joined only when unambiguous: a dot at the line end followed by a TLD-like start (`uni-muenster.` + `de/event/…`), or a slash followed by a lowercase ASCII path that is not a prose word.
  - A URL broken at a hyphen is **not linked** and is reported as `enrich.nav_ambiguous_url_wrap`. The hyphen may be part of the URL (`behinderte-und-chronisch…`) or typographic hyphenation (`meldeangelegen-heiten`). A first version joined such URLs and produced truncated targets; the independent measurement in `pdfeval` caught this.
- **Not yet covered:** footnote ↔ note links, bibliography citations ("[12]", "(Müller 2020)") and
  page references ("S. 17"), which need printed page labels.

## D14 — LiteLLM proxy as the single model endpoint

* **Context.** Several providers (Claude, uniGPT, Ollama) each had their own client and their own
  cost bookkeeping. There was no total across runs and tools, and no spending limit.
* **Decision.**
  - A LiteLLM **proxy** (`deploy/litellm/`) is an additional provider `litellm`. It runs as a separate
    process; no LiteLLM code is imported into pdfa11y or pdfeval.
  - The request logic for OpenAI-compatible endpoints lives once in `openai_compat.py`. `unigpt` and
    `litellm` are thin subclasses of it.
  - Model facts (vision, local/remote, reasoning budget, JSON mode, cost unit) come from the proxy's
    `model_info`. When they are missing, the client is conservative: no images, treated as external.
  - Consent, schema validation, grounding and the ledger stay in pdfa11y. The ledger also records
    `served_by` (actual model and backend).
* **Consequences.**
  - **Budgets.** Spend and budgets are per virtual key (one per tool). They need the proxy's Postgres.
  - **Units.** USD and uniGPT credits are never added up. Keys are restricted to models of one unit;
    per-model budgets inside one key need a LiteLLM enterprise licence.
  - **uniGPT cost.** uniGPT is itself a LiteLLM proxy, and our proxy uses the cost uniGPT reports
    (1.0 per 1M tokens). This differs from the credit table in the uniGPT docs; both figures are recorded.
  - **Supply chain.** Pinned version (1.105.3, ≥ 2 weeks old) and `--exclude-newer` for its dependencies.
  - **Fallback.** The direct providers remain available.


## D15 — Deterministic PDF/UA-1 repairs on the written file
* **Context.** The batch run over the Test Files (2026-11-04) left 2/13 files without veraPDF UA-1
  failures. Besides missing alt text, the blockers were small, mechanical defects: nested lists directly
  under `LI`, irregular table grids, `TH` without `Scope`, skipped heading levels, links without
  `/Contents`, unnamed optional-content configurations, incomplete `CharSet`s, `.notdef` references,
  non-embedded Arial/Times, fonts without a Unicode mapping, and author `/Artifact` marks inside forms
  that ended up nested in tagged content.
* **Decision.**
  - `adapters/writer/ua_fixups.py` repairs these on the finished structure tree. It runs in rebuild
    *and* preserve mode, and each repair is counted in `write_mapping.json` (`ua_fixups`).
  - **Tables.** Short rows are completed from cell geometry where the IR has boxes. Otherwise the last
    cell gets a `ColSpan`.
  - **Headings.** Gaps are closed and levels are never deepened.
  - **Fonts.** Repairs never change appearance:
    - A non-embedded font is embedded only if it is the same font program, either as a same-family
      subset in the file or as an installed font with the same PostScript name. Widths must match the
      `/Widths` array (≤ 1 unit), glyphs must have outlines, and the licence (`fsType`) must allow it.
    - A `.notdef` reference is removed together with an equal TJ offset.
  - **ToUnicode** (`tounicode.py`) is derived from the font's `cmap` or glyph names. The Mac
    standard-glyph-order hypothesis is accepted only if OCR of the rendered glyphs agrees ≥ 0.85;
    otherwise nothing is written and an ERROR issue is raised.
  - **Author artifact marks in forms.** These are kept in the IR (`TextSpan.source_artifact`), and
    form text marked by the author becomes an artifact.
  - **Vector-cluster figures.** They no longer swallow body text: lines that leave the cluster, two or
    more sentence-like lines, or more than 400 characters keep the text as text.
* **Consequences.**
  - Fonts that are neither in the file nor installed (e.g. proprietary corporate fonts) still need a
    re-export from the source.
  - pdfeval's integrity check compares glyphs that were unmapped in the original separately
    (`unmapped_glyphs_recovered`), so a ToUnicode repair is not reported as invented text.

## D16 Structural follow-up repairs after batch 2 (2026-11-05)

Found in the batch-2 evaluation (`out/batch_unigpt_2026-11-04`) and fixed in `ua_fixups.py` / `tounicode.py`,
deterministic, no AI:

- **Caption placement (PER-04, UA-2 8.2.5.27):** a misplaced Caption goes into its Table (first/last child) or L
  (first child only, PDF/UA-1 7.2-40); a Figure and its Caption are grouped in a `Sect`, because the Figure's Alt
  would hide a Caption inside it. Several captions on one side become one Caption with P children. A
  Caption with no Figure/Table/Formula/L next to it is retagged as P.
- **Document root (PER-06, UA-2 8.2.5.2-1):** other root kids are moved into the single Document. A root without
  Document gets one (isced: Part). `_tag_untagged_annotations` now falls back to the Document, not the root.
- **Symbol-font PUA values (PER-19, UA-2 8.4.3):** ToUnicode values U+F0xx of Wingdings/Wingdings 2/Symbol are
  replaced by the Unicode character from a small table of well-documented glyphs. Unknown codes are reported
  (`write.pua_unmapped`), not guessed. CID 0 entries are dropped (they are never shown).
- **Orphan MCIDs in form XObjects (PER-03, PER-06):** rebuild mode now also removes `/StructParents` from form
  XObjects. A stale key 58 collided with a Link entry of the new ParentTree. MCIDs in forms that no MCR with
  `/Stm` points to become `/Span` marked content (Lang/ActualText kept).
- **Infographics (PER-20):** a vector-cluster Figure absorbs at most 150 characters of text
  (`FIGURE_MAX_LABEL_TEXT`). Longer text stays outside as reflowable text, and the graphics stay a Figure.
