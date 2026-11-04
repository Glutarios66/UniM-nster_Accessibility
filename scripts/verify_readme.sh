#!/usr/bin/env bash
# Executes the README quick-start commands from a clean state and logs exit codes.
set -u
cd "$(dirname "$0")/.."
LOG=${1:-out/verify.log}
mkdir -p out; : > "$LOG"
run() { echo "\$ $*" >> "$LOG"; "$@" >> "$LOG" 2>&1; rc=$?; echo "[exit $rc]" >> "$LOG"; echo "$rc  $*"; }
run uv sync
run uv run pdfa11y fixtures
run uv run pdfa11y capabilities
run uv run pdfa11y pipelines list
run uv run pdfa11y process fixtures/pilot/report_figure.pdf -p auto --gt-manifest fixtures/manifest.json -o out/report
run uv run pdfa11y inspect out/report/remediated.pdf
run uv run pdfa11y fix fixtures/pilot/german.pdf -o out/fix
run uv run pdfa11y evaluate fixtures/pilot/german.pdf
run uv run pdfa11y ir show out/report/ir.json
FIG=$(uv run python -c "import json;ir=json.load(open('out/report/ir.json'));print(next(e['id'] for e in ir['elements'].values() if e['role']=='Figure'))")
RUN=$(uv run python -c "import json;print(json.load(open('out/report/manifest.json'))['run_id'])")
run uv run pdfa11y ir set out/report/ir.json "$FIG" --alt "Bar chart: remediated documents per quarter" -o out/edited.json
run uv run pdfa11y rerun "$RUN" --from-stage enrich --ir out/edited.json -o out/report_edited
run uv run pdfa11y inspect out/report_edited/remediated.pdf
run uv run pdfa11y batch fixtures/pilot -p auto --concurrency 3
run uv run pdfa11y compare fixtures/eval/paper.pdf --pipelines baseline,auto,hybrid,image_first -o out/compare
run uv run pdfa11y experiment run experiments/heldout.yaml -o out/experiments/heldout
run uv run pdfa11y experiment run experiments/pilot.yaml -o out/experiments/pilot
# API
uv run pdfa11y serve --port 8766 > out/api.log 2>&1 &
APIPID=$!
for i in $(seq 1 30); do curl -s localhost:8766/health >/dev/null && break; sleep 1; done
run curl -s -f localhost:8766/health
run curl -s -f -X POST localhost:8766/jobs/remediate -F file=@fixtures/pilot/report_figure.pdf -F pipeline=auto -o out/api_job.json
ARUN=$(python3 -c "import json;print(json.load(open('out/api_job.json'))['run_ids'][0])")
for i in $(seq 1 60); do S=$(curl -s localhost:8766/runs/$ARUN | python3 -c "import json,sys;print(json.load(sys.stdin)['status'])"); [ "$S" != queued ] && [ "$S" != running ] && break; sleep 1; done
echo "api run status: $S" >> "$LOG"
run curl -s -f -o out/api_remediated.pdf localhost:8766/runs/$ARUN/artifacts/output_pdf
run curl -s -f -o out/api_ir.json localhost:8766/runs/$ARUN/artifacts/ir
run curl -s -f -o out/api_report.json localhost:8766/runs/$ARUN/report
kill $APIPID
run uv run pytest -q
