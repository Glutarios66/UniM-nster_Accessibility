# Evaluation

Evaluation is separate from generation. Validation-stage adapters read the
**output PDF** (not the IR) and contribute `CheckResult`s. These are aggregated
per requirement of the catalogue (`config/requirements.yaml`, mapping in
`requirements_mapping.md`) into `evaluation_report.json`.

## Methods

| Method | What it checks | Limits |
|---|---|---|
| `structural:pikepdf` (S01–S15) | Tagged-PDF invariants, re-parsed from scratch (no writer imports): tree, roles, MCID↔tree↔ParentTree↔OBJR, all painted content tagged or artifact (with a plausibility check on artifact text), Figure alt, heading hierarchy, lists, tables, annotations, Lang, title, fonts, bookmarks, text availability | technical, not semantic |
| `verapdf:<profile>` | Official PDF/UA-1, PDF/UA-2 or WTPDF rules, with an explicit profile. Per failed rule: clause, test, check count, contexts. Per clause without failures: `pass` if objects were checked, `not_applicable` if none were | machine-checkable subset only |
| `ground_truth:manifest` | Against dataset annotations: heading precision/recall/F1 and order concordance, language, list/table/figure counts | only where annotations exist |
| `genai:<provider>/<model>` | Separate evaluator role, rubric 0–3 per criterion: alt_text, reading_order, headings, figure_captions, tables, lists; with confidence, rationale, repeat variance, and a `same_model_as_remediation` flag | model judgement, **not** ground truth |

A method that cannot run produces a `not_run` check (`failure_kind:
validator_unavailable`) and leaves its requirements `not_tested`. It never
passes them.

## Check and requirement statuses

* **Checks:** `pass`, `fail`, `warning`, `not_applicable`, `not_tested`,
  `not_run`, `unsupported`, `inconclusive`.
* **Failure kind:** `absent_feature`, `invalid_implementation`,
  `inconclusive`, or `validator_unavailable`.
* **Requirements:** a requirement fails if any applicable error-severity check
  fails. It gets `warning` for warnings and `pass` only with at least one
  passing executed check. Disagreement between methods is listed under
  `conflicts`.

## Metrics (`metrics` in the report and the run manifest)

* requirement counts per status;
* structural and technical check pass rates;
* veraPDF ran / profile / compliant / failed rules / failed checks;
* mean semantic score (0–3);
* critical failures (failed high-priority requirements);
* per-stage timing;
* AI calls, tokens and estimated cost;
* issue counts;
* elements needing review (intervention estimate);
* `conformance_claimed`.

`experimental_wcag3_inspired_score` is a weighted share of tested requirements
(pass = 1, warning = 0.5, fail = 0; weights high = 3, medium = 2, low = 1). It
is an **experimental research metric**, not a WCAG 3 Bronze, Silver or Gold
rating, and it ignores untested requirements (check `requirements_not_tested`
next to it).

## Conformance

* PDF/UA identification (`pdfuaid:part=1`) is written only when veraPDF `ua1`
  reports zero failures for the identified file (`conformance_gate`).
* This means "passes the machine-checkable PDF/UA-1 rules of veraPDF X.Y". It
  does not establish human-verified conformance: alt-text equivalence, reading
  order and heading semantics are outside what veraPDF can check.
* `/MarkInfo /Marked true` on its own is never treated as conformance.
