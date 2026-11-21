# Research notes for the Master's thesis

Status: 2026-11-08. Knowledge from the implementation that is relevant for writing the thesis chapters. Each item is
classified as follows:

- **[F] Fact:** follows from code or specification; cite the source file or decision.
- **[O] Observation:** measured result, with its evidence; cite the measurement.
- **[H] Hypothesis:** a plausible explanation that has not been tested; do not present it as a finding.
- **[P] Planned experiment:** would test a hypothesis; not done.

Evidence abbreviations:
- **TB** = [technology-benchmark.md](technology-benchmark.md);
- **Dn / Pn** = [design-decisions.md](design-decisions.md);
- **L-…** = [limitations.md](limitations.md).

## 1. Design

- **[F] Grounding as the central design principle.** Every semantic proposal must reference primitives that are tied
  to content-stream operators (D2). This separates *analysis*, which may be heuristic or generative, from *writing*,
  which is deterministic and verifiable. It is the architectural answer to the risk that GenAI invents content: an
  invented ID or text has nothing to bind to.
- **[F] Separation of remediation and evaluation.** pdfeval imports nothing from pdfa11y (pdfeval ADR-0001), and
  pdfa11y validates the output PDF, not its own IR. This is what allows a claim like "the evaluation is not an
  artefact of the remediation code". Limit: same author (L-EVAL-05).
- **[F] Technologies are exchangeable per stage and per sub-function.** Ports and adapters with YAML pipelines (D1)
  made the benchmark's one-factor ablations possible without code changes (TB 3.2). The author's requirement was
  "best tool per sub-function", not "fewest technologies" (D23). This led to combinations such as PP-DocLayout for
  formula *detection* while rejecting it for page *structure*.
- **[F] Evidence-gated conformance claims** (D6, D17) operationalise the distinction between "tagged", "passes
  machine-checkable rules" and "accessible".
- **[F] Preserve before rebuild** (D8): the existing structure, when consistent, carries author knowledge that
  heuristics cannot recover. The router's R1 encodes this.

## 2. Implementation

- **[F] Technical challenges and solutions:**
  - Text operators shared by several logical elements are split at glyph level without changing rendering (D3,
    pixel test).
  - Marked content must not cross `q/Q`, `BT/ET` or path objects (D4). A violation inside a clipping path caused
    PAC to abort ("Operator BDC not allowed"); a regression test now covers it ([development-log.md](development-log.md),
    2026-11-06).
  - OCR text layers are written by pdfa11y itself with a glyphless Identity-H font, so all OCR engines produce the
    same kind of text layer and pass veraPDF (D22).
  - Missing ToUnicode mappings are recovered only from exact sources, or from a hypothesis verified by OCR (D15).
- **[F] Heavy or conflicting tools run in isolated processes** (`uv run --no-project --with …`). The reasons are
  dependency conflicts (Docling pins typer < 0.27), licence separation (DocLayout-YOLO, AGPL) and memory. JSON is the
  only interface.
- **[O] Office exports.** Most born-digital Office exports need mechanical document-level repairs rather than new
  semantics to reach veraPDF compliance (D15: 2/13 compliant before the repairs).

## 3. Evaluation methodology

- **[F] Two kinds of ground truth were available:**
  - third-party remediated versions of 4 documents, a structural reference;
  - text layers of the digital originals, an OCR reference.

  Everything else is judged by validators (veraPDF), rule-based requirement checks (pdfeval T) or a GenAI judge
  (pdfeval S).
- **[F] Lexicographic comparison rule** (protocol): validator compliance outranks score differences. This avoids
  trading a hard failure for a small semantic gain. Its weakness: it inherits the evaluator's blind spots
  (L-EVAL-01, ISCED).
- **[O] Validator compliance alone is misleading.** DocLayout-YOLO and paddle_layout were "compliant" on
  gesamtmitdb2518 because they missed lists and the logo; a missed figure needs no alt text (D21, D22). Structure
  metrics against references are needed in addition.
- **[O] The choice of PDF/UA part changes scores.** Scoring PDF 1.7 files with PDF/UA-2 failed every file on the
  namespace rule and capped Q via a blocker (D17). Scores before and after pdfeval mapping 1.1.0 are not comparable.
- **[O] Reference quality matters.** An OCR-based reading-order reference gave a wrong conclusion: the reading order
  looked like the main weakness, 0.56 vs 0.90 for PyMuPDF. Hand-checked regions corrected it to 0.78 (D23, T6b).
- **[O] Single-run GenAI evaluation hides variance.** At depth `deep`, all three runs agreed for 77 % of items and 9 %
  were inconclusive because of spread (D18). The benchmark used `quick`.

## 4. Results (measured, see TB for full tables)

- **[O] GenAI vs deterministic, per sub-function** (TB 8.3):
  - GenAI clearly better where content must be *generated* that is not in the PDF: alt text (holdout: 8/8 instead
    of 2/8 compliant) and formula semantics (5/5 instead of 3/5 exact).
  - GenAI not better, or worse, where the information is already in the PDF:
    - LLM structure refinement: holdout 3 : 3 : 2, ΔQ 0.000;
    - VLM page structure: worse on all reference metrics;
    - deep-learning layout detectors as structure source: lose against rules.
- **[O] Hybrid vs baseline** (n = 14): T +0.030 (95 % CI 0.018–0.042, Wilcoxon p = 0.0039); failed veraPDF rules
  −1.29 (p = 0.0039); runtime +93 s; 0.017 credits per document.
- **[O] Router.** `auto` matches the best pipeline on 12/14 documents with mean regret 0.003. It is as good as always
  using hybrid, but faster (p = 0.0002) and cheaper (p = 0.0005).
- **[O] Preserve.** It keeps 97–100 % of the structure of third-party remediated controls; rebuilding them loses up
  to a quarter of the reading order (TB 7.1).
- **[O] OCR.** PaddleOCR F1 0.999 > EasyOCR 0.989 > Tesseract deu+eng 0.976 ≫ Tesseract eng 0.837 (0 % umlauts).
  Language data matters more than the engine for German text.

## 5. Discussion and limitations

### Discussion points supported by evidence

- **[O] Generation vs analysis.** GenAI adds value for *generation* (descriptions, transcription of formula images),
  less for *analysis* of information already present (layout, order, roles). This suggests a division of labour:
  deterministic structure, GenAI for missing content.
- **[O] Automation reaches validator compliance more easily than semantic quality.** Compliance on the holdout is
  8/8 with hybrid, but the semantic score S is only 0.74. Low S rules include summaries (UND-06-S1 ≈ 0), bookmarks matching
  content (OPE-05-S1 ≈ 0.43) and grouping (PER-07-S1 0.47–0.68). Several of these concern author content that remediation should not change.
- **[O] Existing tags are an asset.** Where they are usable, preserving them beats every rebuild in reference
  metrics. Where they are partially wrong, neither strategy is clearly better (P3).
- **[F] The runtime environment can matter more than the model.** The same PP-OCRv5 mobile models took 135 s per
  4-page scan in Paddle without oneDNN and 15 s in ONNX Runtime (RapidOCR) on the university VM, with the same word F1
  (TB 15). Deployment constraints (no oneDNN on x86, R-24) can dominate the choice of a technology.
- **[O] Word accuracy is not enough to choose an OCR engine for remediation.** Two RapidOCR configurations with the
  same word F1 differed clearly in the resulting structure: the PP-OCRv5 mobile detector split lines, and headings and a
  list were lost (mean reference score 0.723 against 0.787 for PP-OCRv6 medium). The line geometry feeds the rule-based
  structure (TB 15.4, D47, L-STR-08).
- **[F] Cost of GenAI** is small in credits (≈ 0.02 per document) but large in runtime. It also adds a dependency on
  a remote, changing model; reproducibility suffers (L-SEM-05).

- **[O] Model strength helps the image path, but not beyond hybrid.** With claude-opus-5-5 or gpt-5.5 instead of
  gemma-4, 83–86 % of page regions align with PDF text (63 %) and 9–10 of 11 documents are compliant (8). T stays
  below hybrid (0.958 vs 0.971); role macro F1 stays at 0.28 against 0.84 for rules (TB 13).
- **[O] Reading order is the strength of the page image.** On the three reference documents the VLM path gives the
  best order of all configurations (0.941 Claude, 0.936 gpt-5.5, 0.882 rules, 0.869 hybrid; one run, 3 documents).
- **[O] Part of the measured weakness of VLM structure came from the pipeline around the model.** Pixel boxes,
  the table match and author artifacts in form XObjects (R-09, R-10, R-12) were integration errors, found only
  when stronger models ran.

- **[O] Most GenAI evaluation calls do not change the verdict.** Fixed triple runs agreed on 37/37 (gemma-4) and
  29/37 (DeepSeek) items (pdfeval validation 2026-11-04). Repeating only scores at the pass boundary and confirming
  top scores used 23 instead of 39 calls on one document and found the same unstable items (ADR-0010).
- **[O] Unstable judgements started at the top score.** The two items with spread > 1 on Überschriften were scored 4
  in the first run and 0 or 2 in a later run (one document, 13 items). Which judgement is correct is unknown.
- **[H]** Single-run evaluation misses mainly unstable top scores, i.e. the errors that would hide a barrier; this is
  the reason for the confirmation run, not a measured property of the judge.

- **[O] GenAI as a confirmer of rule candidates is safe only with a geometric guard.** Of five VLM confirmations of
  vector logo candidates, four were correct logos; one was a decorative shape behind photos, which the VLM
  "confirmed" by describing the photos in the crop. The guard (no candidates over raster images) is a rule, not a
  model property (D28).
- **[O] Existing TOC links are often whole-page destinations.** In the InDesign brochure 25 of 35 TOC links pointed
  to the whole page; PAC flags exactly this (R-14, D28).
- **[O] A VLM writes alt text in English unless it is told the language.** In stored image-first runs (prompt
  without a language, `page-1.0`/`page-1.1`), 79 of 279 checked alt texts were in another language than the document
  (gemma-4 32/97, gpt-5.5 28/71, claude-opus-5-5 19/102, gemini-3.5-flash 0/9); in `genai_alt_text`, whose prompt
  names the language, 0 of 1594 (D29, `results/alt_language.json`).
- **[O] "Metric-compatible" is not exact for Helvetica and Times.** Against the Adobe core metrics, Liberation Mono
  equals Courier in all 229 Latin glyphs, but Liberation Sans/Serif differ from Helvetica/Times in 5 glyphs (divide,
  plusminus, macron, mu, periodcentered). A substitute therefore needs a per-document width check, not a name table
  (D30).
- **[O] Grounded table structure from an LLM beats the layout tools on GPT.pdf.** With the page's text segments as
  IDs, gemma-4-31B-it (with or without the page image) and DeepSeek-V4-Flash rebuilt all 5 reference tables exactly,
  including a two-row header with merged cells; Docling TableFormer found all 5 but no merged cells; line-based tools
  found 1. One synthetic document, one run (TB 14).
- **[O] The evaluation cannot see what the remediation missed.** pdfeval's table rules start from tagged `Table`
  elements, so untagged visual tables do not lower the score (L-EVAL-14). Recall-type checks need a source of
  "what should be there" that is independent of the remediation.
- **[O] A drawn cue is a cheap and strict filter for LLM table proposals.** On the 10 comparable Test Files other than
  GPT.pdf, all 12 proposals were rejected (no cue 5, headings inside 3, every cell a header 3, geometry 1), so these
  documents stayed identical; on GPT.pdf all 5 reference tables passed (D31). The price: borderless tables such as ISCED's stay P.
- **[O] Uncontrolled conditions disturb long benchmark runs.** A run stalled for about an hour while the laptop slept
  (lehrreich `tt_off` 3828 s instead of about 360 s), and the benchmark's cumulative credit cap silently reduced the
  per-run budget of the next run, which then skipped 47 alt texts. Runs need a guard that reports a reduced budget as
  "not comparable" rather than as a result.
- **[O] Resolution, not reasoning, limits chart reading through uniGPT.** The VLM sees an image at about 257 tokens; a
  whole Gantt chart gave 0 of 23 correct periods, horizontal strips with the header repeated 17-18 of 23 (D32).
- **[O] Agreement of two readings is a better filter than a majority of three.** For the Gantt chart, 4- and 6-strip
  readings agreed on 38 values with none wrong; a 2-of-3 majority kept 42 with 2 wrong (D32). [H] Readings that differ
  in framing fail in different places, so their agreement is informative; untested beyond one figure.
- **[O] Low contrast in real brochures is light text on coloured fills.** In the 14 Test Files, all low-contrast text
  outside the synthetic GPT.pdf was white or light text on mid-tone fills (483 runs in 4 brochures); it cannot pass by
  changing the text colour in its own direction, only by changing the design (D34).
- **[O] Remediation and evaluation can disagree on what "unchanged" means.** pdfeval's integrity check treats > 0.2 %
  changed pixels per page as an integrity failure; a WCAG-motivated colour change is such a change (D34, L-WR-12). Resolved
  by separating colour changes of ink in place from shape changes (pdfeval ADR-0012).
- **[O] Validators and checkers disagree on version-specific values.** wissen (InDesign 21.6, PDF 1.7) has the PDF 2.0
  value `/Tabs /W` on every page; veraPDF and pdfeval accept it (D36). PAC 2024 aborted on the output with a .NET
  `KeyNotFoundException`, but not because of `/Tabs`: the abort remained after the value was fixed (L-WR-13). A
  checker that crashes gives no finding to act on; bisection with the checker itself located the cause in the
  input: PAC also aborts on the untagged original. A tool-specific crash is not evidence of a defect in the
  remediation.
- **[O] Office exports write the editing language, not the content language.** Beispiel-Dokument (Word 2019) has
  catalog `/Lang en-DE` but German text, and Word itself tagged 70 marked-content sequences `/Lang de-DE`. "Keep the
  author's value" is the wrong default when the value comes from the authoring tool's UI; a clear contradiction
  (lingua ≥ 0.9, ≥ 50 words) now replaces it (D37). In the 14 Test Files it was the only such case.
- **[O] A local rule can create a global error.** "At most previous level + 1" never skips a level, which is what
  PDF/UA checks, but it turns sibling headings into a staircase (§ 1 H2, § 2 H3, § 3 H4) and fills H6 as overflow.
  Neither veraPDF nor pdfeval's deterministic rules notice it (D38, L-EVAL-16).
- **[O] A fix in a shared step can remove a correction the LLM made by accident.** With the staircase, `llm_refine`
  turned table header cells back into paragraphs (21 role changes on GPT.pdf); with consistent levels it changed
  none, and `genai_tables` lost 4 of 7 tables. A deterministic improvement that passes a `baseline` A/B can still
  degrade `hybrid`; the D38 level rule was reverted (R-25).
- **[H] The LLM's role corrections depend on how plausible the draft looks.** Not tested beyond GPT.pdf (one run
  per state; LLM answers vary).
- **[O] Grounding separates merge artefacts from author bookmarks.** Titles of Acrobat-merged files are file names
  (0-33 % grounded on their target pages); author outlines are 83-100 % grounded even when worded differently from
  the headings (D38).

### Hypotheses (not tested)

- **[H]** The low acceptance of LLM reading orders (12 of 110) is caused by the prompt design rather than model
  capability: the prompt shows only part of the page's blocks but asks for a permutation of all blocks (L-SEM-02).
- **[H]** A narrower `maybe_formulas` condition would remove most of the baseline's runtime increase without losing
  formulas (P2).

- **[H]** The low role F1 of the VLM path is a schema limit rather than a model limit: no TOC role, no table
  cells, and heading levels decided per page. Supported by gpt-5.5 and Claude reaching identical role F1 (0.282).
- **[H]** Rule roles combined with the VLM reading order could beat both sources alone.

### Planned experiments (not done)

- **[P]** Rerun `llm_refine` with a prompt that lists all top-level blocks of a page, then compare the acceptance
  rate and Q against `fh_nollm` on a fresh corpus (tests the first hypothesis, decides P1).
- **[P]** `--depth deep` for hybrid and baseline on the holdout, to measure GenAI variance (protocol deviation 2).
- **[P]** Evaluation of the fixture ground truth for the extended set (protocol deviation 5).
- **[P]** Human reference annotations (template in `pdfeval/reference/`) to validate the S scores. The thesis scope
  excludes manual evaluation, so this would be future work.
- **[P]** Real paper scans instead of rendered images; PAC 2024 runs on Windows.
- **[P]** Page-region schema with a TOC role and table cells; rerun image-first with Claude and gpt-5.5 (and
  Gemini with a paid quota) on all 14 main documents.
- **[P]** Rerun the region-based benchmark configurations measured before R-09/R-12 (L-EVAL-10).

- [O] 2026-11-14: The same pinned Paddle environment (paddleocr 3.7.0, paddlepaddle 3.3.1) behaves differently on an
  ARM Mac and an x86 Linux VM: oneDNN, active by default only on x86, cannot run PP-OCRv5 and PP-DocLayout, while
  PP-FormulaNet runs. Pinning package versions is therefore not enough for reproducible results across hosts; the
  execution backend has to be fixed as well (R-24). The OCR fallback to Tesseract hid the failure in a first check;
  only the stage's `fallback_from` showed it.
- [O] 2026-11-14: In graphic layouts the content-stream order is a better guide to the reading order inside a heading
  than the geometry: tilted two-line titles and drop caps interleave when sorted by x, while the stream keeps each
  line together (lehrreich, wissen; D39). Overprinting as a visual effect duplicates every glyph with an identical box.
- [O] Comparing bookmark titles with an independent extractor (PDFium) gives an automatic check of word order and
  spacing without ground truth (586 titles, D39); it cannot judge which headings deserve a bookmark.
- [O] 2026-11-14: The optional internal GenAI judge of pdfa11y was never enabled in 1,020 local runs; all semantic
  judgments of the project came from pdfeval. An evaluator inside the remediation tool, with its own scale (0–3
  against pdfeval's 0–4) and by default the remediation model, adds a second, incomparable number without being used.
  Replaced by running pdfeval's deterministic part after every run (D40).
- [O] 2026-11-14: A container is only as portable as its binary wheels: PaddlePaddle 3.3.1 has no Linux ARM wheels,
  so the "uniform" Ubuntu image must be x86 and is emulated on Apple Silicon (D41). With the same architecture as the
  VM it also reproduces the VM's oneDNN behaviour (R-24).

- [F] 2026-11-20: A local cross-check can be weaker than the model it checks. On GPT.pdf the VLM transcribed 5/5
  equations exactly and PP-FormulaNet 3/5 (T9b); the disagreements the cross-check flagged were PP-FormulaNet's own
  errors. Switching it off in `hybrid` changed no formula, role or LaTeX on 9 Test Files and shortened the formula
  stage by 42 % (D50, E11).
- [F] 2026-11-20: Most formula-stage time went to documents without formulas: detection ran on every page with a
  photo. Filtering Figures by their rendered white share cut candidate pages from 114 to 67 on 27 documents with
  identical detections (89 boxes in both; D50, E11).
- [O] 2026-11-20: Two outputs with identical IR but different file bytes received S 0.8616 and 0.8289 from pdfeval
  `--depth quick` (gesamt_mit_db2522, E11), because the sample seed includes the file hash. Single-run semantic
  scores per document cannot separate changes of about ±0.03 in S from sampling; element-level comparison of the IR
  is the stronger evidence for "no change".
- [F] 2026-11-21: An ActualText that only adds spaces is hard to get exactly right. Five versions of `word_spaces`
  produced wrong ActualTexts (rotated margin letters, table columns, an icon, overprinted "FACHFACH", "(cid:41)",
  order against the content stream, a nested list hidden); each was found by a deterministic consistency check
  (pdfeval UND-03-D3), not by the semantic judge (D52, E13).
- [F] 2026-11-21: Fixing one structure error can expose another: rejecting chart grids as tables (D54) left the chart
  labels as one-number paragraphs and lowered S from 0.82 to 0.76; keeping them in the Figure raised it to 0.88 at
  the cost of PER-20-D1 (E14). Single-document numbers, one judge run.
- [O] 2026-11-21: The semantic judge missed two of three structural errors on 01030000000038.pdf (interleaved
  columns not named, charts taken for data tables), while three new geometric checks found them (ADR-0017). This
  supports keeping deterministic coherence checks next to the semantic rubric.
- [F] 2026-11-21: A caption is not a text alternative. On two captioned figures the judge scored the caption-derived
  alt text 0.25–0.5 (PER-01/02-S1) and the VLM text 1.0 (E16, one run). The D25 assumption that captioned figures
  gain nothing from GenAI did not hold for alt-text quality; it was based on veraPDF and T, which a caption already
  satisfies.
- [O] 2026-11-21: With identical structure, quick-sample semantic scores of non-figure rules still moved by up to
  ±0.25 per rule because the sample depends on the file hash (E16). Component A/B comparisons should compare the
  affected rules, not S.
- [F] 2026-11-21: A judge can only be as good as its input. PER-07-S1 scored a correctly grouped page 0 in every run
  because the outline omitted paragraphs; the judge then described a tree that did not exist. With the blocks shown,
  the score rose to 3 of 4 (E18, pdfeval ADR-0018). Repeating a run would not have revealed this: the input was the same.
- [O] 2026-11-21: Showing more of the tree also exposed what the rubric leaves open. A flat tree with correct headings
  fell from 2 to 0 because the judge treats missing Sect elements as missing grouping (E18, L-EVAL-17).
- [H] 2026-11-21: A rubric that names its accepted forms (for example "headings without Sect are a valid grouping")
  would reduce such judge-dependent penalties; not evaluated.
- [F] 2026-11-21: A judge without the tags cannot know what the tags already cover. PER-19-S1 counted chart labels in a
  raster image as missing text although the figure's Alt listed every value; with the figures and their Alt in the
  input, the page scored 4 of 4 (E19, pdfeval ADR-0019).
- [O] 2026-11-21: Telling the judge what to ignore can make it ignore too much. The first prompt ("text in a figure with
  Alt is covered") also stopped the judge from naming split words it had named before; listing what still counts
  (text outside figures, figures without Alt, images of text, extraction errors) restored this (E19).
- [O] 2026-11-21: A single-page excerpt has no repetition, so the usual header/footer rule cannot see its running
  footer; the shape "title + page number" alone identified it in 3 of 56 stored documents without a false positive
  after two guards (no leading zero, at most two lines per band) were added (E19, D58).
- [F] 2026-11-21: Content can disappear without any validator failing. Three equations drawn as outlines became 34
  Layout artifacts; veraPDF reported 0 failed rules and pdfeval's deterministic rules saw nothing (no Formula, so PER-14
  was not applicable). Only the semantic page check (PER-19-S1) named the missing equations (E20, D59).
- [O] 2026-11-21: Once the equations were tagged, the same semantic check still reported them as missing, because it
  compared the page image with extracted text only. Each evaluation input has to include every way the tags can carry
  content (text, Alt of figures, Alt/MathML of formulas) (E20, pdfeval ADR-0020).
