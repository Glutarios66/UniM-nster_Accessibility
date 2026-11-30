# Accessibility requirements: implementation and validation

Status: 2026-11-08. This document maps the accessibility requirements to the components that address them and to the
methods that check them. It is a statement about *implementation and measurement*, not a compliance claim. A tagged
PDF is not automatically accessible, and passing veraPDF covers only the machine-checkable part of PDF/UA. Semantic
correctness (equivalent alt text, intended reading order, meaningful headings) cannot be established by any check in
this repository; it is estimated by GenAI judgements in pdfeval, which are model opinions, not ground truth.

## 1. Two requirement catalogues: identifier collision

| Catalogue | File | Size | Origin | Used by |
|---|---|---|---|---|
| **Thesis catalogue** | `pdfeval/src/pdfeval/catalog/requirements.yaml` | 43 requirements (28 core, 15 supplemental since catalogue 2.0.0, ADR-0027), 116 rules (80 D incl. 18 veraPDF-mapped, 36 S); catalogue 2.2.0 since 2026-11-22 (version history in the header of `requirements.yaml`; ADR-0021 to ADR-0028); 113 rules up to 1.5.0 | Table 3 of the thesis; discrepancies in `pdfeval/docs/catalog-discrepancies.md` | pdfeval (T/S/Q), technology benchmark |
| Internal catalogue | `src/pdfa11y/config/requirements.yaml` | 23 requirements | Reconstructed on 2026-11-03 because Table 3 was not yet available ("align with thesis Table 3/4"); generated mapping in [requirements_mapping.md](requirements_mapping.md) | `evaluation_report.json` inside pdfa11y runs |

**Both catalogues use the same identifier scheme, but some identifiers mean different things.**

| Identifier | Internal catalogue | Thesis catalogue |
|---|---|---|
| ROB-01 | Document marked as tagged | Interactive name, role and value |
| ROB-02 | Standard or role-mapped structure types | Dynamic changes and status messages |
| ROB-03 … ROB-06 | Tag-tree integrity, fonts, conformance identification, security | do not exist |
| PER-20 | Mathematical formulas | Resize, reflow and text customisation |

Other identifiers differ in wording; PER-01 to PER-13, OPE-04 to OPE-07 and UND-01 are close in meaning. For the
thesis, cite only the thesis catalogue (this document, pdfeval). The internal catalogue should be aligned or
renamed; this has not been done (see [limitations.md](limitations.md), L-EVAL-04).

## 2. Status vocabulary

| Status | Meaning |
|---|---|
| **remediated** | pdfa11y has a component that creates or repairs the feature, used in a default pipeline |
| **remediated (GenAI)** | as above, but only with a GenAI step (hybrid, or preserve with VLM) |
| **partial** | addressed for some cases only; the limits are named |
| **infrastructure only** | data model or writer support exists, but no component produces the content |
| **evaluated only** | pdfa11y does not change it; pdfeval checks it |
| **not addressed** | neither remediated nor (meaningfully) applicable to the processed documents |

Validation columns name pdfeval rules (`-D` deterministic, `-S` semantic, `-V` veraPDF mapping), the internal
structural checks (S01–S15) and veraPDF clauses (PDF/UA-1 `ua1`, PDF/UA-2 `ua2`).

## 3. Requirement mapping (thesis catalogue)

References are taken from the catalogue entries (`references.wcag22`, `wcag3`, `pdfua2`, `wtpdf`). WCAG 3 is a
Working Draft; references to it are informative.

### 3.1 Perceivable

| ID | Requirement | WCAG 2.2 / PDF/UA-2 | pdfa11y component and approach | Status | Validation | Known limitations |
|---|---|---|---|---|---|---|
| PER-01 | Informative figures and alternative text | 1.1.1 / 8.2.5.28 | `rule_based` (Figure detection), `rule_semantics` (caption as alt, `needs_review`), `genai_alt_text` (VLM; since D56 also for captioned figures via route `figures`), `existing_tags` (author alt kept) | remediated (GenAI); partial without GenAI | PER-01-D1, -S1, -V1; S05; ua1 7.3 | Without VLM, figures without caption keep no alt; this is the most frequent remaining veraPDF failure in the benchmark |
| PER-02 | Alt-text equivalence and quality | 1.1.1 / 8.2.5.28 | `genai_alt_text` (context text + crop); details of complex figures from two agreeing readings appended to /Alt (`genai_long_description`, D32) | remediated (GenAI) | PER-02-S1 (GenAI judge) | Quality judged by another model only; no human reference |
| PER-03 | Decorative content and artifacts | 1.1.1 / 8.3; WTPDF Annex B.5 | `rule_based.detect_artifacts` (margin bands, page numbers, repeated images, shadings); `content_tagger` (every painting operator tagged or artifact); `genai_alt_text` decorative class (≥ 0.85) | remediated | PER-03-D1, -D2, -S1, -V1; S04, S04b | Margin-band heuristic can misclassify running text in the outer 7 % |
| PER-04 | Figure captions and descriptions | 1.1.1 / 8.2.5.27 | `rule_based.associate_captions`; `ua_fixups._fix_captions` (placement, Sect grouping) | remediated (heuristic) | PER-04-D1, -D2, -S1, -V1 | Captions recognised by patterns ("Abbildung N", "Figure N", …) only |
| PER-05 | Media alternatives | 1.2.x / 8.9 | – | evaluated only | PER-05-D1, -S1, -V1 | No media remediation |
| PER-06 | Semantic tags and structure tree (blocker) | 1.3.1 / 8.2.2, 8.2.4; WTPDF B.1 | `pikepdf_struct_writer` (MCIDs, StructElems, ParentTree, OBJR); `ua_fixups` (single Document root); IR validation | remediated | PER-06-D1…D4, -V1; S01–S04; ua1 7.1 | Text in Form XObjects and non-identity CMaps cannot be split; majority owner is used |
| PER-07 | Content blocks, sections, grouping | 1.3.1 / 8.2.5 | `rule_based` (`Sect` per heading), Figure + Caption in `Sect`, `TOC`/`L`/`Table` containers | partial | PER-07-D1, -S1, -V1; S07 | Grouping follows headings only; no Aside/BlockQuote detection |
| PER-08 | Section labels and heading hierarchy | 1.3.1, 2.4.6 / 8.2.5.5, 8.2.5.12 | `rule_based.classify` (size/bold/numbering), level normalisation (with D48 subheadings below headings larger than the first), `llm_refine` (hybrid), `ua_fixups._fix_headings` (no skipped levels; in `rule_based`/`llm_refine` sibling headings can become a staircase, L-SEM-23) | remediated (heuristic) | PER-08-D1, -D2, -S1, -V1; S06; ua1 7.4 | Levels offset by one against reference documents (title as H1); Holdout heading F1 0.61 against the Überschriften reference |
| PER-09 | Logical reading order | 1.3.2 / 8.2.3 | XY-cut with gutter preference (narrow gutters between running text since D53); rule tree building; LLM page permutation (hybrid); existing order (preserve) | partial | PER-09-D1, -D2, -D3 (interleaved columns, ADR-0017), -S1; ground truth; reference order metric (benchmark) | No deterministic method can prove semantic order; narrow gutters merge columns (T6b) |
| PER-10 | Paragraph structure | 1.3.1 / 8.2.5.11 | `rule_based` segmentation and continuation merging | remediated (heuristic) | PER-10-D1, -S1; S07 | – |
| PER-11 | List semantics and ordering | 1.3.1, 1.3.2 / 8.2.5.25; WTPDF B.2 | `rule_based._list_item` (bullets, enumerators, bare numbers, nesting), `ua_fixups._fix_lists` | remediated (rebuild); partial (preserve) | PER-11-D1, -D2, -S1, -V1; S08; ua1 7.6 | Preserve does not rebuild defective lists (two fixtures); PER-11-D2 confuses formula labels "(1) …" with lists |
| PER-12 | Continued list references | 1.3.1 / 8.2.5.25 | – | not addressed | PER-12-D1 | No ContinuedList/ContinuedFrom attributes are written |
| PER-13 | Table structure and cell relationships | 1.3.1 / 8.2.5.26; WTPDF B.4 | `rule_based._table` (pdfplumber ruled tables; chart grids rejected, D54; row/col spans, header row heuristic); `tableformer_tables` on OCR pages (D72); in `hybrid` `genai_tables` (LLM cells from text-segment IDs behind drawn cues; header rows and merged cells; D31); `ua_fixups._fix_tables`, `_fix_scope`; `existing_tags` TH promotion | partial | PER-13-D1, -D3 (charts/layout grids as Table, ADR-0017),, -D2, -S1, -S2, -V1; S09; ua1 7.5 | Tables without any drawn cue on digital pages and tables in `preserve` are not detected (scanned tables: TableFormer, D72); `/Headers` not written (Scope only); PER-13-S2 (pdfeval 1.2.0) now scores visible tables that are not tagged, on a heuristic page selection (ADR-0011) |
| PER-14 | Mathematical expressions | 1.1.1, 1.3.1 / 8.2.5.29 | `formula_recognition` (PP-DocLayout, VLM or PP-FormulaNet, speech, MathML, labels as Caption); equations drawn as outlines reach it as glyph-run Figures (D59) | remediated (GenAI: 5/5 correct); partial without GenAI (3/5) | PER-14-D1, -D2, -S1, -V1; T9 ground truth | Measured on GPT.pdf; outlined equations on one document (`01030000000111.pdf`, 3/3 recognised locally, E20); PER-14-D2 does not see untagged formula images or outlined equations |
| PER-15 | Sensory-independent instructions | 1.3.3 | – | evaluated only | PER-15-S1 | Author content |
| PER-16 | Orientation and input purpose | 1.3.4, 1.3.5 / 8.10 | – | evaluated only | PER-16-D1, -D2, -S1 | No form remediation |
| PER-17 | Colour-independent meaning | 1.4.1 | – | evaluated only | PER-17-D1, -S1 | Not repaired: the meaning of colour-only marks is not stated in the document and would have to be invented (D34) |
| PER-18 | Text and non-text contrast | 1.4.3, 1.4.11 | `contrast_repair` (text colour moved away from a uniform background, D34) | partial | PER-18-D1, -D2 | Light text on mid-tone fills, text on images, `preserve`, pages with colour-space operators and non-text contrast (1.4.11) not repaired |
| PER-19 | Text representation, Unicode, OCR (blocker) | 1.4.5, 1.3.1 / 8.4 | OCR text layer (RapidOCR → PaddleOCR → Tesseract, D47); `tounicode.py` (missing and incomplete ToUnicode); PUA → Unicode; font embedding from file or system (`ua_fixups._embed_missing_fonts`) or, for standard fonts, a metric-compatible Liberation subset (D30) | partial | PER-19-D1…D3, -S1, -V1; S13, S15; ua1 7.21 | Fonts neither in the file nor installed cannot be embedded (GPT.pdf keeps 7.21.4.1, Q capped at 0.40) |
| PER-20 | Resize, reflow, text customisation | 1.4.4, 1.4.10, 1.4.12 / 8.2 | Indirect: real text instead of text in figures (vector figures absorb ≤ 150 characters) | partial | PER-20-D1 | Reflow of the PDF itself is not changed |
| PER-21 | Audio control, hover/focus content | 1.4.2, 1.4.13 | – | evaluated only | PER-21-D1, -S1 | – |

### 3.2 Operable

| ID | Requirement | WCAG 2.2 / PDF/UA-2 | pdfa11y component and approach | Status | Validation | Known limitations |
|---|---|---|---|---|---|---|
| OPE-01 | Keyboard interaction, no traps | 2.1.x / 8.9 | Annotations and widgets get structure elements (Link/Annot/Form + OBJR) | partial | OPE-01-D1, -D2 | Scripts are not analysed or changed |
| OPE-02 | Time limits, moving content | 2.2.1, 2.2.2 | – | evaluated only | OPE-02-D1, -S1 | – |
| OPE-03 | Flashing content | 2.3.1 | – | evaluated only | OPE-03-D1 | – |
| OPE-04 | Document title and metadata | 2.4.2 / 8.11 | `rule_semantics` (metadata title, placeholders rejected, cover display text (D35), first H1 if coherent, largest line, running header/footer (D57; from 3 words and single running lines since D58), file name); writer sets XMP `dc:title` and `DisplayDocTitle` | remediated | OPE-04-D1, -D2, -S1, -V1; S12 | A heading-derived title may be generic |
| OPE-05 | Bookmarks, contents, page labels | 2.4.1, 2.4.5 / 8.2.5.8, 8.12 | Writer bookmarks from headings, also replacing an outline whose titles are not on their target pages (D38); titles rebuilt from the heading's spans (D39); TOC/TOCI; `navigation_links` (TOC entries → headings) | remediated | OPE-05-D1…D3, -S1, -V1; S14 | Page labels not generated |
| OPE-06 | Meaningful headings and labels | 2.4.6 | – (heading text is the author's) | evaluated only | OPE-06-S1 | – |
| OPE-07 | Accessible links and link purpose | 2.4.4 / 8.2.5.20 | Link elements with OBJR; `/Contents` from covered text, URI or target (`ua_fixups`); invisible cross-reference links (`navigation_links`) | remediated | OPE-07-D1, -D2, -S1, -V1; S10; ua1 7.18 | Bibliography citations and page references are not linked |
| OPE-08 | Focus order, visible focus | 2.4.3, 2.4.7, 2.4.11 | `Tabs /S` on every page with annotations (structure order), and on pages with a `/Tabs` value not defined for the PDF version (D36) | partial | OPE-08-D1, -S1, -V1 | Visible focus is a viewer property |
| OPE-09 | Pointer, gestures | 2.5.x | – | evaluated only | OPE-09-D1, -S1 | – |
| OPE-10 | Target size and spacing | 2.5.8 | – | evaluated only | OPE-10-D1 | Generated navigation links inherit the size of the text they cover |

### 3.3 Understandable and Robust

| ID | Requirement | WCAG 2.2 / PDF/UA-2 | pdfa11y component and approach | Status | Validation | Known limitations |
|---|---|---|---|---|---|---|
| UND-01 | Document and passage language | 3.1.1, 3.1.2 / 8.2, 8.4 | `rule_semantics` with lingua (document `Lang`, a contradicted catalog `/Lang` corrected, D37; element `Lang` from 6 words at confidence ≥ 0.9); generated alt texts in the document language or with Figure `Lang` (D29); mixed-language paragraphs split into Spans with `Lang` (D33) | remediated | UND-01-D1…D3, -S1, -V1; S11; ua1 7.2 | Languages restricted to a configured set; a catalog `/Lang` is replaced only when the text clearly contradicts it (D37) |
| UND-02 | Numerical interpretation | – | – | evaluated only | UND-02-S1 | – |
| UND-03 | Diacritics and character semantics | – / 8.4 | OCR with German language data (umlaut recall 1.0 with PaddleOCR and RapidOCR PP-OCRv6 medium on the scan variants); OCR text layer writes real spaces; `word_spaces` ActualText where exact (D52) | partial | UND-03-D1, -D2 (ActualText/Alt honoured, ADR-0016), -D3 (ActualText against glyphs, ADR-0017), -S1 | Missing spaces in source PDFs are not repaired (D23) |
| UND-04 | Abbreviations and expansions | 3.1.4 (AAA) / 8.2 | IR field `Element.expansion` and writer support for `/E` | infrastructure only | UND-04-D1, -S1 | No component detects abbreviations or sets expansions |
| UND-05 | Clear language | – | – | evaluated only (report-only) | UND-05-S1 | – |
| UND-06 | Summaries of extended content | – | – | evaluated only | UND-06-S1 | Holdout S ≈ 0 for all pipelines |
| UND-07 | Predictable focus and input | 3.2.x | – | evaluated only | UND-07-D1, -S1 | – |
| UND-08 | Form labels and constraints | 3.3.2 / 8.10 | Widgets tagged as `Form` | partial | UND-08-D1, -S1, -V1 | No `/TU` labels are generated |
| UND-09 | Error messages and prevention | 3.3.x | – | evaluated only | UND-09-D1, -S1 | – |
| UND-10 | Redundant entry, authentication | 3.3.7, 3.3.8 | – | evaluated only | UND-10-D1, -S1 | – |
| ROB-01 | Interactive name, role, value | 4.1.2 / 8.9, 8.10 | Widgets tagged as `Form` with OBJR | partial | ROB-01-D1, -V1 | No names added |
| ROB-02 | Dynamic changes, status messages | 4.1.3 | – | evaluated only | ROB-02-D1, -S1 | – |

## 4. Standard-level mechanisms

| Topic | Mechanism | Where | Validation |
|---|---|---|---|
| PDF/UA-1 (ISO 14289-1) | Standard structure types (no RoleMap needed), deterministic repairs | writer, `ua_fixups.py` | veraPDF `ua1` |
| PDF/UA-2 (ISO 14289-2) + ISO/TS 32005 | Applied only to PDF 2.0 input: namespaces, `/NS`, RoleMap resolution, FENote, `/SD`, TOCI `/Ref`, MathML associated files | `ua2.py` (D17) | veraPDF `ua2` |
| Well-Tagged PDF (WTPDF 1.0) | No dedicated remediation | – | veraPDF `wt1a`, `wt1r` (pdfeval, informative; pdfa11y `--profile wt1a`) |
| Structure tree, MCIDs, ParentTree | Grounded writer; page arrays indexed by MCID; OBJR for annotations | `pikepdf_writer.py`, `content_tagger.py` | S03; PER-06-D3 |
| Conformance identification | `pdfuaid:part` only after zero veraPDF failures on the identified file | `ConformanceGate` (D6, D17) | veraPDF |
| WCAG 3 | Requirements reference WCAG 3 outcomes; no Bronze/Silver/Gold rating is computed | pdfeval catalogue | – |

## 5. What "compliant" means in this repository

A run reports "PDF/UA-1 identification added" only when veraPDF 1.30 reports zero failed rules for the identified
file. This establishes conformance with the **machine-checkable subset** of PDF/UA as implemented by veraPDF. It does
not establish:

- the equivalence of alternative texts;
- the correctness of the reading order and heading semantics;
- the checks performed by PAC 2024, which was not run;
- conformance with WCAG 2.2 success criteria that involve human judgement.

Benchmark results on these properties are in [technology-benchmark.md](technology-benchmark.md).
