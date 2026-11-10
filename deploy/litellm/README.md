# LiteLLM-Proxy für pdfa11y und pdfeval

> Dieser Ordner ist für den lokalen Rechner. Die Variante für die öffentliche API (nur uniGPT, eigene Schlüssel der
> Nutzer direkt zum Anbieter) liegt in [`deploy/server/litellm/`](../server/litellm/), siehe D27.

Ein lokaler Proxy vor allen KI-Modellen. Beide Werkzeuge rufen nur noch
`http://localhost:4000/v1` auf, und zwar jeweils mit einem eigenen Schlüssel. Welche Modelle es
gibt und was sie kosten, steht an einer Stelle: in [`config.yaml`](config.yaml).

```
pdfa11y  ── PDFA11Y_LITELLM_KEY ─┐                    ┌─> uniGPT (gemma, DeepSeek, gpt-oss)
                                 ├─> LiteLLM-Proxy ───┼─> Anthropic (Claude)
pdfeval  ── PDFEVAL_LITELLM_KEY ─┘   Budgets, Spend   └─> Ollama (lokal)
```

In die Werkzeuge wird kein LiteLLM-Code eingebunden. Sie sprechen nur HTTP mit dem Proxy.
Die bisherigen direkten Anbieter (`anthropic`, `unigpt`, `ollama`) funktionieren weiterhin.

## Start

**Variante A: mit Docker, inklusive Budgets.** Empfohlen.

```bash
# einmalig in .env: LITELLM_MASTER_KEY=sk-…  LITELLM_DB_PASSWORD=…  UNIGPT_API_KEY=…
cd deploy/litellm
docker compose --env-file ../../.env up -d
./create_keys.sh            # legt PDFA11Y_LITELLM_KEY und PDFEVAL_LITELLM_KEY mit Budget an
```

Den Verbrauch je Schlüssel und Modell zeigt das Dashboard unter `http://127.0.0.1:4000/ui`
(Anmeldung mit dem Master-Key).

**Variante B: ohne Docker.**

```bash
deploy/litellm/run_local.sh
```

Dabei laufen die Aufrufe und Kostenangaben, aber es gibt keine Budgets, weil dafür Postgres
nötig ist. Die Werkzeuge nutzen dann den Master-Key als Schlüssel.

## Werkzeuge umstellen

```bash
# pdfa11y (.env)
PDFA11Y_ALLOW_EXTERNAL_AI=true
PDFA11Y_LLM_PROVIDER=litellm   PDFA11Y_LLM_MODEL=unigpt/gemma-4-31B-it
PDFA11Y_VLM_PROVIDER=litellm   PDFA11Y_VLM_MODEL=unigpt/gemma-4-31B-it

# pdfeval: anderes Modell als die Reparatur
pdfeval evaluate datei.pdf --provider litellm --model unigpt/DeepSeek-V4-Flash --allow-external
```

## Was die Werkzeuge vom Proxy lesen

Die Werkzeuge lesen `model_info` je Modell über `/model/info`. Fehlt ein Eintrag, verhalten sie
sich vorsichtig: keine Bilder, und das Modell gilt als extern.

| Feld | Wirkung |
|---|---|
| `supports_vision` | Bilder werden nur an Modelle mit `true` geschickt. Das schützt vor erfundenen Alternativtexten, etwa von `gpt-oss`. |
| `data_stays_local` | Nur bei `true` (z. B. Ollama) ist keine Einwilligung zur Übermittlung nötig. Alles andere braucht `PDFA11Y_ALLOW_EXTERNAL_AI=true` bzw. `--allow-external`. |
| `min_output_tokens` | Mindestbudget für Reasoning-Modelle |
| `json_mode` | `json_object` (Standard) oder `json_schema` |
| `cost_unit` | `usd` oder `credits`. Credits werden nie als USD gezählt. |

Jeder Aufruf wird im Protokoll mit `proxy_cost`, `proxy_cost_unit` und `served_by` festgehalten.
`served_by` ist das tatsächlich bediente Modell samt Server, wichtig für die Reproduzierbarkeit.

## Kosten bei uniGPT

uniGPT ist selbst ein LiteLLM-Proxy (Live-Test 2026-11-04, Version 1.106.4). Unser Proxy übernimmt
die Kosten, die uniGPT in seiner Antwort meldet, nicht die Preise aus `config.yaml`.

uniGPT meldet dabei **1,0 je 1 Mio. Tokens** (gemma-4, Ein- und Ausgabe). Die Tabelle in der uniGPT-Doku
nennt dagegen 0,09 bzw. 0,16 Credits je 1 Mio. Tokens. Welche der beiden Zahlen uniGPT tatsächlich
abbucht, sagt die Doku nicht. Die direkte uniGPT-Anbindung protokolliert deshalb beide Werte
(`credits` nach Doku, `unigpt_reported_cost` nach Header). Die Budgets im Proxy zählen die von uniGPT
gemeldete Zahl und sind damit eher zu vorsichtig als zu großzügig.

## Einheiten und Budgets

Ein Budget summiert alle Kosten eines Schlüssels. USD und Credits dürfen nicht im selben Budget
landen. `create_keys.sh` erlaubt den Schlüsseln deshalb standardmäßig nur uniGPT- und
Ollama-Modelle.

Für Claude über den Proxy legst du einen eigenen Schlüssel an:

```bash
MODELS=claude-sonnet-5-5 REMEDIATION_BUDGET=10 ./create_keys.sh
```

Vorher die vorhandene Zeile `PDFA11Y_LITELLM_KEY` aus `.env` entfernen. Getrennte Budgets je Modell
innerhalb eines Schlüssels erfordern bei LiteLLM eine Enterprise-Lizenz.

## Sicherheit

- **Feste Versionen:** Image `v1.105.3`, Paket `litellm==1.105.3`. `run_local.sh` lädt auch alle
  abhängigen Pakete nur in einem Stand vor dem 22.10.2026 (`--exclude-newer`). Hintergrund: Im
  März 2026 waren zwei LiteLLM-Versionen auf PyPI mit Schadcode kompromittiert. Neue Versionen
  daher erst übernehmen, wenn sie mindestens zwei Wochen alt sind.
- **Nur lokal erreichbar:** Der Proxy ist nur an `127.0.0.1` gebunden.
- **Keine Dokumentinhalte gespeichert:** `store_prompts_in_spend_logs: false`, Dokumentinhalte
  landen also nicht in der Proxy-Datenbank.
- **Schlüssel getrennt:** Der Master-Key dient nur der Verwaltung. Jedes Werkzeug hat einen eigenen,
  begrenzten Schlüssel. Alle Schlüssel stehen nur in der git-ignorierten `.env`.
