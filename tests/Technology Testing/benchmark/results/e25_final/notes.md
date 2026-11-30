# E25 run notes

- 2026-11-26 19:48 and 20:00: `hybrid` on PerEpi failed twice (uniGPT ReadTimeout in `llm_refine`, default 120 s per
  request); attempts kept in `var/bench/final/_failed/`. gemma-4-31B-it measured 89 and 251 s per 1000 output tokens
  (test request without document content), DeepSeek-V4-Flash 5.9 s. Changes: evaluation concurrency 1 per process,
  runs without AI first, speed gate (> 40 s per 1000 tokens: wait 10 min), request time limit 900 s for AI runs.
- 2026-11-26 20:51 to about 21:10: the author ran `pdfa11y batch "Test Files/GPT.pdf" -p auto` in parallel with the
  same uniGPT key; E25 evaluation paused 21:00-21:03. Runtimes of E25 runs in this window shared the key with it.
- 2026-11-26: GPT.pdf, final code: `tableformer_tables` takes the H2 of page 13 into a table and leaves an empty Sect
  (PER-06-D4 fail, blocker cap). Author's decision: use the `baseline` output of 2026-11-21 (run-41d13267cdae, commit
  e786281, PaddleOCR, no table step) for GPT.pdf and mark it; the defect is reviewed later by the author.
- 2026-11-26 21:15: speed gate raised from 40 to 120 s per 1000 tokens (author: use earlier results where E25 looks distorted, mainly GenAI runtimes).
- 2026-11-27 00:05: gemma-3-27b-it unavailable on uniGPT (HTTP 503 'upstream connect error', listed in /v1/models). Second judge (_judge2) and hybrid_g3 skipped (placeholders); historical results used instead (T7, table test TB 14, two-model agreement 2026-11-04). 5 judge2 evaluations had 0 successful calls (120 invalid outputs each) and up to 90 min.
- 2026-11-27 00:40: repeat selection had a bug (report of reused evaluations looked up in the wrong directory), so only the 3 E7 documents were chosen; the two excerpts with the most semantic items were added by hand to _repeat_docs.json.
- 2026-11-27 02:55: formula_recognition reports no stage usage (6 VLM calls on GPT.pdf, usage {}), so the formula ablation was not scheduled; it is run after the main remediation on the documents whose formula summary shows vlm > 0.
