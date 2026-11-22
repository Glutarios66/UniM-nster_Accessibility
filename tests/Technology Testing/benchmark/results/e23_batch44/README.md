# E23: 44 files, before/after (2026-11-21)

- Input: `opendataloader_testFiles/` (44 PDFs), pdfa11y `auto`, concurrency 2.
- old: pdfa11y outputs `out/batch_2026-11-21_152413`, pdfeval catalog 1.11.0 (author's run).
- A: the same old outputs, pdfeval catalog 1.12.0 (ADR-0021 off-page artifacts, ADR-0022 OPE-07-S1 rubric/context).
- B: new outputs `out/batch_2026-11-21_182443` (D66-D69), pdfeval catalog 1.12.0.
- pdfeval: uniGPT DeepSeek-V4-Flash, `--depth quick` (one run per item), veraPDF on.
- Caveat: semantic page samples are seeded with the file hash, so A and B sample different pages for changed
  files; per-file differences in S rules are partly sampling, not remediation (checked for PER-07/09/10, OPE-06/08).
- `comparison.txt`: per file Q/headline status, fail counts per requirement, status changes old -> B.
