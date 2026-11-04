# ADR-0007: uniGPT (Universität Münster) als GenAI-Provider

**Status:** angenommen (2026-11-04)

**Kontext:** Für die semantische Bewertung stand kein Anthropic-Schlüssel und kein Ollama zur Verfügung. Die Universität Münster stellt mit uniGPT eine OpenAI-kompatible Chat-Completions-API bereit (`https://gpt.uni-muenster.de/v1`, Bearer-Token; Doku: https://gpt.uni-muenster.de/docs/).

**Entscheidung:**
- **Anbindung:** eigener, kleiner `httpx`-Client in `semantic/providers.py` (`--provider unigpt`). Es gibt keine Abhängigkeit vom OpenAI-SDK und keine Code-Teilung mit `pdfa11y`, damit die Unabhängigkeit gewahrt bleibt (ADR-0001).
- **Schlüssel:** nur über `UNIGPT_API_KEY` aus der Umgebung oder einer git-ignorierten `.env`. Der Schlüssel erscheint weder im Code noch im Ledger noch im Bericht.
- **Übermittlung:** uniGPT ist ein entfernter Dienst. Es gilt `local = False`, die Übermittlung braucht also `--allow-external`.
  - Laut Doku verarbeiten *interne* Modelle (gemma, DeepSeek, gpt-oss, Qwen …) innerhalb der Universität.
  - *Externe* Modelle (GPT, Claude, Gemini) verarbeiten außerhalb der Universität.
  - Angaben zur Speicherdauer oder zur Nutzung für Training macht die Doku nicht.
- **Bildfähigkeit:** Live geprüft am 2026-11-04 mit einem Testbild (rotes Quadrat, blauer Kreis):

  | Modell | Ergebnis |
  |---|---|
  | `gemma-4-31B-it` | korrekt |
  | `DeepSeek-V4-Flash` | korrekt |
  | `gemma-3-27b-it` | korrekt |
  | `gpt-oss-120b` | **halluziniert** („rote Kreise, blaue Quadrate, grüne Dreiecke“) |
  | `mistral-small` | lehnt ab |

  Items mit Bildern gehen deshalb nur an Modelle der Positivliste `UNIGPT_VISION_MODELS`. Andere Modelle erhalten keine Bilder: Diese Items werden `inconclusive`, die Textaufgaben laufen weiter.
- **JSON-Ausgabe:**
  - Standard ist `response_format = json_object`; das Schema steht im Systemprompt, geprüft wird clientseitig mit `parse_reply`.
  - Der Modus `json_schema` (strict) ließ gemma nach dem ersten Stringfeld endlos Leerraum erzeugen, bis `max_tokens` erreicht war (reproduziert). Er bleibt per `UNIGPT_JSON_MODE=json_schema` wählbar.
  - `finish_reason = length` gilt als Fehler und wird nie geparst.
- **Reasoning-Modelle:** DeepSeek-V4-Flash und gpt-oss-120b verbrauchen Tokens für `reasoning_content`. Ihr `max_tokens` wird deshalb auf mindestens 4000 angehoben; eine leere Antwort gilt als Fehler.
- **Parameter:** `temperature = 0`. Pro Schlüssel sind 4 parallele Anfragen erlaubt; bei 429/5xx wird mit Backoff wiederholt.
- **Kosten:** uniGPT verrechnet Credits, keine USD. Das Ledger führt `credits` nach der Preistabelle der Doku, `cost_usd` bleibt leer.
- **Cache:** Der Schlüssel enthält jetzt auch die Anfrage-Signatur des Providers (JSON-Modus, Temperatur). Vorher wurden Antworten aus einem anderen JSON-Modus wiederverwendet.

**Folgen:**
- S und Q sind erstmals mit realen Modellen berechenbar.
- Zwei verschiedene uniGPT-Modelle (gemma, DeepSeek) liefern ein zweites, unabhängiges Urteil (Abschnitt 2 in `docs/evaluation-report.md`).
- Die Modellliste und die Bildfähigkeit können sich serverseitig ändern. Die Positivliste muss dann neu geprüft werden.
