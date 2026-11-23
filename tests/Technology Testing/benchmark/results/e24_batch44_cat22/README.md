# E24: 44 files, pdfeval catalogue 2.2.0 (2026-11-22)

- Input: pdfa11y outputs `out/batch_2026-11-22_025323` (author's run of 2026-11-22 02:53, pipeline `auto`,
  remediation with `gemma-4-31B-it` via uniGPT, 0.4036 credits in total); 44 PDFs of `opendataloader_testFiles/`
  (14 Test Files + 30 excerpts `0103…`).
- Routes: baseline_title 19, hybrid 12, figures 10, preserve 3; veraPDF PDF/UA-1 compliant 44/44 (run records).
- Evaluation: `pdfeval batch` with catalogue 2.2.0, scoring configuration 1.6.0, uniGPT `DeepSeek-V4-Flash`,
  `--depth quick` (one run per item), veraPDF on, no original (integrity not performed, as in the author's batch).
  34 new model calls, 1068 cached answers, 0.0189 credits.
- Results (`batch.csv`, `*.report.json`): mean T 0.988, S 0.889 (42 documents), Q 0.915 (median 0.945, range
  0.40–1.00); status not_met 14, met_with_findings 13, met_plus 11, met 5, incomplete 1. Q capped at 0.40 for
  01030000000029/30 (PER-19 blocker, glyphs without Unicode in TeX math fonts).
- Core requirements not met (documents): PER-10 6, PER-08 4, PER-09 3, OPE-04 3, PER-19 3, PER-20 2, UND-09 1,
  PER-14 1, OPE-07 1.
- Caveat: semantic samples are seeded with the file hash and judged once; per-document differences to the reports of
  `pdfeval/reports` (catalogue 2.1.0 / 2.2.0) are partly judge variance.
