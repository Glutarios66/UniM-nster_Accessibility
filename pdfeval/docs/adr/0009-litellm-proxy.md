# ADR-0009: LiteLLM-Proxy als Provider

**Status:** angenommen (2026-11-04)

## Kontext
Bisher bekam jeder Anbieter (Anthropic, Ollama, uniGPT) einen eigenen Client, und die Kosten wurden je Lauf
im Bericht aufgeführt. Es fehlten eine Gesamtübersicht über alle Läufe und Werkzeuge sowie eine Obergrenze
für Versuchsreihen.

## Entscheidung
- **Neuer Provider:** `--provider litellm --model <model_name>` spricht einen lokalen LiteLLM-Proxy an
  (`../deploy/litellm/`). `PDFEVAL_LITELLM_URL` (Standard `http://localhost:4000/v1`) und `PDFEVAL_LITELLM_KEY`
  konfigurieren den Zugang. Der Schlüssel ist ein eigener virtueller Schlüssel der Bewertung mit eigenem Budget,
  getrennt von dem der Reparatur.
- **Gemeinsame Basisklasse:** uniGPT und LiteLLM teilen sich `OpenAICompatibleProvider`. Er ist innerhalb von
  pdfeval neu implementiert; pdfeval importiert weder pdfa11y noch LiteLLM-Code (ADR-0001 bleibt gültig).
  Gemeinsam ist nur die Infrastruktur, also der Proxy-Prozess, kein Code.
- **Modellfakten aus dem Proxy:** Ob ein Modell Bilder sieht, ob die Daten lokal bleiben, das Mindestbudget,
  der JSON-Modus und die Kosteneinheit stammen aus `model_info` des Proxys. Fehlende Angaben werden
  vorsichtig ausgelegt: keine Bilder, das Modell gilt als extern und braucht `--allow-external`.
- **Protokoll:** Je Aufruf werden `proxy_cost` mit `proxy_cost_unit` und das tatsächlich bediente Modell samt
  Server (`model`) festgehalten. `totals.proxy_cost_by_unit` addiert USD und Credits nie zusammen.
- **Cache:** Der Cache-Schlüssel enthält `api: litellm-proxy-1`. Antworten über den Proxy und direkte
  uniGPT-Antworten werden also nicht vermischt.

## Konsequenzen
- **Unabhängigkeit:** Die Bewertung kann ein anderes Modell als die Reparatur nutzen, über dieselbe Adresse.
  Die bestehende Warnung „gleiches Modell bewertet sich selbst“ greift weiterhin, weil sie auf den
  Modellnamen schaut.
- **Abweichende Kostenangaben bei uniGPT:** uniGPT meldet seine Kosten selbst im Antwort-Header (1,0 je 1 Mio.
  Tokens). Die Credit-Tabelle der Doku nennt andere Werte. Beide Zahlen werden protokolliert, keine wird in
  die andere umgerechnet.
- **Live-Test (2026-11-04, Überschriften-Beispiel, `unigpt/DeepSeek-V4-Flash` über den Proxy):**
  - 39 Aufrufe, 1 ungültige Antwort;
  - 0,044 Credits laut Proxy;
  - PER-08, PER-09 und PER-10 korrekt als fail erkannt.
