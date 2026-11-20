# REST API

Start it with `uv run pdfa11y serve --port 8000` (embedded worker pool;
`PDFA11Y_EMBEDDED_WORKER=false` + `uv run pdfa11y worker` runs separate worker
processes instead). The interactive docs are at `/docs`; the schema is at
`/openapi.json` and in [`openapi.json`](openapi.json).

Every operation that does PDF processing returns **202** with job and run IDs.
Poll `/runs/{id}` (statuses: `queued → running → succeeded | partial |
unavailable | failed`).

| Method & path | Purpose |
|---|---|
| `GET /health`, `GET /capabilities` | status; validators, OCR, AI roles, adapters (+ param schemas) |
| `GET /pipelines`, `GET /pipelines/{name}`, `POST /pipelines/validate` | list, show, validate YAML |
| `POST /documents`, `GET /documents` | upload (hash-deduplicated), list |
| `POST /jobs/remediate` | file **or** `document_id`, `pipeline` (default `auto`), `options` JSON |
| `POST /jobs/fix` | deterministic fixing only |
| `POST /jobs/evaluate` | evaluation only (no modification) |
| `POST /jobs/batch` (multipart files) / `POST /jobs/batch-documents` (JSON) | batch |
| `POST /jobs/compare` | one document × several pipelines (× repeats) |
| `GET /jobs/{id}`, `GET /jobs/{id}/comparison` | aggregated status; comparison table |
| `GET /runs/{id}` | short status (default since 2026-11-18): `run_id`, `status`, `pipeline`, `route`, `duration_s`, `verapdf_compliant`, `error`, `incomplete_steps` (only if a step was partial/failed/unavailable), `output_pdf` (download path), `details`; `?details=true`: the full record with per-stage status, timing, cache use, errors, decisions, metrics, artifacts |
| `GET /runs/{id}/report` | evaluation report |
| `GET /runs/{id}/artifacts/{kind}` | `output_pdf`, `ir`, `evaluation_report`, `manifest`, `verapdf_report`, `write_mapping`, `ai_calls`, `working_pdf` |
| `POST /runs/{id}/rerun` | rerun after `from_stage` from the cached IR, optionally with reviewed `edits` (role, alt, lang) |
| `POST /experiments`, `GET /experiments/{name}` | run an experiment matrix in the background |

## curl examples (executed, see `verification.md`)

```bash
# remediate with automatic routing
curl -s -X POST localhost:8000/jobs/remediate \
     -F file=@fixtures/pilot/report_figure.pdf -F pipeline=auto
# -> {"job_id":"job-…","run_ids":["run-…"],"status":"queued",…}

curl -s localhost:8000/runs/run-XXXX                    # short status
# -> {"run_id":"run-…","status":"partial","pipeline":"auto","route":"hybrid","duration_s":145.7,
#     "verapdf_compliant":true,"error":null,"incomplete_steps":["genai_tables"],"output_pdf":"/runs/run-…/artifacts/output_pdf",…}
curl -s 'localhost:8000/runs/run-XXXX?details=true' | jq '.status, .route, .stages[].status'
curl -s -o remediated.pdf localhost:8000/runs/run-XXXX/artifacts/output_pdf
curl -s localhost:8000/runs/run-XXXX/artifacts/ir > ir.json
curl -s localhost:8000/runs/run-XXXX/report | jq .metrics

# review/edit: set alt text of figure e34, then re-run write + validate only
curl -s -X POST localhost:8000/runs/run-XXXX/rerun -H 'content-type: application/json' \
     -d '{"from_stage":"enrich","edits":[{"element_id":"e34","alt":"Bar chart …"}]}'

# compare strategies on one document
DOC=$(curl -s -X POST localhost:8000/documents -F file=@fixtures/eval/paper.pdf | jq -r .id)
curl -s -X POST localhost:8000/jobs/compare -H 'content-type: application/json' \
     -d "{\"document_id\":\"$DOC\",\"pipelines\":[\"baseline\",\"auto\",\"hybrid\"]}"
curl -s localhost:8000/jobs/job-XXXX/comparison | jq .rows

# evaluation only, explicit PDF/UA-2 profile
curl -s -X POST localhost:8000/jobs/evaluate -F file=@some.pdf -F 'options={"validation_profile":"ua2"}'
```

## Own AI keys (`X-AI-Key`)

Status: implemented 2026-11-08 (`api/app.py::_byok`, `infrastructure/secrets.py`, `workers/worker.py`).

A client may send its own provider key for OpenAI, Anthropic or Gemini with a remediation job
(`/jobs/remediate`, `/jobs/batch`, `/jobs/batch-documents`, `/jobs/compare`):

- header `X-AI-Key: <provider key>`;
- `options.ai_provider`: `openai` | `anthropic` | `gemini` (required together with the header);
- `options.ai_model`: optional; defaults `gpt-5.5`, `claude-opus-5-5`, `gemini-3.5-flash` (`gateway.BYOK_PROVIDERS`).

Behaviour:

- The key replaces the server configuration for the remediation roles `llm` and `vlm` of these runs only. The
  evaluation after the run is pdfeval's deterministic part and uses no model (D40).
- The API key must have GenAI permission (`allow_ai`, the default for new keys since D49); otherwise **403**. Header without provider (or the reverse):
  **422**. API without embedded worker: **503**. Reruns with an own key: **422** (submit a new job).
- The key is never stored: the run options keep only `byok: {ref, provider, model}`. The key stays in the memory of
  the API process until the embedded worker claims the run and is then passed to that run's child process only.
  After a restart, or after `PDFA11Y_BYOK_TTL_S` (default 6 h) without being claimed, the run fails with
  "the AI key supplied for this run is no longer available"; resubmit it.
- AI error messages are redacted before they reach the ledger or the IR issues.
- `GET /capabilities` lists the providers and default models under `own_ai_keys`.
- Per-run caps apply as usual (`PDFA11Y_MAX_COST_USD`).

```bash
curl -s -X POST $U/jobs/remediate -H "X-API-Key: pa11y_…" -H "X-AI-Key: sk-ant-…" \
     -F file=@doc.pdf -F pipeline=hybrid -F 'options={"ai_provider":"anthropic"}'
```
