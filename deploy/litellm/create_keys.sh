#!/usr/bin/env bash
# Legt je Werkzeug einen eigenen virtuellen Schlüssel mit Budget an und trägt ihn in die Projekt-.env ein
# (PDFA11Y_LITELLM_KEY, PDFEVAL_LITELLM_KEY). Die Schlüssel werden nicht ausgegeben.
# Voraussetzung: Proxy MIT Datenbank läuft (docker-compose.yml), LITELLM_MASTER_KEY in .env.
#
# Einheiten: Ein Budget zählt die Summe aller Kosten des Schlüssels. Damit USD (Claude) und uniGPT-Credits
# nicht addiert werden, dürfen die Schlüssel standardmäßig nur uniGPT- und Ollama-Modelle nutzen
# (Budget = Credits). Für Claude über den Proxy einen eigenen Schlüssel mit MODELS=claude-... anlegen.
# Budgets je Modell innerhalb eines Schlüssels (model_max_budget) erfordern bei LiteLLM eine Enterprise-Lizenz.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="${ENV_FILE:-$HERE/../../.env}"
URL="${LITELLM_ADMIN_URL:-http://127.0.0.1:4000}"
MODELS="${MODELS:-unigpt/gemma-4-31B-it,unigpt/DeepSeek-V4-Flash,unigpt/gpt-oss-120b,ollama/qwen2.5vl:7b}"
REMEDIATION_BUDGET="${REMEDIATION_BUDGET:-5}"    # Credits je Zeitraum
EVALUATION_BUDGET="${EVALUATION_BUDGET:-5}"
PERIOD="${BUDGET_PERIOD:-30d}"

set -a; . "$ENV_FILE"; set +a
: "${LITELLM_MASTER_KEY:?LITELLM_MASTER_KEY fehlt in $ENV_FILE}"

make_key() {  # alias budget envvar
  local alias="$1" budget="$2" var="$3"
  if grep -q "^${var}=" "$ENV_FILE"; then
    echo "$var steht schon in $ENV_FILE - übersprungen (zum Erneuern Zeile löschen)."
    return
  fi
  local body
  body=$(python3 - "$alias" "$budget" "$PERIOD" "$MODELS" <<'PY'
import json, sys
alias, budget, period, models = sys.argv[1:]
print(json.dumps({"key_alias": alias, "max_budget": float(budget), "budget_duration": period,
                  "models": [m for m in models.split(",") if m], "metadata": {"tool": alias}}))
PY
)
  local key
  key=$(curl -sf "$URL/key/generate" -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
        -H "Content-Type: application/json" -d "$body" | python3 -c 'import json,sys;print(json.load(sys.stdin)["key"])')
  printf '%s=%s\n' "$var" "$key" >> "$ENV_FILE"
  echo "$alias: Schlüssel angelegt (Budget $budget je $PERIOD) und als $var in $ENV_FILE eingetragen."
}

make_key pdfa11y-remediation "$REMEDIATION_BUDGET" PDFA11Y_LITELLM_KEY
make_key pdfeval-evaluation "$EVALUATION_BUDGET" PDFEVAL_LITELLM_KEY
echo "Verbrauch: $URL/ui  bzw.  curl -H 'Authorization: Bearer \$LITELLM_MASTER_KEY' $URL/key/info?key=<schlüssel>"
