# Anleitung: pdfa11y und pdfeval selbst benutzen

Diese Anleitung erklärt drei Dinge: wie du PDFs barrierefrei machst, wie du sie nur bewertest und wie du die Verarbeitung anpasst. Alle Befehle startest du im Projektordner.

```bash
cd /Users/talhayilmaz/Documents/Accessibility_Project
```

Im Projekt gibt es **zwei Programme**:

| Programm | Aufgabe | Ort |
|---|---|---|
| **pdfa11y** | repariert ein PDF: Tags, Struktur, Alternativtexte und Metadaten | `src/pdfa11y/` |
| **pdfeval** | bewertet ein PDF gegen die 43 Anforderungen (T-, S- und Q-Score) und ändert es nie | `pdfeval/` (eigenständig, hängt nicht von pdfa11y ab) |

---

## 1. Einmalige Einrichtung und Kontrolle

```bash
uv sync --extra opendataloader                          # Projektumgebung (OpenDataLoader ist optional)
(cd pdfeval && uv sync)                                 # Umgebung für pdfeval
uv run pdfa11y capabilities                             # Was ist installiert und verfügbar?
```

`capabilities` zeigt, ob diese Werkzeuge bereitstehen:

- veraPDF, Tesseract und Java;
- die KI-Anbieter;
- Docling, DocLayout-YOLO, EasyOCR und PaddleOCR.

Docling, EasyOCR und PaddleOCR laufen in **eigenen, abgeschotteten Umgebungen** (über `uv run --no-project …`). Beim ersten Lauf laden sie ihre Modelle herunter, deshalb dauert dieser Lauf länger. Die Modelle landen in `var/models/`.

**Einstellungen** stehen in `.env`. Die Datei ist von git ausgeschlossen, und der uniGPT-Schlüssel liegt nur dort. Alle möglichen Variablen mit Erklärung findest du in `.env.example`. Die wichtigsten:

```bash
UNIGPT_API_KEY=...                    # niemals committen
PDFA11Y_ALLOW_EXTERNAL_AI=true        # erst damit dürfen Inhalte an uniGPT gehen
PDFA11Y_LLM_PROVIDER=unigpt           # Textmodell (Strukturverbesserung)
PDFA11Y_VLM_PROVIDER=unigpt           # Bildmodell (Alternativtexte, Formeln)
PDFA11Y_LLM_MODEL=gemma-4-31B-it
PDFA11Y_VLM_MODEL=gemma-4-31B-it
PDFA11Y_MAX_CREDITS=0.5               # Kostendeckel pro Lauf
PDFA11Y_DOCLAYOUT_YOLO_WEIGHTS=var/models/doclayout_yolo/doclayout_yolo_docstructbench_imgsz1024.pt
```

Ohne `PDFA11Y_ALLOW_EXTERNAL_AI=true` läuft alles **ohne KI**. KI-Schritte werden dann übersprungen oder durch regelbasierte Alternativen ersetzt.

---

## 2. Ein PDF barrierefrei machen

```bash
uv run pdfa11y process "Test Files/GPT.pdf" -p baseline -o out/gpt_baseline
```

- **`-p`:** wählt die Pipeline, also den Ablauf (siehe Abschnitt 4).
- **`-o`:** ist der Ausgabeordner.
- **`--no-cache`:** rechnet alles neu, statt Zwischenergebnisse wiederzuverwenden. Das brauchst du nach Codeänderungen.
- **`--semantic-eval`:** hängt zusätzlich eine KI-Bewertung an.

Im Ausgabeordner liegen diese Dateien:

| Datei | Inhalt |
|---|---|
| `remediated.pdf` | das barrierefreie Ergebnis |
| `ir.json` | die Zwischenrepräsentation mit allen Elementen, Rollen, Entscheidungen und Problemen |
| `verapdf_report.json` | die PDF/UA-Prüfung |
| `evaluation_report.json` | die strukturellen Prüfungen |
| `manifest.json` | was gelaufen ist: Versionen, Zeiten, KI-Kosten |
| `write_mapping.json` | welches IR-Element zu welchem PDF-Tag wurde |

Die Ausgabe im Terminal zeigt pro Stufe den Status (`ok`, `partial`, `skipped`, `failed`) und am Ende das veraPDF-Ergebnis.

**Mit KI über uniGPT**, nur für Dokumente, für die du die Einwilligung hast:

```bash
PDFA11Y_ALLOW_EXTERNAL_AI=true PDFA11Y_LLM_PROVIDER=unigpt PDFA11Y_VLM_PROVIDER=unigpt \
PDFA11Y_LLM_MODEL=gemma-4-31B-it PDFA11Y_VLM_MODEL=gemma-4-31B-it PDFA11Y_MAX_CREDITS=0.5 \
uv run pdfa11y process "Test Files/GPT.pdf" -p hybrid -o out/gpt_hybrid
```

**Nur Metadaten reparieren** (Sprache, Titel, Lesezeichen, ohne Neutaggen):

```bash
uv run pdfa11y fix "Datei.pdf" -o out/fix
```

**PDF 1.x oder 2.0:**

- PDF 1.x wird automatisch nach **PDF/UA-1** erzeugt.
- PDF 2.0 wird automatisch nach **PDF/UA-2** erzeugt; Formeln bekommen dann zusätzlich MathML.
- Die Erkennungskennung (PDF/UA-Kennung) wird nur gesetzt, wenn veraPDF keine Fehler findet.

---

## 3. Nur bewerten, ohne Änderung

pdfeval läuft aus seinem eigenen Ordner:

```bash
cd pdfeval
# ohne KI: nur deterministische Prüfungen (T-Score)
uv run pdfeval evaluate ../out/gpt_baseline/remediated.pdf --original "../Test Files/GPT.pdf" -o ../out/gpt_baseline/pdfeval

# mit KI-Bewertung (S-Score). Standard: 1 Lauf je Prüfobjekt. Nur mit --depth deep: 3 Läufe
PDFEVAL_MAX_CREDITS=0.15 uv run pdfeval evaluate ../out/gpt_baseline/remediated.pdf --original "../Test Files/GPT.pdf" \
  -o ../out/gpt_baseline/pdfeval --provider unigpt --model DeepSeek-V4-Flash --allow-external
cd ..
```

- **Ergebnis:** `<name>.report.json` und `<name>.report.html`. Den HTML-Bericht öffnest du im Browser.
- **`--original`:** aktiviert die Integritätsprüfung. Sie prüft, ob Seitenbild und sichtbare Wörter unverändert sind.
- **`--standard auto|ua1|ua2`:** legt den Maßstab fest. Standard ist `auto`, dann bestimmt die PDF-Version den Maßstab.

Weitere Befehle:

```bash
uv run pdfeval compare vorher.pdf nachher.pdf -o reports/   # Vorher/Nachher je Anforderung
uv run pdfeval batch ordner/ -o reports/                    # viele PDFs, CSV-Export
```

pdfa11y hat ebenfalls einen kurzen Bewertungsbefehl (veraPDF und strukturelle Prüfungen, ohne Änderung):

```bash
uv run pdfa11y evaluate "Datei.pdf"
```

---

## 4. Workflows (Pipelines): auswählen, ändern, neu anlegen

Eine Pipeline ist eine YAML-Datei in `src/pdfa11y/config/pipelines/`. Sie legt fest, welche **Technologie** in welchem **Verarbeitungsschritt** läuft.

```bash
uv run pdfa11y pipelines list              # alle Pipelines mit Beschreibung
uv run pdfa11y pipelines validate datei.yaml
```

Die vorhandenen Pipelines:

| Pipeline | Wofür |
|---|---|
| `baseline` | deterministisch, ohne KI: regelbasierte Struktur, PaddleOCR bei Scans (Ersatz: Tesseract), lokale Formelerkennung |
| `auto` | Standard. Wählt je Dokument baseline, hybrid oder preserve und schreibt die Begründung in `execution_report.json` |
| `hybrid` | baseline + KI: Strukturverbesserung, Formeln mit Gegenprüfung, Alternativtexte |
| `preserve` | vorhandene Tags behalten und nur ergänzen |
| `image_first` | Strukturerkennung über das Seitenbild mit einem Bildmodell |
| `opendataloader`, `docling`, `doclayout_yolo`, `paddle_layout` | Struktur von externen Layout-Werkzeugen |
| `opendataloader_tagged` | OpenDataLoader schreibt die Tags selbst |
| `easyocr`, `paddleocr` | baseline, aber mit anderer Texterkennung (OCR) |
| `formulas` | baseline + Formelerkennung ohne KI |
| `fix_metadata`, `evaluate` | nur Metadaten reparieren bzw. nur prüfen |

### Aufbau einer Pipeline (Beispiel `baseline.yaml`)

```yaml
name: baseline
version: "1"
strategy: deterministic
description: >
  Kurzbeschreibung
steps:
  - {stage: parse,         adapter: pikepdf_parser}
  - {stage: text_recovery, adapter: paddleocr, when: needs_ocr, fallback: [tesseract_ocr, none], params: {dpi: 300, lang: deu+eng}}
  - {stage: layout,        adapter: pdfminer_grounded}
  - {stage: structure,     adapter: rule_based, params: {sections: true}}
  - {stage: enrich,        adapter: rule_semantics, params: {alt_text_fallback: caption}}
  - {stage: enrich,        adapter: navigation_links, optional: true}
  - {stage: write,         adapter: pikepdf_struct_writer, params: {mode: rebuild}}
  - {stage: write,         adapter: conformance_gate, params: {claim: evidence_gated}}
  - {stage: validate,      adapter: structural_checks}
  - {stage: validate,      adapter: verapdf, optional: true, params: {profile: auto}}
```

Jeder Schritt kann folgende Felder haben:

| Feld | Bedeutung |
|---|---|
| `stage` | Verarbeitungsschritt (siehe Abschnitt 5) |
| `adapter` | die Technologie für diesen Schritt |
| `params` | Einstellungen des Adapters |
| `when` | Bedingung: `always`, `needs_ocr`, `has_figures`, `has_tables`, `complex`, `tagged`, `untagged`, `maybe_formulas` |
| `optional: true` | fehlt die Technologie oder scheitert sie, läuft die Pipeline trotzdem weiter |
| `fallback: [a, b]` | Ersatz-Adapter derselben Stufe, der Reihe nach versucht |
| `timeout_s`, `cache` | Zeitlimit bzw. Zwischenspeicher für diesen Schritt |

### Eigene Pipeline anlegen

1. Eine vorhandene Datei kopieren: `cp src/pdfa11y/config/pipelines/baseline.yaml src/pdfa11y/config/pipelines/meine.yaml`
2. In der Kopie `name: meine` setzen und die gewünschten Zeilen ändern.
3. Prüfen: `uv run pdfa11y pipelines validate src/pdfa11y/config/pipelines/meine.yaml`
4. Laufen lassen: `uv run pdfa11y process datei.pdf -p meine -o out/test`. Statt des Namens geht auch der Pfad zur YAML-Datei.

Für Versuche kannst du eine Pipeline auch außerhalb des Projekts ablegen und mit `-p /pfad/zur/datei.yaml` aufrufen.

---

## 5. Technologien austauschen

Ein Austausch heißt: Du änderst in einer Pipeline den `adapter` eines Schritts, also eine Zeile. Die Schritte entsprechen deinen Verarbeitungsschritten aus der Masterarbeit.

| Masterarbeit | `stage` | verfügbare Adapter (Technologien) |
|---|---|---|
| PDF Parsing | `parse` | `pikepdf_parser` |
| (Texterkennung bei Scans) | `text_recovery` | `tesseract_ocr`, `easyocr`, `paddleocr`, `none` |
| Layout Extraction | `layout` | `pdfminer_grounded` |
| Document Structure Analysis | `structure` | `rule_based`, `existing_tags`, `llm_refine` (KI), `vlm_page_structure` (KI), `opendataloader`, `docling`, `doclayout_yolo`, `paddle_layout` |
| Semantic Tagging & Enrichment | `enrich` | `rule_semantics` (Sprache mit lingua, Titel), `formula_recognition`, `genai_alt_text` (KI), `navigation_links` |
| Structure Tree Construction | `write` | `pikepdf_struct_writer`, `opendataloader_tagged_pdf`, dazu `conformance_gate` (setzt die PDF/UA-Kennung) |
| Validation | `validate` | `structural_checks`, `verapdf`, `ground_truth` |

Alle Adapter mit ihrer Beschreibung zeigt `uv run pdfa11y capabilities`.

**Beispiel: Docling statt der regelbasierten Struktur**

```yaml
  - {stage: structure, adapter: docling}            # statt rule_based
```

**Beispiel: Tesseract statt PaddleOCR**

PaddleOCR ist der Standard, braucht aber rund 11 GB Arbeitsspeicher. Auf kleineren Rechnern kannst du direkt Tesseract nehmen:

```yaml
  - {stage: text_recovery, adapter: tesseract_ocr, when: needs_ocr, fallback: [none], params: {dpi: 300, lang: deu+eng}}
```

Für deutsche Texte braucht Tesseract das Sprachpaket `deu`. Fehlt es, läuft die Erkennung ohne diese Sprache weiter und meldet `ocr.language_missing`. Liegt das Paket in einem eigenen Ordner, setze `TESSDATA_PREFIX` auf diesen Ordner.

**Beispiel: Formeln mit KI und lokaler Gegenprüfung**

```yaml
  - {stage: enrich, adapter: formula_recognition, optional: true, params: {recognizer: vlm, cross_check: true}}
```

**Beispiel: Spracherkennung zurück auf das Stoppwort-Verfahren**

```yaml
  - {stage: enrich, adapter: rule_semantics, params: {lang_detector: stopwords}}
```

Häufige Einstellungen (`params`):

| Adapter | Einstellung | Werte |
|---|---|---|
| `formula_recognition` | `detector` | `pp_doclayout`, `structure` |
| | `recognizer` | `vlm`, `pp_formulanet` |
| | `speech` | `auto`, `vlm`, `rules` |
| | `cross_check`, `inline` | `true` / `false` |
| `rule_semantics` | `lang_detector` | `lingua`, `stopwords` |
| | `alt_text_fallback` | `caption` |
| OCR-Adapter | `lang` | z. B. `deu+eng` |
| | `dpi` | z. B. `300` |
| `pikepdf_struct_writer` | `mode` | `rebuild`, `preserve` |
| | `target` | `auto`, `pdfua1`, `pdfua2` |
| `verapdf` | `profile` | `auto`, `ua1`, `ua2` |
| `paddle_layout` | `model`, `conf` | Modell bzw. Konfidenzschwelle |

Die vollständigen Einstellungen stehen jeweils in der `...Params`-Klasse des Adapters im Code.

**KI-Modell wechseln:** Dafür änderst du keine Pipeline, sondern die Umgebungsvariablen `PDFA11Y_LLM_MODEL` und `PDFA11Y_VLM_MODEL`, für pdfeval `--model`. GPT und Gemini sind eingebaut (`PDFA11Y_VLM_PROVIDER=openai` bzw. `gemini`), werden aber vereinbarungsgemäß nicht genutzt.

---

## 6. Technologien vergleichen

**Mehrere Pipelines auf einem Dokument:**

```bash
uv run pdfa11y compare "Test Files/gesamtmitdb2518.pdf" --pipelines baseline,opendataloader,docling,paddle_layout -o out/vergleich
```

Das schreibt `comparison.csv` und `comparison.json`.

**Der Technologietest der Arbeit** liegt in `tests/Technology Testing/`:

- **`PROTOKOLL.md`:** das Testprotokoll mit den Regeln.
- **`scripts/`:** die Testskripte, zum Beispiel `bench_order.py` für die Lesereihenfolge und `bench_formula.py` für Formeln.
- **`results/*.json`:** die Rohdaten.
- **`results/findings.json`:** die Auswertungstexte.

Den PDF-Bericht erzeugst du neu mit:

```bash
"tests/Technology Testing/scripts/benchenv.sh" python "tests/Technology Testing/scripts/bench_report.py"
```

---

## 7. Ergebnisse nachvollziehen und korrigieren

```bash
uv run pdfa11y show <run-id>                         # Stufen, Entscheidungen, Artefakte eines Laufs
uv run pdfa11y inspect out/gpt_baseline/remediated.pdf   # Strukturbaum mit dem Text hinter jedem Tag
```

Die `run-id` steht in der ersten Ausgabezeile, zum Beispiel `run-0fac20a3e16c`.

**Von Hand korrigieren, ohne alles neu zu rechnen:**

1. `ir.json` des Laufs bearbeiten, zum Beispiel eine Rolle oder einen Alternativtext ändern. Hilfe dazu gibt `uv run pdfa11y ir --help`.
2. Ab einer Stufe neu laufen lassen:

```bash
uv run pdfa11y rerun <run-id> --from-stage enrich --ir bearbeitet.json -o out/korrigiert
```

In `ir.json` sind `needs_review: true` und die `issues` die Stellen, die du prüfen solltest. Dazu gehören zum Beispiel:

- Formeln, bei denen KI und PaddleOCR sich widersprechen;
- Alternativtexte mit geringer Konfidenz.

---

## 8. Viele Dateien verarbeiten

**Variante A: `batch`.** Das ist ein einziger Befehl. Ordner werden rekursiv nach `*.pdf` durchsucht, und mehrere Dateien laufen parallel.

```bash
uv run pdfa11y batch "Test Files/" -p baseline --concurrency 2
uv run pdfa11y batch "Test Files/GPT.pdf" "Test Files/gesamtmitdb2518.pdf" -p hybrid
```

`batch` hat **keine** Option `-o`. Die Ergebnisse landen pro Lauf in `var/storage/runs/<run-id>/`, und die Run-IDs stehen in der Ausgabe. Am Ende zeigt der Befehl eine Übersicht: Status, Anzahl erfüllter und nicht erfüllter Anforderungen, veraPDF-Fehler und Zeit.

**Variante B: Schleife mit eigenem Ausgabeordner pro Datei.** Das ist übersichtlicher, wenn du die Ergebnisse direkt weiterverwenden willst.

```bash
mkdir -p out/batch
for f in "Test Files"/*.pdf; do
  n=$(basename "$f" .pdf)
  uv run pdfa11y process "$f" -p baseline -o "out/batch/$n" --no-cache < /dev/null > "out/batch/$n.log" 2>&1
  echo "$n rc=$?"
done
```

**Viele Dateien nur bewerten:**

```bash
cd pdfeval
uv run pdfeval batch "../Test Files/" -o ../out/eval_batch   # ohne --provider: nur technischer Teil
cd ..
```

Das schreibt pro Datei einen Bericht und zusätzlich `batch.csv` mit allen Scores.

Für die REST-Schnittstelle: `uv run pdfa11y serve`. Die Hilfe zu jedem Befehl zeigt `--help`.

---

## 9. Neue Technologie selbst einbauen (Kurzfassung)

1. **Adapter-Klasse schreiben:** Lege sie im passenden Ordner unter `src/pdfa11y/adapters/<schritt>/` an. Sie erbt von `StageAdapter` und braucht:
   - `name`, `stage`, `description` und eine `Params`-Klasse;
   - eine Methode `run(ir, ctx, params)`, die ein `StageResult` zurückgibt.

   Vorlagen:
   - für externe Layout-Werkzeuge `adapters/structure/external.py`;
   - für Formeln `adapters/enrich/formulas.py`.
2. **Schwere Werkzeuge in eigener Umgebung:** Werkzeuge mit PyTorch oder Paddle bekommen ein Runner-Skript in `adapters/external/`. Dieses Skript wird mit `_run_isolated(...)` aufgerufen und gibt JSON zurück.
3. **Registrieren:** Trage den Adapter in `src/pdfa11y/pipeline/registry.py` ein (Import und Liste in `_load_builtin`).
4. **Verfügbarkeit melden:** Wenn das Werkzeug installiert sein muss, ergänze `infrastructure/capabilities.py` und setze `requires = ("name",)` im Adapter.
5. **Pipeline und Test:** Lege eine Pipeline-YAML an und schreibe einen Test in `tests/`. Ausführen mit `uv run pytest -q`, für pdfeval mit `cd pdfeval && uv run pytest -q`.
6. **Entscheidung festhalten:** Begründung und Messwerte gehören in `docs/design-decisions.md`.

---

## 10. Wichtige Regeln

- **uniGPT-Schlüssel:** steht nur in `.env` und wird nie committet.
- **Inhalte an uniGPT:** dürfen nur mit Einwilligung für die jeweiligen Dokumente übertragen werden. Für `Test Files` liegt sie vor. Setze immer einen Kostendeckel (`PDFA11Y_MAX_CREDITS`, `PDFEVAL_MAX_CREDITS`).
- **veraPDF-konform heißt nicht gut strukturiert:** Ein Werkzeug kann konform sein, gerade weil es Listen oder Abbildungen übersieht. Die strukturelle Qualität zeigen erst pdfeval und ein Blick auf die Rollen.
- **Originale bleiben unverändert:** Die Quelldatei wird nie verändert, alle Ergebnisse landen im Ausgabeordner.

---

## 11. REST-API mit API-Schlüsseln

```bash
uv run pdfa11y keys create --name "Mein Test" --runs-per-day 20 --max-pages 50   # zeigt den Schlüssel EINMAL
uv run pdfa11y keys create --name "Ich (Admin)" --admin
uv run pdfa11y keys list
uv run pdfa11y keys revoke key-xxxxxxxxxxxx
uv run pdfa11y serve                       # API auf http://127.0.0.1:8000, Doku unter /docs
```

Aufruf mit Schlüssel:

```bash
curl -H "X-API-Key: pa11y_..." -F file=@datei.pdf -F pipeline=baseline http://127.0.0.1:8000/jobs/remediate
curl -H "X-API-Key: pa11y_..." http://127.0.0.1:8000/runs/<run-id>
curl -H "X-API-Key: pa11y_..." -o ergebnis.pdf http://127.0.0.1:8000/runs/<run-id>/artifacts/output_pdf
```

Normale Schlüssel (ohne `--admin`) unterliegen diesen Beschränkungen:

- Sie sehen nur ihre eigenen Dokumente, Jobs und Läufe. Fremde Läufe beantwortet die API mit 404.
- Erlaubt sind nur die Pipelines `auto`, `baseline`, `preserve`, `fix_metadata` und `evaluate`; andere lassen sich mit `--pipelines` freigeben.
- KI ist gesperrt, solange der Schlüssel nicht mit `--allow-ai` erstellt wurde. Auch `auto` läuft dann ohne KI.
- Es gelten Grenzen für Läufe pro 24 h, Seiten pro Dokument und Anfragen pro Minute.

Gespeichert wird nur der Hash eines Schlüssels. Ein verlorener Schlüssel lässt sich nicht wiederherstellen, sondern nur widerrufen und neu erzeugen.

Lokal ohne Schlüssel geht es mit `PDFA11Y_API_AUTH=off`. Auf einem Server, der aus dem Internet erreichbar ist, darfst du das **nie** setzen.
