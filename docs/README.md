# Documentation index

Project: *Design and Implementation of an Open-Source API Framework for PDF Accessibility Using GenAI* (Master's
thesis). The repository contains the remediation framework `pdfa11y` (`src/pdfa11y/`) and the independent evaluation
framework `pdfeval` (`pdfeval/`).

Documentation is maintained together with the code (see `CLAUDE.md` in the repository root). Each document states
the date of the state it describes.

## Current state: start here

| Document | Content | Thesis chapter |
|---|---|---|
| [architecture.md](architecture.md) | System overview, modules, data flow, invariants, routing, run lifecycle (Mermaid diagrams) | Design |
| [processing-pipeline.md](processing-pipeline.md) | The seven processing stages: objective, I/O, approach, deterministic vs heuristic vs learned vs GenAI, limitations | Design, Implementation |
| [implementation.md](implementation.md) | Main classes and functions, PDF mechanisms, AI integration, configuration, tests | Implementation |
| [technology-stack.md](technology-stack.md) | Every library, tool and model with version, purpose, stage, status | Implementation |
| [design-decisions.md](design-decisions.md) | Decision register D1–D41 and proposals P1–P3, with rationale where documented | Design, Discussion |
| [accessibility-requirements.md](accessibility-requirements.md) | Mapping of the 43 thesis requirements (WCAG 2.2, WCAG 3 draft, PDF/UA-2, WTPDF) to components, status and validation | Design, Evaluation |
| [evaluation.md](evaluation.md) | Evaluation objectives, architecture, methods, metrics, datasets, reproducibility | Evaluation |
| [technology-benchmark.md](technology-benchmark.md) | Technology and pipeline benchmark with all measured results (in German) | Evaluation, Results |
| [GenAI Analyse.md](GenAI%20Analyse.md) | Where GenAI is better, equal or worse than other technologies in remediation and evaluation, from measured results (in German) | Results, Discussion |
| [limitations.md](limitations.md) | Known limitations with evidence, mitigation and status | Discussion |
| [research-notes.md](research-notes.md) | Facts, observations, hypotheses and planned experiments, by thesis chapter | all |
| [development-log.md](development-log.md) | Chronological development record | Implementation (process) |

## Reference

| Document | Content |
|---|---|
| [ir.md](ir.md) | IR schema 1.1.0, validation, migration, snapshots |
| [pipelines.md](pipelines.md) | Pipeline YAML reference, built-in pipelines, run options, adapter parameters |
| [adapters.md](adapters.md) | How to implement a stage adapter |
| [api.md](api.md), [openapi.json](openapi.json) | REST API |
| [experiments.md](experiments.md) | Synthetic datasets, experiment matrix |
| [requirements_mapping.md](requirements_mapping.md) | Generated mapping of the **internal** catalogue (not the thesis catalogue; see accessibility-requirements.md §1) |
| [security.md](security.md) | Untrusted input, data protection, API keys |
| [licensing.md](licensing.md) | Licences of dependencies |
| [ANLEITUNG.md](ANLEITUNG.md) | User guide in German: remediation, evaluation, changing pipelines, exchanging technologies; section 12: the two ways to the API (university VM or local Docker container, D41) |
| `../deploy/server/README.md`, `../deploy/litellm/README.md` | Public server, LiteLLM proxy (German) |
| [thesis/](thesis/README.md) | LaTeX text of thesis chapter 4 (Conceptual Design & Implementation) with its figures, written from these documents on 2026-11-14 |
| `../Dockerfile`, `../docker-compose.yml` | Local container (D41); described in [implementation.md](implementation.md) §14.1 and [architecture.md](architecture.md) §7 |

## Historical records (kept, not current)

| Document | Content |
|---|---|
| [verification.md](verification.md) | Verification log of 2026-11-03/04 |
| [capabilities.md](capabilities.md) | Capability matrix of 2026-11-03/04 |

## pdfeval

- `../pdfeval/README.md`: usage and scoring (German).
- `../pdfeval/docs/adr/`: architecture decisions of the evaluator.
- `../pdfeval/docs/evaluation-report.md`: validation of the evaluator (mutations, validator comparison, model
  agreement).
- `../pdfeval/docs/catalog-discrepancies.md`: discrepancies found in thesis Table 3.

## Figures

- `../Architektur Grafiken/`: architecture figures (overview, stages 1–7, routing, GenAI integration) as SVG, PDF
  and PNG. They are generated from `_build/build_figures.py`, and their content is taken from processing-pipeline.md,
  architecture.md, evaluation.md and the code. The figure index and suggested captions are in `README.md` (German).

## Experimental artefacts

- `../tests/Technology Testing/`: technology test T1–T9 (protocol `PROTOKOLL.md`, scripts, `results/`).
- `../tests/Technology Testing/benchmark/`: pipeline benchmark (protocol `PROTOCOL.md`, `corpus.yaml`, scripts,
  `results/`). Run outputs are in `../var/bench/`; they are not versioned because they contain document content.

## Known documentation gaps

- Rationale and alternatives for several early decisions (D3, D4, D6, D8, D11, …) were not recorded; the register in
  design-decisions.md marks them "undocumented".
- The internal requirement catalogue is not aligned with the thesis catalogue (L-EVAL-04, L-DOC-02).
- No measurements exist for borderless tables, real paper scans, PAC 2024 or human-rated semantic quality.
- Versions of the models behind uniGPT (gemma-4-31B-it, DeepSeek-V4-Flash) are known only by their names; uniGPT does
  not expose a model revision.
