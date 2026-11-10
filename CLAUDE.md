# Instructions for coding sessions in this repository

This repository belongs to the Master's thesis *Design and Implementation of an Open-Source API Framework for PDF
Accessibility Using GenAI*. It contains `pdfa11y` (remediation, `src/pdfa11y/`) and `pdfeval` (independent evaluation,
`pdfeval/`). `pdfeval` must not import `pdfa11y`.

## Documentation is part of every task

Documentation in `docs/` is the knowledge base for development and for writing the thesis. The index is
`docs/README.md`.

**A task that adds, changes, removes, tests or evaluates functionality is complete only when the affected
documentation has been updated.**

After each such change:

1. **Find the affected documents.**

   | Change | Update |
   |---|---|
   | Module structure, data flow, engine, routing | `docs/architecture.md` |
   | Stage behaviour, algorithms, thresholds | `docs/processing-pipeline.md` and the affected figure in `Architektur Grafiken/_build/build_figures.py` (regenerate) |
   | Classes, functions, configuration variables, tests | `docs/implementation.md` |
   | Libraries, tools, models, versions | `docs/technology-stack.md` (and `docs/licensing.md` for new licences) |
   | Significant decision | `docs/design-decisions.md`: new entry and a register row |
   | Effect on an accessibility requirement | `docs/accessibility-requirements.md` |
   | Tests, evaluation methods, results | `docs/evaluation.md` (results with their source) |
   | New or resolved limitation | `docs/limitations.md` |
   | Thesis-relevant insight | `docs/research-notes.md` |
   | Pipeline YAML, IR schema, API | `docs/pipelines.md`, `docs/ir.md`, `docs/api.md` + `scripts/gen_docs.py` |

2. Add an entry to `docs/development-log.md` for every significant change. Skip it for trivial edits such as
   formatting or typos.
3. Check that the documentation still matches the code: names, defaults, thresholds, versions, test counts.
4. Use cross-references instead of copying the same content into several files.

## Rules for content

- **Source of truth.** The implementation is the primary source. Do not document functionality because a comment,
  dependency, configuration entry or README mentions it.
- **Status.** Mark functionality as implemented, partial, infrastructure only, experimental, deprecated or planned.
- **No invention.** Never invent results, benchmarks, model capabilities, compliance or design rationales. Unknown
  rationale is written as "undocumented"; missing measurements as "not evaluated".
- **Classify statements.** Keep measured results (with their source) apart from assumptions and hypotheses. In
  research notes, use [F], [O], [H] and [P].
- **Results.** Record them only from executed runs, tests or logs. Give model identifier, prompt version,
  configuration, date and input. Keep earlier results; mark them as superseded instead of overwriting them.
- **Compliance.** Do not claim standards compliance because related code exists. veraPDF compliance covers only
  machine-checkable rules.
- **Evaluation method.** Automated only; do not introduce manual human evaluation as an implemented method.
- **Requirement IDs.** Use the thesis catalogue (`pdfeval/src/pdfeval/catalog/requirements.yaml`) for requirement
  identifiers. The internal catalogue (`src/pdfa11y/config/requirements.yaml`) uses colliding IDs; see
  `docs/accessibility-requirements.md` §1.
- **Language and format.** Write `docs/` files in clear academic English. Existing German documents (`ANLEITUNG.md`,
  `technology-benchmark.md`, protocols, pdfeval docs) stay in German. Use Markdown, tables for comparisons and
  Mermaid diagrams where they help.

## Working rules carried over from the project

- Secrets (`.env`, the uniGPT key, other provider keys) are never printed or committed. The uniGPT key may go to a
  server only into the root-only `/etc/pdfa11y/litellm.env` and only after confirmation (author's decision
  2026-11-08, D27). OpenAI, Anthropic and Gemini keys never go to a server; users supply their own.
- **AI use:**
  - Test Files and their derived versions may be sent to uniGPT;
  - other documents and other providers need the author's consent first;
  - respect the budget caps (`PDFA11Y_MAX_CREDITS`).
- GenAI runs and pdfeval semantic evaluation run once by default (`--depth quick`). Three runs (`--depth deep`) only
  on explicit request.
- Do not commit unless asked.
- Server-changing steps need confirmation.
- Run `uv run pytest -q` (and `cd pdfeval && uv run pytest -q` when pdfeval changes) before declaring a change done;
  record the result.
