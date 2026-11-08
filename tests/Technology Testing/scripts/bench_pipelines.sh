#!/bin/bash
# Technology test T6 (structure) and T7 (alt text): pdfa11y runs with isolated pipelines (evaluation: bench_eval.sh).
# ONLY=<regex> restricts the configurations, e.g. ONLY='Llama|mistral'.
# Outputs of the runs: $RUNS (outside the repository); metrics: results/T6_T7_runs.jsonl
set -u
cd "$(dirname "$0")/../../.."
T="tests/Technology Testing"
RUNS="${RUNS:?set RUNS to a scratch directory}"
set -a; . ./.env; set +a
export PDFA11Y_ALLOW_EXTERNAL_AI=true PDFA11Y_LLM_PROVIDER=unigpt PDFA11Y_VLM_PROVIDER=unigpt
TOTAL_CAP=1.5                              # all repair runs together (uniGPT credits, higher of the two figures)
PER_RUN=0.30                               # one run
declare -a CONFIGS=(
  "S1_existing_tags|S1_existing_tags|-"
  "S2_rule_based|S2_rule_based|-"
  "S3_llm_refine_gemma-4-31B-it|S3_llm_refine|gemma-4-31B-it"
  "S3_llm_refine_Llama-3.3-70B|S3_llm_refine|Llama-3.3-70B"
  "S3_llm_refine_mistral-small|S3_llm_refine|mistral-small"
  "S3_llm_refine_gpt-oss-120b|S3_llm_refine|gpt-oss-120b"
  "S4_vlm_gemma-4-31B-it|S4_vlm_page_structure|gemma-4-31B-it"
  "A1_alt_gemma-4-31B-it|A_genai_alt_text|gemma-4-31B-it"
  "A2_alt_gemma-3-27b-it|A_genai_alt_text|gemma-3-27b-it"
)
DOCS=("Informationen für Erstsemester" "gesamtmitdb2518")
for c in "${CONFIGS[@]}"; do
  IFS="|" read -r id pipe model <<< "$c"
  [[ -n "${ONLY:-}" && ! "$id" =~ $ONLY ]] && continue
  for doc in "${DOCS[@]}"; do
    out="$RUNS/$id/${doc// /_}"
    mkdir -p "$out"
    [ "$model" != "-" ] && export PDFA11Y_LLM_MODEL=$model PDFA11Y_VLM_MODEL=$model
    export PDFA11Y_MAX_CREDITS=$(python3 "$T/scripts/spent.py" "$RUNS" $TOTAL_CAP $PER_RUN)
    echo "BUDGET $id $doc left_for_run=$PDFA11Y_MAX_CREDITS"
    t0=$(python3 -c 'import time;print(time.time())')
    uv run pdfa11y process "Test Files/$doc.pdf" -p "$T/pipelines/$pipe.yaml" -o "$out" --no-cache < /dev/null > "$out.pdfa11y.log" 2>&1
    rc=$?
    t1=$(python3 -c 'import time;print(time.time())')
    echo "{\"config\":\"$id\",\"pipeline\":\"$pipe\",\"model\":\"$model\",\"doc\":\"$doc\",\"rc\":$rc,\"t_repair\":$(python3 -c "print(round($t1-$t0,1))"),\"out\":\"$out\"}" >> "$T/results/T6_T7_runs.jsonl"
    echo "DONE $id $doc rc=$rc"
  done
done
echo ALLDONE
