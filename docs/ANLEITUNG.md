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
- **Bewertung:** Nach jedem Lauf startet pdfa11y den deterministischen Teil von pdfeval (ohne KI) und zeigt den Wert T. Der Bericht liegt im Lauf als `pdfeval_report` (JSON und HTML), mit `-o` als `pdfeval_report.json` und `.html`. Abschalten: `PDFA11Y_PDFEVAL=off`. Die semantische KI-Bewertung bleibt ein eigener Aufruf von pdfeval (Abschnitt 6).

Im Ausgabeordner liegen diese Dateien:

| Datei | Inhalt |
|---|---|
| `remediated.pdf` | das barrierefreie Ergebnis |
| `ir.json` | die Zwischenrepräsentation mit allen Elementen, Rollen, Entscheidungen und Problemen |
| `verapdf_report.json` | die PDF/UA-Prüfung |
| `evaluation_report.json` | die strukturellen Prüfungen |
| `manifest.json` | was gelaufen ist: Versionen, Zeiten, KI-Kosten |
| `write_mapping.json` | welches IR-Element zu welchem PDF-Tag wurde |

Die Ausgabe im Terminal fasst das Ergebnis in verständlicher Form zusammen, zum Beispiel:

```
Datei:        gesamtmitdb2518.pdf
Ergebnis:     fertig, mit Hinweisen – überarbeitete Fassung erstellt (14 s)
              Hinweis: 103 Textstücke ohne Zuordnung zu einem Element wurden als Artefakt markiert und werden nicht vorgelesen
PDF/UA:       PDF/UA-1 nicht erfüllt – 1 Regel verletzt (die PDF/UA-Kennzeichnung wird erst gesetzt, wenn keine Regel mehr verletzt ist)
              · Abbildung ohne Alternativtext (Regel 7.3)
              (veraPDF prüft nur maschinell prüfbare Regeln, z. B. nicht die Qualität von Alt-Texten)
Bewertung:    nicht ausgeführt – abgeschaltet (PDFA11Y_PDFEVAL=off)
Verfahren:    baseline (regelbasiert, ohne KI) – vom Aufruf vorgegeben
Ausgabe:      out/gesamtmitdb2518/gesamtmitdb2518.pdf
Details:      --details beim Aufruf oder: pdfa11y show run-8c01a22d49de
```

- **Ergebnis:** `fertig`, `fertig, mit Hinweisen` (einzelne Schritte nur teilweise; der Hinweis sagt, was), `fehlgeschlagen`
  oder `nicht möglich` (mit Grund).
- **PDF/UA:** das veraPDF-Ergebnis mit den verletzten Regeln in Klartext.
- **Bewertung:** das Ergebnis von pdfeval (nach jedem Lauf, wenn nicht abgeschaltet; nur der technische Teil ohne KI).
- **`--details`:** die bisherige technische Ausgabe: jede Stufe mit Status und Dauer, interne Prüfergebnisse,
  KI-Nutzung. `process`, `fix`, `evaluate` und `batch` kennen die Option; `--json` gibt wie bisher alles maschinenlesbar aus.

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

- **Ergebnis:** `<name>.report.json` und `<name>.report.html`. Den HTML-Bericht öffnest du im Browser. Im Terminal stehen das
  Ergebnis in Worten (z. B. „Basisanforderungen nicht erfüllt“ mit Erklärung), Q, T und S, die Integrität und die Befunde
  nach Belegklasse: **Fehler** (feste Prüfregeln), **KI-Hinweise** (mögliche Mängel laut KI-Urteil), **Offen** (nicht
  entscheidbar). `--details` zeigt zusätzlich Coverage, Item-Statistik und Hinweise der Score-Berechnung.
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
| `hybrid` | baseline + KI: Strukturverbesserung, Formeln mit KI, Alternativtexte |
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

Standard-OCR ist RapidOCR (D47); PaddleOCR und Tesseract springen ein, wenn es fehlt. Mit `PDFA11Y_OCR_ENGINE=paddleocr` (oder `tesseract_ocr`, `easyocr`) in der `.env` steht auf diesem Rechner eine andere Engine an erster Stelle.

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
| | `cross_check`, `inline`, `skip_arrow_only` | `true` / `false` (`hybrid`: `cross_check: false` seit D50) |
| | `photo_white_min` | Anteil weißer Fläche, ab dem eine Abbildung als mögliches Formelbild gilt (Standard `0.5`; `0` = jede Abbildung) |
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

Die `run-id` steht in der Zeile „Details“ der Ausgabe, zum Beispiel `run-0fac20a3e16c`; bei `batch` mit `--details`.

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

`batch` hat **keine** Option `-o`. Die reparierten PDFs werden unter ihrem Dateinamen nach `out/batch_<Datum>_<Uhrzeit>/` kopiert (Ordner über `PDFA11Y_AUTO_OUT`, `off` schaltet das ab). Alle übrigen Ergebnisse eines Laufs liegen in `var/storage/runs/<run-id>/`, und die Run-IDs stehen in der Ausgabe. Am Ende zeigt der Befehl eine Tabelle: je Datei Ergebnis in Worten, PDF/UA-Ergebnis (veraPDF), gewähltes Verfahren und Dauer; mit `--details` die bisherige technische Tabelle mit Run-IDs.

Während des Laufs meldet `batch` im Terminal (auf stderr, `--json` bleibt sauber), welche Datei startet und welche fertig ist, zum Beispiel:

```
[Start 2/14] lehrreich_deutsch_web.pdf
[fertig 3/14] GPT.pdf: fertig, mit Hinweisen, 3:42 min
  … 3/14 fertig nach 4:10 min; in Arbeit: lehrreich_deutsch_web.pdf (seit 3:05, zuletzt fertig: llm_refine)
[14/14 fertig nach 13:02 min]
```

Die Zeile mit „…“ erscheint jede Minute und nennt für jede laufende Datei die zuletzt fertige Stufe. Läuft gleichzeitig `pdfa11y serve` mit eingebautem Worker, kann dieser Läufe aus derselben Warteschlange übernehmen; `batch` wartet dann, bis auch diese fertig sind.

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
curl -H "X-API-Key: pa11y_..." http://127.0.0.1:8000/runs/<run-id>                 # kurzer Status
curl -H "X-API-Key: pa11y_..." "http://127.0.0.1:8000/runs/<run-id>?details=true"    # alle Details
curl -H "X-API-Key: pa11y_..." -o ergebnis.pdf http://127.0.0.1:8000/runs/<run-id>/artifacts/output_pdf
```

Der Status zeigt seit 2026-11-18 nur das Wichtigste: `status`, Pipeline und Route, Dauer, ob veraPDF-konform, einen Fehler, unvollständige Schritte (bei `partial`) und den Download-Pfad des PDFs. Stufen, Entscheidungen und Metriken gibt es mit `?details=true`.

**Auf der Uni-VM** (nur aus dem Uni-Netz oder über das Uni-VPN; internes Zertifikat, daher `-k`; Schlüssel anlegen siehe `deploy/server/README.md`):

```bash
U=https://2001-4cf0-8-8010--3af.sslip.io
curl -k -H "X-API-Key: $KEY" -F file=@"/voller/Pfad/datei.pdf" -F pipeline=auto $U/jobs/remediate      # ein PDF
curl -k -H "X-API-Key: $KEY" -F files=@a.pdf -F files=@b.pdf -F pipeline=auto $U/jobs/batch           # mehrere PDFs
curl -k -H "X-API-Key: $KEY" $U/jobs/<job-id>/comparison                                              # Übersicht
curl -fk -H "X-API-Key: $KEY" -o ergebnis.pdf $U/runs/<run-id>/artifacts/output_pdf                   # erst wenn fertig
```

- Das Feld heißt bei einem PDF `file`, beim Batch `files`. `curl: (26)` heißt, dass curl die lokale Datei nicht findet (Pfad prüfen).
- Das PDF gibt es erst, wenn der Lauf `succeeded` oder `partial` ist. Ohne `-f` speichert curl sonst die Fehlermeldung `{"detail":"artifact not available"}` als Datei.
- Die VM verarbeitet einen Lauf nach dem anderen; GPT.pdf mit `auto` dauert dort etwa 5 Minuten. `auto` nutzt KI, außer der Schlüssel wurde mit `--no-ai` erstellt.

Normale Schlüssel (ohne `--admin`) unterliegen diesen Beschränkungen:

- Sie sehen nur ihre eigenen Dokumente, Jobs und Läufe. Fremde Läufe beantwortet die API mit 404.
- Erlaubt sind nur die Pipelines `auto`, `baseline`, `hybrid`, `preserve`, `fix_metadata` und `evaluate`; andere lassen sich mit `--pipelines` freigeben.
- KI ist seit 2026-11-19 standardmäßig erlaubt (D49). Ein Schlüssel, der mit `--no-ai` erstellt wurde, bekommt keine KI; `hybrid` wird dann abgelehnt und `auto` läuft ohne KI.
- Es gelten Grenzen für Läufe pro 24 h, Seiten pro Dokument und Anfragen pro Minute.

Gespeichert wird nur der Hash eines Schlüssels. Ein verlorener Schlüssel lässt sich nicht wiederherstellen, sondern nur widerrufen und neu erzeugen.

Lokal ohne Schlüssel geht es mit `PDFA11Y_API_AUTH=off`. Auf einem Server, der aus dem Internet erreichbar ist, darfst du das **nie** setzen.

---

## 12. Zwei Wege zur API: Uni-Server oder lokal im Docker-Container

| | Weg A: Uni-Server | Weg B: lokal im Container |
|---|---|---|
| Adresse | `https://2001-4cf0-8-8010--3af.sslip.io` (nur Uni-Netz/VPN, `curl -k`) | `http://127.0.0.1:8000` |
| Schlüssel | nötig (`X-API-Key`, siehe Abschnitt 11 und `deploy/server/README.md`) | nicht nötig (`PDFA11Y_API_AUTH=off`, Port nur auf dem eigenen Rechner) |
| KI | uniGPT über den Server (Standard für jeden Schlüssel, außer `--no-ai`) | aus; nur mit eigenem Schlüssel in `.env` |
| Rechenleistung | VM der Uni, ein Lauf nach dem anderen | eigener Rechner |

Die API-Aufrufe (`/jobs/remediate`, `/jobs/batch`, `/runs/<run-id>`, `/runs/<run-id>/artifacts/output_pdf`) sind in beiden Wegen gleich. Nur Adresse und Schlüssel unterscheiden sich.

### Weg B: der Container

Das Image (`Dockerfile`, D41) baut dieselbe Ubuntu-Umgebung wie auf der Uni-VM: Ubuntu 24.04, Python 3.12, Java 21, veraPDF 1.30.3 (Signatur geprüft), Tesseract 5 mit Deutsch und Englisch, uv 0.13.7 und `libgl1` für PaddleOCR. Die Python-Pakete liegen in eigenen virtuellen Umgebungen (`.venv` für pdfa11y, `pdfeval/.venv`), gebaut aus den Lock-Dateien. So arbeiten alle mit denselben Versionen, egal ob Windows, macOS oder Linux.

**Voraussetzungen:**

| System | Einrichtung |
|---|---|
| Windows | WSL 2 mit Ubuntu: `wsl --install -d Ubuntu-24.04` in PowerShell, danach neu starten. Dann Docker Desktop mit WSL-2-Backend und unter *Settings → Resources → WSL integration* Ubuntu einschalten, oder Docker Engine direkt in Ubuntu installieren. Alle Befehle unten in der **Ubuntu-Shell** ausführen und das Projekt im Linux-Dateisystem ablegen (`~/…`, nicht `/mnt/c/…`), sonst ist es langsam. |
| macOS | Docker Desktop |
| Linux | Docker Engine mit dem Compose-Plugin |

Für PaddleOCR (gescannte Seiten, Formeln) braucht ein Lauf bis etwa 13 GB Arbeitsspeicher. In Docker Desktop daher unter *Settings → Resources* mindestens 16 GB zuweisen.

**Starten:**

```bash
git clone <Repository> && cd <Projektordner>
docker compose up --build -d          # erster Bau dauert einige Minuten
curl http://127.0.0.1:8000/health     # {"status":"ok",...}
```

**Einen Lauf starten** (wie auf dem Uni-Server, nur ohne Schlüssel und ohne `-k`):

```bash
U=http://127.0.0.1:8000
curl -F file=@"/voller/Pfad/datei.pdf" -F pipeline=auto $U/jobs/remediate
curl $U/runs/<run-id>
curl -f -o ergebnis.pdf $U/runs/<run-id>/artifacts/output_pdf
```

Die Dokumentation aller Endpunkte steht im Browser unter `http://127.0.0.1:8000/docs`.

**Die CLI im Container** (zum Beispiel ein Batch über einen Ordner):

```bash
mkdir -p work/in && chmod 777 work && cp "Test Files/GPT.pdf" work/in/
docker compose run --rm -e PDFA11Y_AUTO_OUT=/work/out api pdfa11y batch /work/in -p auto
ls work/out/batch_*                   # die reparierten PDFs
```

**Weitere Befehle:** `docker compose logs -f` (Protokoll), `docker compose down` (stoppen; Daten bleiben im Volume `pdfa11y-data`), `docker compose up --build -d` nach einem Code-Update.

**KI im Container:** Standardmäßig sendet der Container nichts an KI-Dienste. `auto` läuft dann ohne KI, also baseline oder preserve. Für uniGPT trägst du in `.env` deinen eigenen Schlüssel ein (`UNIGPT_API_KEY=…`, `PDFA11Y_LLM_PROVIDER=unigpt`, `PDFA11Y_VLM_PROVIDER=unigpt`, Modelle wie in `.env.example`) und setzt `PDFA11Y_ALLOW_EXTERNAL_AI=true`. Das geht nur für Dokumente, deren Inhalt an uniGPT gehen darf. `docker compose` liest `.env` beim Start; ins Image kommt sie nie.

**Erster Einsatz von PaddleOCR:** Die Modelle (einige GB) werden beim ersten gescannten Dokument heruntergeladen und im Volume gespeichert.

**Mac mit Apple-Chip (M1–M4):** Der Container läuft als x86 (`platform: linux/amd64`), weil es PaddlePaddle für Linux auf ARM nicht gibt. Docker emuliert das. Das funktioniert, ist aber langsamer: GPT.pdf mit `auto` brauchte im Container etwa 8 Minuten (419 s Verarbeitung + 56 s pdfeval), nativ etwa 4 Minuten (222 s + etwa 21 s). Langsamer sind nur PaddleOCR und die Formelerkennung; die KI-Schritte dauern gleich lang. Der erste Lauf dauert etwa eine Minute länger, weil die Paddle-Modelle einmal heruntergeladen werden. Auf Windows- und Linux-PCs läuft der Container ohne Emulation.

**Docker Desktop beim ersten Start:** Die Lizenzvereinbarung bestätigen. Liegt `docker` danach nicht im Pfad, hilft `export PATH=/Applications/Docker.app/Contents/Resources/bin:$PATH` (macOS).

**Status:** Gebaut und getestet am 2026-11-14 auf macOS mit Docker Desktop. GPT.pdf mit `auto` liefert dort dieselben Ergebnisse wie lokal und auf der Uni-VM (D41). Windows mit WSL ist noch nicht getestet.
