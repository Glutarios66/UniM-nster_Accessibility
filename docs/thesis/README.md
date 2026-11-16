# Thesis chapter 4: Conceptual Design & Implementation

LaTeX text of chapter 4 of the thesis, written on 2026-11-14 from the implementation and the documents in `docs/`,
updated on 2026-11-16 (state of the code: pdfa11y 0.1.0, IR schema 1.1.0; pdfeval 1.0.0, catalogue 1.5.0, scoring
configuration 1.4.0, report schema 1.4.0).

Update of 2026-11-16: veraPDF reuse in the validation step (D42), parallel alt-text requests (D43), plain-language
command-line output and batch progress, image inputs of the semantic rules, revised PER-08-S1 and PER-13-S1 with the
probe (pdfeval ADR-0013), evidence classes, three-level judgement per requirement and the status
`baseline_met_with_findings` (pdfeval ADR-0014), test counts (195 + 125). Figures 04, 07, 13 and 14 regenerated.

## Files

| File | Content |
|---|---|
| `chapter4.tex` | `\chapter`, introduction, macros, `\input` of the three sections |
| `ch4_environment.tex` | 4.1 Environment Technologies: development environment, deployment (university VM, Docker container, D41), REST API and CLI, planned vs implemented technology stack |
| `ch4_remediation.tex` | 4.2 Artifact 1 (pdfa11y): design requirements, architecture (planned → implemented, principles, job/run model, GenAI models and use cases), document variants and pipelines, IR, the seven processing steps |
| `ch4_evaluation.tex` | 4.3 Artifact 2 (pdfeval): objectives, architecture, methods, scoring, evaluation steps |
| `figures/*.pdf` | Copies of the figures from `Architektur Grafiken/pdf/` (source: `Architektur Grafiken/_build/build_figures.py`) |
| `figures/initial_architecture.png` | The author's planned architecture (sent on 2026-11-14, 1227 px wide); a PDF export with the same name is used instead if present |

## Using it in the thesis

- Copy the folder content next to the main document (or adjust the `\input` and `figures/` paths).
- Packages: `graphicx`, `booktabs`, `tabularx`, `xcolor`, `amsmath`, `listings`.
- The planned architecture is included as PNG. A vector export saved as `figures/initial_architecture.pdf` would print
  sharper and is used automatically.
- The files were not compiled here (no LaTeX installation on the development machine). A script checked braces,
  environments, special characters and non-ASCII characters.
- Estimated length: about 11,000 words including tables and listings, plus 18 figures. That is more than
  35 pages. If it is too long, the stage figures 01–06 can move to the appendix.

## Citations

The bibliography keys are not in the repository, so citations are placeholders:

- `\citeTBD{Author, Year}`, printed in red: the work is already in the draft bibliography (Cockburn 2005; Nair 2019;
  Mittelbach et al. 2024; PDF Association PDF/UA Technical Working Group 2021a; veraPDF Consortium 2026;
  Kumar et al. 2025; World Wide Web Consortium 2014, 2023b, 2026).
- `\citeNEW{...}`, printed in orange: a bibliography entry is still needed (uv by Astral, LiteLLM by BerriAI, FastAPI,
  Typer).

## Points the author must check

- **Table `tab:dr` (DR1–DR12).** The draft refers to DR1–DR12 and groups them, but its table was missing. The table is
  reconstructed from the draft text and the implementation. Check the wording and numbering against the original list.
- **Section and figure references to other chapters** (Table 3, Table 4, Figure 2, Sections 2.2.4, 2.2.5, 2.4, 2.5.1)
  follow the numbering of the draft version 58 (checked 2026-11-14).
- **Section 2.2.4 of the draft** says that evaluation criteria, scales and aggregation are defined in Chapter 5; in this
  text they are in Section 4.3.4 (Scoring System).
- **Version control:** the draft outline names GitLab; the repository's remote is GitHub, and the text says GitHub.
- **Planned vs implemented (Table `tab:planned-actual`):** reasons come from the technology tests T1–T9, the pipeline
  benchmark and the decision register. For PAVE and Donut no decision is recorded; the table says so.
- The Docker container was tested on macOS only (D41, L-OPS-12). The text says so.
