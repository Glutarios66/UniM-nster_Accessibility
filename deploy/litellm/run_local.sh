#!/usr/bin/env bash
# LiteLLM-Proxy lokal ohne Docker starten (http://127.0.0.1:4000/v1).
#
# * feste Version (LITELLM_VERSION) und --exclude-newer: auch alle mitinstallierten Pakete stammen
#   aus der Zeit vor diesem Datum (Schutz vor frisch kompromittierten Releases, vgl. PyPI-Vorfall März 2026)
# * Geheimnisse kommen aus der Projekt-.env (nie committen); ein fehlender LITELLM_MASTER_KEY wird
#   erzeugt und dort eingetragen, ohne ihn auszugeben
# * ohne DATABASE_URL laufen Aufrufe und Kostenheader, aber KEINE virtuellen Schlüssel/Budgets
#   (dafür docker-compose.yml oder eine eigene Postgres-Instanz)
set -euo pipefail

LITELLM_VERSION="${LITELLM_VERSION:-1.105.3}"
EXCLUDE_NEWER="${LITELLM_EXCLUDE_NEWER:-2026-10-22}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="${ENV_FILE:-$HERE/../../.env}"

if [ -f "$ENV_FILE" ]; then
  if ! grep -q '^LITELLM_MASTER_KEY=' "$ENV_FILE"; then
    printf '\n# LiteLLM-Proxy (deploy/litellm): Verwaltungsschlüssel, nicht in die Tools eintragen\nLITELLM_MASTER_KEY=sk-%s\n' \
      "$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')" >> "$ENV_FILE"
    echo "LITELLM_MASTER_KEY erzeugt und in $ENV_FILE eingetragen."
  fi
  set -a; . "$ENV_FILE"; set +a
else
  echo "Hinweis: $ENV_FILE fehlt; Schlüssel müssen in der Umgebung gesetzt sein." >&2
fi
: "${LITELLM_MASTER_KEY:?LITELLM_MASTER_KEY fehlt}"
[ -z "${DATABASE_URL:-}" ] && echo "Hinweis: keine DATABASE_URL -> keine virtuellen Schlüssel und Budgets (nur Master-Key)." >&2

cd "$HERE"
exec uv tool run --exclude-newer "$EXCLUDE_NEWER" --python 3.12 \
  --from "litellm[proxy]==${LITELLM_VERSION}" \
  litellm --config "$HERE/config.yaml" --host 127.0.0.1 --port "${LITELLM_PORT:-4000}"
