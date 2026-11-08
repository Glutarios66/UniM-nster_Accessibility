#!/bin/bash
# pdfeval for every T6/T7 run in $RUNS: deterministic (all runs) and, for the alt-text runs (A*), semantic quick
# with DeepSeek-V4-Flash (cap EVAL_CAP credits in total).
set -u
cd "$(dirname "$0")/../../.."
ROOT=$PWD
RUNS="${RUNS:?set RUNS}"
set -a; . ./.env; set +a
EVAL_CAP=0.8
for out in "$RUNS"/*/*/; do
  out=${out%/}
  [ -f "$out/remediated.pdf" ] || continue
  doc=$(basename "$out"); doc=${doc//_/ }
  cfg=$(basename "$(dirname "$out")")
  if [ ! -f "$out/pdfeval/remediated.report.json" ]; then
    (cd pdfeval && uv run pdfeval evaluate "$out/remediated.pdf" --original "$ROOT/Test Files/$doc.pdf" -o "$out/pdfeval" \
       < /dev/null > "$out.pdfeval.log" 2>&1)
    echo "EVAL $cfg $doc rc=$?"
  fi
  case "$cfg" in A*|S2_rule_based)
    if [ ! -f "$out/pdfeval_semantic/remediated.report.json" ]; then
      spent=$(python3 - "$RUNS" <<'PY'
import glob, json, sys
s = 0.0
for f in glob.glob(sys.argv[1] + "/*/*/pdfeval_semantic/*.report.json"):
    t = (json.load(open(f)).get("semantic") or {}).get("totals") or {}
    s += max(t.get("credits") or 0, t.get("unigpt_reported_cost") or 0)
print(s)
PY
)
      left=$(python3 -c "print(max(0.0, $EVAL_CAP - $spent))")
      echo "EVALBUDGET $cfg $doc left=$left"
      (cd pdfeval && PDFEVAL_MAX_CREDITS=$left uv run pdfeval evaluate "$out/remediated.pdf" --original "$ROOT/Test Files/$doc.pdf" \
         -o "$out/pdfeval_semantic" --provider unigpt --model DeepSeek-V4-Flash --allow-external --depth quick \
         < /dev/null > "$out.pdfeval_semantic.log" 2>&1)
      echo "SEM $cfg $doc rc=$?"
    fi;;
  esac
done
echo EVALDONE
