#!/usr/bin/env bash
# Legt den virtuellen LiteLLM-Schlüssel der pdfa11y-API an (Budget in uniGPT-Credits je Zeitraum) und trägt ihn als
# PDFA11Y_LITELLM_KEY in /etc/pdfa11y/env ein. Der Schlüssel wird nicht ausgegeben. Auf dem Server als root ausführen,
# nachdem der Proxy läuft (docker compose ... up -d).
#
#   BUDGET=20 PERIOD=30d ./create_key.sh          # Beispielwerte; Budget nach Kontingent wählen
#
# Hinweis Einheiten: uniGPT meldet seine Kosten selbst (1,0 je 1 Mio. Tokens, Live-Test 2026-11-04); das Budget zählt
# diese Zahl (deploy/litellm/README.md, "Kosten bei uniGPT").
set -euo pipefail

LITELLM_ENV="${LITELLM_ENV:-/etc/pdfa11y/litellm.env}"
PDFA11Y_ENV="${PDFA11Y_ENV:-/etc/pdfa11y/env}"
URL="${LITELLM_ADMIN_URL:-http://127.0.0.1:4000}"
MODELS="${MODELS:-unigpt/gemma-4-31B-it,unigpt/DeepSeek-V4-Flash}"
BUDGET="${BUDGET:?BUDGET (Credits je Zeitraum) angeben, z. B. BUDGET=20}"
PERIOD="${PERIOD:-30d}"
RPM="${RPM:-}"                                   # optional: Anfragen je Minute für den Schlüssel

set -a; . "$LITELLM_ENV"; set +a
: "${LITELLM_MASTER_KEY:?LITELLM_MASTER_KEY fehlt in $LITELLM_ENV}"

if grep -q '^PDFA11Y_LITELLM_KEY=' "$PDFA11Y_ENV" 2>/dev/null; then
  echo "PDFA11Y_LITELLM_KEY steht schon in $PDFA11Y_ENV - übersprungen (zum Erneuern Zeile löschen)."
  exit 0
fi

body=$(python3 - "$BUDGET" "$PERIOD" "$MODELS" "$RPM" <<'PY'
import json, sys
budget, period, models, rpm = sys.argv[1:]
d = {"key_alias": "pdfa11y-api", "max_budget": float(budget), "budget_duration": period,
     "models": [m for m in models.split(",") if m], "metadata": {"tool": "pdfa11y-api"}}
if rpm:
    d["rpm_limit"] = int(rpm)
print(json.dumps(d))
PY
)
key=$(curl -sf "$URL/key/generate" -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json" \
      -d "$body" | python3 -c 'import json,sys;print(json.load(sys.stdin)["key"])')
umask 077
printf '\n# LiteLLM-Proxy (deploy/server/litellm): virtueller Schlüssel mit Budget\nPDFA11Y_LITELLM_KEY=%s\n' "$key" >> "$PDFA11Y_ENV"
echo "pdfa11y-api: Schlüssel angelegt (Budget $BUDGET je $PERIOD, Modelle $MODELS) und in $PDFA11Y_ENV eingetragen."
echo "Danach: systemctl restart pdfa11y-api"
