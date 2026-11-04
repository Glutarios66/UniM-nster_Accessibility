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
| `GET /runs/{id}` | per-stage status, timing, cache use, errors, decisions, artifacts |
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

curl -s localhost:8000/runs/run-XXXX | jq '.status, .route, .stages[].status'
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
