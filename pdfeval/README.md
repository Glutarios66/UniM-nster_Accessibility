# pdfeval – Evaluationsframework für die PDF-Barrierefreiheit

`pdfeval` prüft **beliebige PDFs** gegen die 43 synthetisierten Anforderungen der Masterarbeit (Tabelle 3). Es ist unabhängig von jedem Remediation-System und folgt dem Evaluationsprozess aus Abbildung 2:

1. Core- und Supplemental-Anforderungen (`catalog/requirements.yaml`).
2. Evaluationskriterien als versionierte Regeln im ACT-Stil (`catalog/rules/*.yaml`): Applicability, Test Input, Expected Outcome, Assessment Logic, Normverweise.
3. Quantitative (**D**) und qualitative (**S**) Tests.
4. Deterministische Evaluation: `pass`, `fail`, `not_applicable` oder `inconclusive`. Grundlage sind eigene Prüfungen auf den PDF-Objekten sowie veraPDF (PDF/UA-2 + ISO/TS 32005, WTPDF).
5. GenAI-Evaluation: Rubrik 0–4. Standard `--depth quick`: 1 Lauf je Prüfobjekt, höchstens 3 Prüfobjekte je Regel. `--depth deep`: adaptiv, weitere Läufe (bis 3, Median, Streuungsprüfung) nur bei Urteilen an der Bestehensgrenze oder niedriger Konfidenz; eine Höchstnote 4 bekommt einen Bestätigungslauf. `--depth full`: immer 3 Läufe. Deterministische Vorfilter, Überspringen bei festem Q, Cache, Kosten (ADR-0010). Sichtbare, aber nicht als Table getaggte Datentabellen bewertet PER-13-S2 mit dem Seitenbild (ADR-0011).
6. Zusammenführung zu **T**, **S** und **Q** mit Coverage, Blocker-Begrenzung und Konformitätsstatus.
7. Bericht als JSON (versioniertes Schema) und zugängliches HTML.

> Der Konformitätsstatus ist eine Aussage dieses Frameworks und **keine** PDF/UA- oder WCAG-Zertifizierung. WCAG 3 ist ein Entwurf; Bronze, Silver und Gold werden nicht verwendet.

## Installation

```bash
cd pdfeval
uv sync                              # Python ≥ 3.12; Lockfile uv.lock
brew install verapdf tesseract       # optional, empfohlen (Linux: veraPDF-Installer, apt install tesseract-ocr)
uv run pdfeval catalog validate      # 43 Anforderungen, 116 Regeln (Katalog 2.2.0; 28 Core, 15 Supplemental), alle Implementierungen vorhanden
```

- Ohne **veraPDF** sind die Validator-Regeln `*-V1` `inconclusive`.
- Ohne **Tesseract** ist der OCR-Abgleich PER-19-D3 `inconclusive`.
- Ohne **Modell** sind alle S-Regeln `inconclusive`; S und Q werden dann nicht berechnet.

## Nutzung

```bash
# ein PDF (nur technischer Teil, kein API-Schlüssel nötig)
uv run pdfeval evaluate dokument.pdf -o reports/

# mit Integritätsprüfung gegen das Original
uv run pdfeval evaluate remediert.pdf --original original.pdf -o reports/

# mit GenAI (Anthropic; Übermittlung ausdrücklich erlauben) bzw. lokal mit Ollama
export ANTHROPIC_API_KEY=...
uv run pdfeval evaluate dokument.pdf --provider anthropic --model claude-opus-5-5 --allow-external \
       --generator-model <Modell, das das PDF erzeugt hat>
uv run pdfeval evaluate dokument.pdf --provider ollama --model qwen2.5vl:7b

# mit uniGPT der Uni Münster (OpenAI-kompatibel). UNIGPT_API_KEY steht in einer git-ignorierten .env
# (wird automatisch aus dem Arbeitsverzeichnis oder bis zu zwei Ebenen darüber geladen).
uv run pdfeval evaluate dokument.pdf --provider unigpt --model gemma-4-31B-it --allow-external
uv run pdfeval evaluate dokument.pdf --provider unigpt --model DeepSeek-V4-Flash --allow-external   # zweites Urteil

# Terminal: Ergebnis in Worten, Q/T/S, Integrität, Befunde nach Belegklasse (Fehler, KI-Hinweise, Offen).
# --details: zusätzlich Coverage, Item-Statistik und Hinweise der Score-Berechnung (report/summary.py)

# über den LiteLLM-Proxy (../deploy/litellm/README.md): eigener Schlüssel PDFEVAL_LITELLM_KEY mit Budget
uv run pdfeval evaluate dokument.pdf --provider litellm --model unigpt/DeepSeek-V4-Flash --allow-external

# Batch mit CSV-Export und Sensitivitätsanalyse
uv run pdfeval batch pdfs/ -o reports/ --csv batch.csv

# vor/nach Remediation: Differenz je Anforderung und Integrität
uv run pdfeval compare vorher.pdf nachher.pdf -o reports/

# Sensitivität über vorhandene Berichte
uv run pdfeval sensitivity reports/*.report.json

# Validierung der Evaluationslogik
uv run pdfeval mutations tests/data/built_good.pdf tests/data/tagged_report.pdf -o docs/validation
uv run pdfeval agreement reference/annotations.csv reports/*.report.json
uv run pytest -q
```

Ausgaben: `<name>.report.json` (Schema: `docs/report.schema.json`, erzeugt mit `pdfeval catalog schema`) und `<name>.report.html`. Der HTML-Bericht enthält:
- Q, T, S, Coverage, Status und Integrität;
- Belegklassen (Berichtsschema 1.3.0, ADR-0013): je nicht bestandener Regel `confirmed` (deterministisch belegt), `plausible_risk` (Modellurteil) oder `unverified` (nicht entscheidbar), mit Übersicht `evidence_summary`; ohne Einfluss auf die Scores;
- Ergebnisse nach POUR-Prinzip, je Anforderung bis zum einzelnen Befund (Regel, Seite, Objekt/Element, Beleg, Methode, Hinweis);
- Methodik mit allen Versionen, Konfiguration, Stichprobe und Kosten;
- Grenzen und Punkte für die menschliche Prüfung.

## Scoring (`catalog/scoring.yaml`, versioniert)

```
Instanzscore je D-Regel:  bestanden / (bestanden + fehlgeschlagen)
Semantikscore je S-Regel: Mittel der Item-Mediane / 4
Anforderung:              t_r = Mittel der D-Regeln, s_r = Mittel der S-Regeln
T = Σ w·t_r / Σ w   S = Σ w·s_r / Σ w   (Core 3, Supplemental 1)
Q = α·T + (1 − α)·S, α = 0,5
```

- **N/A und inconclusive** stehen nicht im Nenner. Sie senken die getrennt berichtete Coverage: Eine Anforderung gilt nur als geprüft, wenn alle ihre anwendbaren Regeln konklusiv sind.
- **Q fehlt**, wenn T oder S fehlt. Bei einer Core-Coverage unter 0,8 ist Q `provisional`.
- **Begrenzung:** Ein Fail einer D-Regel der Blocker (PER-06, PER-19) oder `integrity_failed` begrenzt Q auf 0,40. Reine Farbänderungen von Schrift an derselben Stelle (z. B. Kontrastreparatur) zählen seit Konfiguration 1.3.0 nicht als Integritätsverletzung (ADR-0012).
- **Konformitätsstatus:**
  - je Core Requirement ein Urteil (`assessment`, ADR-0014, Konfiguration 1.4.0): `met`, `minor` (Einzelmängel) oder
    `not_met`; die schlechteste Regel entscheidet. Eine D-Regel mit Instanzwert ≥ 0,95 gilt als erfüllt (Einzelfehler
    toleriert), 0,80–0,95 als Einzelmangel; eine S-Regel unter 0,75 mit Wert ≥ 0,50 als Einzelmangel; darunter
    `not_met`. Blocker (PER-06, PER-19): jeder Fail einer D-Regel ist `not_met`, S-Regeln werden abgestuft
    (Konfiguration 1.6.0, `strict_blockers: deterministic`, ADR-0025);
  - ein kritischer S-Befund (Item-Median ≤ `critical_max_score` der Regel, z. B. PER-19-S1: falscher Betrag, Name,
    Datum) macht jede Anforderung `not_met` (ADR-0025);
  - offene Kandidaten einer D-Regel mit `resolved_by` zählen nicht, sobald die genannte S-Regel konklusiv ist
    (bisher PER-17-D1 → PER-17-S1, ADR-0026);
  - `baseline_not_met`: ein Core Requirement `not_met`;
  - `baseline_incomplete`: eine anwendbare Core-Regel ist inconclusive;
  - `baseline_met_with_findings`: „weitgehend erfüllt“, einzelne Core Requirements mit Einzelmängeln;
  - `baseline_met`;
  - `baseline_met_plus`: zusätzlich alle Supplemental-Regeln bestanden.
  - Der bisherige strenge Status (ein Fail genügt) steht weiter in `scores.conformance_status_strict`.
- **GenAI** überstimmt nie ein deterministisches `fail`.
- **Q durch Deckel festgelegt** (config 1.2.0): Greift ein Deckel und ist α·T ≥ Deckel, ist Q für jedes S gleich dem Deckel. Die GenAI-Bewertung entfällt dann (`q_status: capped`); erzwingen mit `--semantic-when-capped`.
- **Grundlage von S** (`scores.S_basis`): Zahl der bewerteten Items, davon per GenAI bzw. deterministisch, an der Bestehensgrenze (Rubrik 2 oder 3) und wiederholt.
- **Lesart:** Q ist kompensatorisch. Hauptergebnisse sind T, S mit seiner Grundlage und der Konformitätsstatus.

## Neue Regel ergänzen

1. Regel in `src/pdfeval/catalog/rules/*.yaml` anlegen. Die `rule_id` muss mit der Anforderungs-ID beginnen. Stufe und Testtyp müssen zur Anforderung passen. `version` beginnt mit `1.0.0`; jede Änderung der Logik erhöht die Version.
2. **D-Regel:** in `src/pdfeval/checks/*.py` eine Funktion mit `@check("<implementation>")` schreiben. Sie gibt `Finding`-Instanzen zurück; jede Instanz ist pass, fail, not_applicable oder inconclusive und hat Seite, Objekt, Beleg und Methode. Kann die Prüfung nicht laufen, gibt sie `inconclusive` zurück und **niemals** `pass`.
3. **S-Regel:** Abschnitt `semantic` mit `task`, `prompt_version` und einer Rubrik 0–4 anlegen. In `src/pdfeval/semantic/inputs.py` einen `@builder("<task>")` schreiben, der nur die nötigen Daten liefert.
4. `uv run pdfeval catalog validate`, dann in `tests/test_rules.py` Pass-, Fail- und N/A-Fälle ergänzen (Builder-Spezifikation oder Mutation) und `uv run pytest`.
5. Für Validator-Abdeckung die Tabellen in `validation/gen_verapdf_mapping.py` anpassen und das Mapping neu erzeugen: `uv run python -m pdfeval.validation.gen_verapdf_mapping`.

## Dokumentation

- `docs/adr/`: Architekturentscheidungen (ADR-0001 bis ADR-0028; Versionsgeschichte des Katalogs im Kopf von
  `catalog/requirements.yaml`).
- `docs/catalog-discrepancies.md`: Unstimmigkeiten in Tabelle 3.
- `docs/validation/`: Mutationen, Validator-Vergleich, Regel-Fixtures.
- `docs/evaluation-report.md`: Abschlussbericht.
- `reference/`: Vorlage und Vorgehen für menschliche Referenzannotationen.
