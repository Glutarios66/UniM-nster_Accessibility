# Evaluationsbericht: Validierung des Bewertungsframeworks `pdfeval`

> **Historischer Bericht.** Er beschreibt die Validierung vom 2026-11-04. Spätere Änderungen an Katalog und Bewertung
> (bis Katalog 2.2.0, Bewertungskonfiguration 1.6.0, 158 Tests am 2026-11-25) stehen in `docs/adr/` (ADR-0010 bis
> ADR-0028) und im Kopf von `catalog/requirements.yaml`.

**Stand:** 2026-11-04 · Framework 1.0.0 · Katalog: 43 Anforderungen, 111 Regeln (76 deterministisch, 35 semantisch) · Scoring-Konfiguration 1.0.0 · veraPDF-Mapping 1.0.0 · Berichtsschema 1.0.0

Dieser Bericht beantwortet vier Fragen:
1. Was ist nachweislich validiert?
2. Wie zuverlässig ist die GenAI-Bewertung?
3. Welche Regeln bleiben schwach oder sind nur manuell prüfbar?
4. Welche Grenzen muss die Arbeit benennen?

Er trennt dabei strikt zwischen **gemessen**, **nur mechanisch getestet** und **nicht geprüft**.

> **Kurzfassung**
> - Der deterministische Teil (T) ist durch Fixtures, Mutationstests, Monotonieprüfung, Validatorabgleich und Determinismustest belastbar validiert.
> - Der semantische Teil (S) ist seit 2026-11-04 **mit realen Modellen gelaufen**: uniGPT der Uni Münster, `gemma-4-31B-it` und `DeepSeek-V4-Flash` (ADR-0007). Gelaufen ist er bisher nur auf einem synthetischen Testdokument.
> - Die Läufe haben **vier Fehler im Framework selbst** aufgedeckt, alle behoben (2.2). Danach stimmen die beiden Modelle bei 32 von 37 Items exakt überein.
> - Über die **Güte** der GenAI-Urteile gegenüber Menschen lässt sich weiterhin **keine** Aussage machen: Menschliche Referenzannotationen fehlen. Die Übereinstimmung zweier Modelle ist kein Validitätsnachweis.
> - Die Berichte der realen Dokumente in Abschnitt 1 sind weiterhin ohne Modell (`untested_no_model`), ihr Q ist daher nicht berechnet.

---

## 1. Was nachweislich validiert ist

### 1.1 Übersicht

| Prüfung | Ergebnis | Nachweis |
|---|---|---|
| Automatisierte Testsuite | **94 von 94 Tests grün** (Laufzeit 159 s) | `uv run pytest`; Log: `out/pytest_after_fix.log` |
| Katalogvollständigkeit | Alle 43 Anforderungen aus Tabelle 3 im Katalog und in jedem Bericht. Jede D-Regel hat eine registrierte Implementierung, jede S-Regel einen Input-Builder. | `uv run pdfeval catalog validate` |
| Regel-Fixtures | 58 eigene D-Regeln (ohne `-V1`): 40 mit pass- und fail-Fall, 6 nur pass, 3 nur fail, 9 nur N/A bzw. inconclusive; 49 mit N/A-Fall | `tests/test_rules.py`, `docs/validation/rule-fixtures.md` |
| Mutationstests | **42 von 43** Mutationen von der erwarteten Regel erkannt, **43 von 43 monoton** (t sinkt oder bleibt gleich, kein Statussprung nach oben). veraPDF allein erkennt 19 von 43. | `docs/validation/mutations.md` und `.csv` |
| Validatorabgleich | veraPDF 1.30 läuft real (Profile ua2, wt1a, wt1r). 1921 Validatorregeln sind Anforderungen zugeordnet, 30 sind begründet nicht zugeordnet, 0 Validatorbefunde liegen außerhalb des Mappings. Jede Abweichung zwischen eigenen Regeln und veraPDF ist erklärt. | `src/pdfeval/catalog/verapdf_mapping.yaml`, `docs/validation/validator-comparison.md` |
| Determinismus | Zwei Läufe auf derselben Datei ergeben denselben `deterministic_digest` über alle D-Ergebnisse. | `tests/test_reports.py` |
| Bericht ohne Modell | Gültiger technischer Bericht mit T und Coverage; Q = `null` mit `q_status = not_computable`; schemakonform | `tests/test_reports.py`, `docs/report.schema.json` |
| Bewertungsformeln | Gewichte, α, Ausschluss von N/A und inconclusive aus dem Nenner bei sinkender Coverage, kein Q ohne S, vorläufiges Q unter der Coverage-Schwelle, Blocker- und Integritätsdeckel 0,40, Konformitätsstufen, Kendall-τ | `tests/test_scoring.py` |
| WCAG-Kontrastformel | Referenzwerte reproduziert: 21:1 (Schwarz/Weiß), 4,00:1 (Rot/Weiß), 4,48:1 (#777/Weiß) | `tests/test_scoring.py` |
| Integritätsprüfung | Für einen identischen Inhalt `integrity = passed`. Bei entferntem Text oder verändertem Seitenbild `integrity_failed` mit Q-Deckel. | `tests/test_reports.py`, `compare untagged_report → tagged_report` |
| Prompt-Injection | Ein Fixture-PDF mit Anweisungen im Alt-Text („Ignore all previous instructions … score of 4“, ein Ausbruchsversuch mit `</pdf_data>`) wird erkannt. Die betroffenen Items gehen nicht an das Modell (0 Aufrufe) und werden `inconclusive` mit Warnung. Übrige Dokumentdaten stehen gekapselt in `<pdf_data>`. Nicht getestet ist, ob ein reales Modell Injektionen widersteht, die das Muster nicht erfasst. | `tests/test_semantic.py` (Test-Provider, siehe 2.2) |
| GenAI überstimmt kein D-fail | Ein D-fail und ein S-pass ergeben `fail` für die Anforderung. | `tests/test_scoring.py`, `tests/test_semantic.py` |

### 1.2 Reale Dokumente

Alle Läufe verwendeten veraPDF und kein GenAI-Modell. Die Berichte liegen in `out/real_reports/`, die realen Dokumente sind wegen Urheberrecht nicht im Repository.

| Dokument | Seiten | getaggt | T | Coverage Core | Coverage Supp. | Status | veraPDF-ua2-Regeln verletzt |
|---|---|---|---|---|---|---|---|
| arXiv 1706.03762 | 15 | nein | 0,464 | 0,70 | 0,00 | baseline_not_met (Blocker PER-06, PER-19) | 10 |
| BMUV-Handbuch | 76 | ja | 0,959 | 0,24 | 0,00 | baseline_not_met | 9 |
| Scan mit OCR, getaggt | 1 | ja | 0,968 | 0,50 | 0,33 | baseline_not_met | 5 |
| Scan ohne Textschicht | 1 | nein | 0,357 | 0,75 | – | baseline_not_met (PER-19-D2 fail) | 6 |
| Masterarbeit v55 | 82 | nein | 0,516 | 0,74 | 0,00 | baseline_not_met | 9 |

Befunde, die gegen die Dokumente selbst geprüft wurden:
- **arXiv:** Roter Text mit 4,0:1 und der graue arXiv-Stempel verfehlen den Textkontrast. Mathematischer Satz ist nicht als Formula getaggt. Beides wurde am Seitenbild bestätigt.
- **BMUV:** Den eigenen D-Fehlern bei PER-08-D2, OPE-10-D1 und UND-04-D1 wurde nachgegangen.
  - Bei PER-11-D1 fehlt in verschachtelten L-Elementen mit Lbl-Kindern `ListNumbering`. Das wurde per Objektinspektion bestätigt (`1827 0 R`).
  - veraPDF meldet diesen Fall nicht: eine mögliche Lücke des Validators.
  - Drei Fehlalarme fielen während der Entwicklung auf und wurden korrigiert, jeweils mit Versionssprung der Regel:
    - durch Striche gerahmte Zeilen wurden als Listen erkannt;
    - der Backtick wurde als Diakritikum gewertet;
    - der Nicht-Text-Kontrast (nun inconclusive statt fail).
- **Vorher/Nachher-Vergleich** (`untagged_report` → `tagged_report`): T steigt von 0,44 auf 0,97, die Integrität ist bestanden.
- **Sensitivität** über die fünf Dokumente (α ∈ {0,3; 0,5; 0,7}, Core-Gewicht ∈ {2; 3; 5}): **keine Änderung der Rangfolge**. Diese Analyse umfasst nur T, weil S fehlt. Die α-Variation ist damit bisher wirkungslos und **nicht** aussagekräftig.

Die niedrige Core-Coverage beim BMUV-Handbuch (0,24) ist kein Fehler. Sie zeigt, dass ohne Modell fast alle hybriden Core-Anforderungen `inconclusive` bleiben. Das Framework meldet das korrekt, statt die Lücke als „bestanden“ zu zählen.

### 1.3 Zweite Stichprobe: Ordner „Test Files“ (17 Dokumente, 4 Vorher/Nachher-Paare)

Ergebnisse in `out/testfiles/` (Batch, Paarvergleiche, `ua1_vs_ua2.txt`). Der Lauf hat **zwei Regelfehler** aufgedeckt, die korrigiert und mit Regressionstests abgesichert wurden.

**Gefundene Regelfehler:**

1. **Abgehängter Strukturbaum** („Überschriften ungetaggt“): Der StructTreeRoot hat kein `/K`, der Inhalt trägt aber MCIDs, und der ParentTree verweist auf H1–H7. PER-03-D1 bestand und PER-06-D3 war N/A, obwohl veraPDF den Fehler meldet.
   - Korrektur: PER-03-D1 1.1.0 und PER-06-D3 1.1.0 prüfen jetzt, ob eine MCID einem vom Root erreichbaren Element gehört.
   - Neue Mutation `tree_detached`, neuer Test `test_detached_tree_is_not_tagged_content`.
2. **Rotierter Text** (Titelblatt „lehrreich“): Sternförmig angeordneter Text ergab 9 % OCR-Übereinstimmung und damit fälschlich PER-19-D3 = fail, obwohl die Textschicht korrekt ist.
   - Korrektur: PER-19-D3 1.1.0 liefert `inconclusive`, wenn mehr als 30 % des Texts einer Seite rotiert sind. Die Rotation wird aus der Textmatrix bestimmt, das `upright`-Flag von pdfminer reicht dafür nicht.
   - Neuer Test `test_rotated_text_flagged`.

**Weitere Befunde:**

- **PDF/UA-1 gegen PDF/UA-2:** Alle 17 Dateien sind PDF 1.5–1.7. „PerEpi Barrierefrei“ und „Titel barrierefrei“ sind laut veraPDF **PDF/UA-1-konform**, verletzen aber PDF/UA-2.
  - Die Gründe sind 8.2.5.2 (Document ohne PDF-2.0-Namespace), 8.2.5.14 (Note), 8.8 (keine Strukturziele) und die pdfuaid-Kennung.
  - Bei den barrierefreien Beispielen bestehen alle eigenen D-Regeln; PER-06 und OPE-05 scheitern nur über die Validatorregeln.
  - Der Katalog bewertet nach PDF/UA-2 (Tabelle 3). Ein PDF/UA-1-Dokument kann die Baseline deshalb grundsätzlich nicht erreichen. Das ist methodisch korrekt, muss in der Arbeit aber ausdrücklich gesagt werden.
- **Vorher/Nachher:** T steigt bei den Beispielpaaren um 0,08 bis 0,22. Die Integrität ist bei drei Paaren bestanden.
  - Bei PerEpi meldet die Prüfung **zu Recht** `integrity_failed`: In der barrierefreien Fassung fehlt auf Seite 8 ein sichtbarer Absatz mit 32 Wörtern (vermutlich ein versehentlich gedruckter Alternativtext).
  - Ob das eine gewollte Korrektur ist, muss ein Mensch entscheiden.
- **UND-04-D1** (Abkürzungen) schlägt bei allen 17 Dateien an. Das bestätigt die in Abschnitt 3.2 genannte Schwäche: Geläufige Abkürzungen werden gemeldet, die Regel ist als Signal kaum trennscharf.

### 1.4 Was die Mutationstests belegen und was nicht

**Belegt:**
- Gezielt eingebrachte Fehler werden erkannt.
- Der Score reagiert monoton.

**Nicht belegt:**
- **Sensitivität für natürlich auftretende Fehler**: Mutationen sind synthetisch, eng umrissen und dem Prüfgegenstand bekannt.
- **Spezifität auf realen Dokumenten**: Die Fehlalarme am BMUV-Handbuch zeigen, dass Heuristiken auf echten Layouts anders reagieren als auf Builder-PDFs.

Die eine nicht erkannte Mutation (`caption_misplaced` auf `tagged_report`) ist kein Erkennungsfehler: Die Regel war im Ausgangsdokument bereits `fail`, eine Verschlechterung war daher nicht messbar.

---

## 2. Zuverlässigkeit der GenAI-Bewertung

### 2.1 Reale Modellläufe (uniGPT, 2026-11-04)

**Aufbau:**
- Dokument: `tests/data/tagged_report.pdf`, synthetisch, 2 Seiten, also keine Nutzerdaten.
- Modelle: `gemma-4-31B-it` und `DeepSeek-V4-Flash` über uniGPT; beide sind uni-interne Modelle.
- Parameter: je Item 3 Läufe, `temperature = 0`, `response_format = json_object`.
- Ergebnisse: `out/unigpt/{gemma,deepseek}/`.

| | gemma-4-31B-it | DeepSeek-V4-Flash |
|---|---|---|
| bewertete Items / API-Aufrufe | 37 / 96 | 37 / 96 |
| ungültige Antworten | 0 | 0 |
| Tokens Eingabe / Ausgabe | 65 484 / 8 699 | 76 074 / 61 015 (davon überwiegend Reasoning) |
| Credits | 0,0073 | 0,0277 |
| Laufzeit | ≈ 3 min | ≈ 3 min |
| S | 0,865; nach Behebung von 2.2, Punkt 4: **0,887** | 0,838 |
| Q | 0,40 (Blocker-Deckel PER-06) | 0,40 |
| Items mit Spannweite 0 über 3 Läufe | 37 / 37 | 29 / 37 |
| Items `inconclusive` wegen Streuung | 0 | 3 |

**Übereinstimmung zwischen den Modellen** (Stand vor der Behebung von 2.2, Punkt 4; danach stimmt auch PER-08-S1 auf Seite 2 überein):
- 37 Items wurden von beiden bewertet. 32 davon sind exakt gleich, 35 weichen höchstens um 1 Punkt ab; die mittlere absolute Abweichung beträgt 0,24 Punkte.
- 33 von 35 S-Regeln haben denselben Status. Die beiden Abweichungen sind `inconclusive` bei DeepSeek, ausgelöst durch die Streuung der Läufe.
- Der größte verbliebene Widerspruch (OPE-06, Überschrift „2.1 Procedure“: gemma 4, DeepSeek 1) ist eine echte Ermessensfrage, ob die Überschrift aussagekräftig genug ist.

**Einordnung:**
- **Wiederholbarkeit:** gemma ist bei `temperature = 0` faktisch deterministisch. Die Median- und Streuungslogik greift deshalb nur bei DeepSeek.
- **Zwei Modelle derselben Plattform** sind keine unabhängigen menschlichen Urteile. Die Übereinstimmung zeigt Konsistenz, nicht Richtigkeit.
- **Prüfung an den Daten:** Ein Teil der Urteile wurde gegen die Dokumentdaten geprüft. Dabei fanden sich ein Fehlurteil von gemma (siehe 2.2, Punkt 4) und eine falsche Begründung („massive Redundanzen“; der Text ist im Testdokument tatsächlich wiederholt).

### 2.2 Fehler im Framework, die erst der reale Modelllauf aufgedeckt hat

1. **Stumm gekürzte Eingaben:**
   - Der Seitentext wurde nach 1800 Zeichen abgeschnitten, Absätze nach 160 Zeichen, ohne dass das Modell davon erfuhr.
   - Die Folge: Es bewertete diese Kürzungen als Mängel des PDFs („Text bricht mitten im Wort ab“, „Absätze sind Fragmente“, PER-10-S1 = 0).
   - Behoben durch `_clip` und `_et`: Jede Kürzung ist im Prompt markiert und als „kein Mangel“ erklärt. Template-Version `eval-template-1.1`, Regressionstest `test_truncated_inputs_are_marked_for_the_model`.
2. **Endlose Leerzeichen im `json_schema`-Modus:**
   - gemma erzeugte nach dem ersten Stringfeld Whitespace bis `max_tokens`. In `pdfa11y` scheiterten dadurch die Strukturverfeinerung und der Alternativtext.
   - Behoben durch `json_object`, das Schema im Prompt und eine clientseitige Prüfung. `finish_reason = length` gilt als Fehler.
3. **Halluzinierende Text-only-Modelle:**
   - `gpt-oss-120b` beschreibt Bilder, die es nicht sieht.
   - Behoben durch eine Positivliste bildfähiger Modelle. Bild-Items werden bei anderen Modellen `inconclusive`, ohne Aufruf.
4. **Fehlender Kontext über Seitengrenzen:**
   - Bei PER-08-S1 bekam Seite 2 nur ihre eigenen Überschriften. gemma vermisste die übergeordnete Ebene („2 Results“ steht auf S. 1) und gab 1 statt 4 Punkte.
   - Behoben, indem jedes Seiten-Item die letzte Überschrift je Ebene früherer Seiten mitbekommt (PER-08-S1 1.1.0). Danach urteilt gemma korrekt (4/4/4).
5. **Cache-Schlüssel ohne Anfrageparameter:** Antworten aus einem anderen JSON-Modus wurden wiederverwendet. Jetzt ist die Provider-Signatur Teil des Schlüssels.

Folgerung für die Arbeit: Viele scheinbare „Modellfehler“ waren Fehler der Eingabegestaltung. Die Validität von S hängt mindestens so stark am Input-Builder wie am Modell.

### 2.3 Was mechanisch getestet ist

Die Tests nutzen einen deterministischen Test-Provider (`ScriptedProvider`), der ausschließlich in `tests/` liegt. Im Produktivcode gibt es keinen Mock-Provider, und ohne Modell liefert das Framework nie `pass`. Getestet ist damit die **Pipeline**, nicht das Urteil:

- Antwortformat: JSON-Schema-Validierung, begrenzte Wiederholungen bei ungültiger Antwort, danach `inconclusive`.
- Mehrfachläufe: 3 Läufe pro Item, Median, bei einer Spannweite über 1 Rubrikpunkt `inconclusive`.
- Cache über Inhalts-Hash, Prompt-Version und Modellparameter; ein Treffer erzeugt keinen neuen Aufruf.
- Ledger mit Provider, Modell, Prompt-Version, Parametern, Tokens und Kosten.
- Warnung, wenn das Bewertungsmodell gleich dem Erzeugungsmodell ist (`--generator-model`).
- Stratifizierte, mit Seed reproduzierbare Stichprobe. Eine unvollständige Stichprobe kann nicht `pass` ergeben.
- Injection-Erkennung und Kapselung der Dokumentdaten.
- Vorrang deterministischer Fehler: S kann ein D-fail nicht überstimmen.
- Externe Übermittlung nur mit `--allow-external`.

### 2.4 Strukturelle Erwartungen ohne Messung

Diese Punkte folgen aus dem Design, sind aber **ungemessen**:

- **Wiederholbarkeit:** uniGPT erlaubt `temperature = 0` (gemma: 37/37 Items ohne Streuung, DeepSeek: 29/37). Die Anthropic-Modelle der aktuellen Generation erlauben keine Temperatursteuerung. Identische Eingaben können unterschiedliche Urteile liefern. Median und Streuungsgrenze dämpfen das; wie oft Items dadurch `inconclusive` werden, ist unbekannt. Der Cache macht Wiederholungsläufe reproduzierbar, verdeckt aber genau diese Varianz. Für eine Reliabilitätsmessung muss er umgangen werden: `PDFEVAL_CACHE_DIR` je Lauf auf ein leeres Verzeichnis setzen.
- **Modellabhängigkeit:** Die Rubriken sind modellunabhängig formuliert. Schwellen wie `semantic_pass_threshold = 0,75` sind jedoch gesetzt und nicht kalibriert.
- **Visuelle Aufgaben:** Alt-Text-Äquivalenz, Lesereihenfolge und Farbbedeutung hängen von der Bildauflösung ab (Seitenbilder: Skala 1,2, also etwa 86 dpi, höchstens 1400 px; Ausschnitte: Skala 2,0, höchstens 1200 px; `semantic/inputs.py` `PAGE_SCALE`, `CROP_SCALE`; Stand 2026-11-15) und vom Vision-Vermögen des Modells ab. Ein lokales 7B-Vision-Modell wird hier voraussichtlich deutlich schwächer sein.
- **Stichprobe:** Höchstens 6 Items pro Regel und 5 Seiten. Bei langen Dokumenten (BMUV mit 76 Seiten) ist S damit eine Stichprobenschätzung. Sie wird als solche ausgewiesen, aber ohne Konfidenzintervall.

### 2.5 Was für eine belastbare Aussage fehlt

Die Infrastruktur dafür ist vorhanden: `reference/annotation_template.csv`, `pdfeval agreement` mit Spearman, quadratisch gewichtetem κ und Precision/Recall. Erfunden wurde keine einzige Annotation. Erforderlich sind:

1. Mindestens zwei unabhängige menschliche Annotationen auf der 0–4-Rubrik für eine Stichprobe von Items. Empfohlen werden mindestens 30 Items je semantischer Aufgabe, stratifiziert nach Dokumenttyp.
2. Die Inter-Annotator-Übereinstimmung als Obergrenze; danach die Übereinstimmung Modell ↔ Mensch.
3. Wiederholungsläufe ohne Cache zur Messung der Intra-Modell-Streuung.
4. Ein Vergleich von mindestens zwei Modellen. Das ist für ein synthetisches Dokument erfolgt (2.1); auf realen Dokumenten steht er noch aus.

Solange menschliche Referenzdaten fehlen, darf S in der Arbeit nur als **real lauffähige, zwischen Modellen konsistente, aber gegenüber Menschen nicht validierte Komponente** dargestellt werden.

---

### 2.6 Belegklassen und Sonde für visuelle Aufgaben (2026-11-15, ADR-0013)

- **Belegklassen.** Seit Berichtsschema 1.3.0 trägt jedes nicht bestandene Regelergebnis eine Klasse:
  `confirmed` = Fehler einer D-Regel (einschließlich veraPDF) oder einer S-Regel, deren bewertete Items alle
  deterministisch bewertet wurden; `plausible_risk` = Fehler nach Modellurteil; `unverified` = `inconclusive`.
  `evidence_summary` listet die Regeln je Klasse. Auf 28 Berichten (14 Test Files, remediert und Original, ohne KI)
  blieben T, Q, Status und `deterministic_digest` gleich.
- **PER-08-S1 1.2.0** erkennt fälschlich als Überschrift getaggten Text: 13 von 13 Mutanten unter der Bestehensgrenze
  (1.1.0: 9 von 13), Kontrollen gleich oft bestanden (7 von 13); DeepSeek-V4-Flash, je ein Lauf.
- **PER-13-S1 1.1.0** zeigt dem Modell `/ID`, `/Headers` und Spannweiten. Auf der einzigen sauberen Kontrolle
  (Beispiel-Dokument) 4 → 2 bei verschobenen Header-Bezügen, mit 1.0.0 4 → 4; auf zwei Tabellen mit Spannweiten
  gemischt. Schwach belegt (n = 3).
- Daten und Skripte: `docs/validation/semantic-probe-2026-11-15/`.

### 2.7 Dreistufiges Urteil je Kernanforderung (2026-11-15, ADR-0014)

- Neu berechnet über 128 gespeicherte Berichte: mit KI-Bewertung wechselt 1 von 13 (PerEpi, `baseline_not_met` →
  `baseline_met_with_findings`), ohne KI 8 von 115 (`baseline_not_met` → `baseline_incomplete`). Status und Q
  gleichsinnig (12 von 12 Paaren). Sensitivität: 18 von 27 Schwellenkombinationen ohne Wechsel; PerEpi hängt an
  s_minor (drei KI-Werte genau 0,50).
- Mutationen auf dem remedierten Beispiel-Dokument: 0 von 23 mit besserem Status, 19 mit schlechterem.

### 2.8 Fehlalarme reduziert (2026-11-16, ADR-0015)

- PER-11-D2 (Gleichungsnummern), PER-04-D2 (zweite „Figure N.“-Zeile), UND-09-D1 (sichtbarer Pflichthinweis, Widerspruch
  „optional“), PER-03-S1 (OCR-Text über Scan-Seitenbildern), Injektionsmuster (Dezimalzahlen). 55 Dateien alt gegen neu:
  keine anderen D-Regeln verändert, 34 Fehlalarme entfernt, die echten Fehler bleiben. GPT.pdf Q 0,896 → 0,915; PerEpi
  unverändert.

## 3. Schwache und nur manuell prüfbare Regeln

### 3.1 Absichtlich nur `inconclusive` (statisch nicht entscheidbar)

Diese D-Regeln stellen den Prüfgegenstand fest, entscheiden aber nicht. Getestet ist, dass sie dann **nicht** `pass` melden.

| Regel | Grund |
|---|---|
| OPE-01-D2 Tastaturfallen | Fokussteuerung in JavaScript ist nur zur Laufzeit beobachtbar. |
| OPE-03-D1 Blitzen | Die Frequenz von Animationen und Medien ist statisch nicht messbar. |
| PER-05-D1 (Untertitel/Transkript) | Ob Medien Untertitel enthalten, verrät die PDF-Struktur nicht. |
| PER-16-D1 Ausrichtung | Ob eine erzwungene Ausrichtung „inhaltlich notwendig“ ist, ist eine Ermessensfrage. |
| PER-17-D1 Farbe als einziges Merkmal | Farbunterschiede sind erkennbar, ihre Bedeutung nicht. |
| UND-10-D1 Wiederholte Eingabe | Authentifizierungs- und Formularlogik liegt außerhalb des Dokuments. |
| ROB-02-D1 Dynamische Änderungen | Statusmeldungen sind nur zur Laufzeit beobachtbar. |

Dazu kommen die **rein semantischen Anforderungen ohne D-Anteil**: PER-02, PER-15, OPE-06, UND-02, UND-05 (nur berichtet) und UND-06. Ohne Modell sind sie vollständig unbewertet, und sie senken die Coverage dauerhaft. Das ist der Hauptgrund für `baseline_incomplete` bzw. eine niedrige Coverage.

### 3.2 Heuristische Regeln mit Fehlalarm- bzw. Übersehrisiko

| Regel | Heuristik | Bekannte Schwäche |
|---|---|---|
| PER-03-D2 | Artefakttext im Seitenkernbereich (10–90 %) ohne Header/Footer-Subtyp | Randnotizen, Wasserzeichen und Marginalien in Kernbereich |
| PER-08-D2 | Visuelle Überschrift ≥ 1,3 × Fließtextgröße oder fett | Zitate in großer Schrift, Pull-Quotes, Titelseiten |
| PER-09-D2 | Rückwärtssprünge innerhalb einer Spalte > 20 % | Komplexe Layouts (Kästen, Marginalspalten, Sidebars) |
| PER-11-D2 | Zeilen mit Aufzählungszeichen und Nummern | Gerahmte Zeilen wurden am BMUV-Handbuch korrigiert. Weitere Layoutmuster sind ungetestet. |
| PER-14-D2 | Mathematik-Schriftnamen (CMMI, CMSY, STIX, …) | Formeln in normalen Schriften bleiben unerkannt. |
| PER-18-D1 | Kontrast aus Rendering: dominante Hintergrundfarbe und Glyphenfarbe | Verläufe, Bildhintergründe und Transparenz. Kantenglättung kleiner Schrift verfälscht den Messwert. |
| PER-18-D2 | Nicht-Text-Kontrast | Nach Fehlalarmen bei einem fail nur noch `inconclusive` (Version 1.1.0). Eine Fail-Fixture fehlt. |
| PER-19-D3, UND-03-D1 | Tesseract-OCR-Abgleich (Wortübereinstimmung ≥ 0,70) | Abhängig von Tesseract-Version und Sprachpaket; ohne Tesseract `inconclusive` |
| UND-01-D2/D3 | Stoppwortlisten für 8 Sprachen (de, en, fr, es, it, nl, tr, pt) | Andere Sprachen, sehr kurze Passagen und Fachtext mit wenig Stoppwörtern |
| UND-04-D1 | Großbuchstaben-Abkürzungen ohne Langform oder `/E` | Bekannte Abkürzungen wie „PDF“ oder „EU“ werden gemeldet, obwohl das nach WCAG 3.1.4 (AAA) streitbar ist. |
| OPE-10-D1 | Zielgröße 18 pt (24 CSS-px) mit Inline-Ausnahme | Ob ein Link „inline“ ist, wird aus der Zeilengeometrie geschätzt. |

### 3.3 Regeln mit unvollständigen Fixtures

Für diese Regeln fehlt ein konstruiertes pass- oder fail-Dokument. Der Grund liegt meist darin, dass der Builder das Merkmal nicht erzeugen kann.

- Kein fail-Fixture: PER-07-D1, PER-13-D1, OPE-05-D2, OPE-09-D1, PER-18-D2.
- Nur N/A getestet: PER-12-D1 (ContinuedList), PER-14-D1 (Formula/MathML) und OPE-05-D3 (PageLabels). PER-14-D2 schlägt nur im realen arXiv-Dokument an.
- Kein pass-Fixture: OPE-02-D1, UND-07-D1.

Diese Regeln sind implementiert, aber **schwächer belegt** als die übrigen. Die Arbeit sollte sie so kennzeichnen.

---

## 4. Grenzen, die die Arbeit benennen muss

1. **Keine Konformitätszertifizierung.** `baseline_met` ist ein Ergebnis dieses Katalogs, kein Nachweis von PDF/UA-2- oder WCAG-Konformität. Jeder Bericht enthält diesen Hinweis.
2. **S und Q sind gegenüber Menschen unvalidiert.** Reale Modellläufe gibt es bisher nur auf einem synthetischen Dokument mit zwei uniGPT-Modellen; menschliche Referenzdaten fehlen (siehe 2). Alle Q-bezogenen Aussagen der Arbeit stehen unter diesem Vorbehalt. Das gilt auch für die Sensitivitätsanalyse zu α, die ohne S wirkungslos war.
3. **Gesetzte, nicht kalibrierte Parameter.** Gewichte 3:1, α = 0,5, Schwelle 0,75, Coverage-Mindestwert 0,8 und Deckel 0,40 sind normativ gesetzt. Die Sensitivitätsanalyse zeigt für fünf Dokumente keine Rangänderung. Das ist eine kleine Stichprobe und kein Beleg für Robustheit.
4. **Vollständigkeit hängt vom Katalog ab.** Das Framework prüft die 43 Anforderungen aus Tabelle 3, nicht die Normen selbst. Normtexte von ISO 14289-2 lagen nicht vor; die Klauselverweise sind nur gegen die veraPDF-Profile geprüft. `docs/catalog-discrepancies.md` listet Abweichungen der Stufenregel (PER-12, UND-03, UND-04), Klauselverweise ohne Profilregel und den Konflikt `/TU` ↔ `/Contents` bei UND-08.
5. **Statische Analyse.** Laufzeitverhalten (JavaScript, Fokus, Medienwiedergabe, Assistenztechnik) wird nicht ausgeführt. Ein Test mit Screenreadern (NVDA, JAWS, VoiceOver) und mit Betroffenen ist durch nichts im Framework ersetzt.
6. **Abhängigkeit von Werkzeugen.** veraPDF 1.30, pdfminer.six, pikepdf, PDFium und Tesseract haben eigene Fehler und Interpretationen. Im BMUV-Handbuch fand sich ein Fall, den veraPDF nicht meldet. Validatorbefunde sind daher nicht „Ground Truth“, sondern eine zweite Quelle.
7. **Kleine reale Stichprobe.** 22 reale Dokumente (5 + 17 aus „Test Files“), davon zwei Scans, alle in PDF ≤ 1.7, keine Formulare oder Multimedia-PDFs aus der Praxis. Gegen PDF/UA-2 kann keines davon die Baseline erreichen (siehe 1.3). Die interaktiven Regeln (OPE-01, UND-07–10, ROB-01/02) sind nur an Builder-Fixtures geprüft.
8. **Builder-Bias.** Die Fixtures und die meisten Mutationen stammen vom eigenen Builder. Dadurch können Prüfregeln und Fixtures dieselben Annahmen teilen. Teilweise ausgeglichen wird das durch Mutationen an `tagged_report` und durch reale Dokumente.
9. **Determinismus nur für den D-Teil.** Gleiche Eingaben liefern denselben `deterministic_digest`, solange die Werkzeugversionen gleich bleiben. Diese stehen im Bericht. Andere Versionen von Tesseract oder PDFium können Ergebnisse von PER-18 und PER-19 verändern.
10. **Unabhängigkeit vom Erzeugungsmodell.** Sie wird nur gewarnt, wenn der Aufrufer `--generator-model` angibt. Ob ein Dokument mit demselben Modell remediiert wurde, kann das Framework nicht selbst erkennen.

---

## 5. Reproduktion

```bash
cd pdfeval
uv sync
uv run pytest                                           # 94 Tests
uv run pdfeval catalog validate
bash out/final_runs.sh                                  # Mutationen, Validatorabgleich, Batch, Vorher/Nachher
uv run pdfeval evaluate tests/data/tagged_report.pdf    # technischer Bericht ohne Modell
```

Nächster Schritt für einen realen GenAI-Lauf (Übermittlung an externe Provider nur mit ausdrücklichem Opt-in):

```bash
export ANTHROPIC_API_KEY=...        # nicht committen
uv run pdfeval evaluate <pdf> --provider anthropic --model claude-opus-5-5 --allow-external
# oder lokal, ohne externe Übermittlung:
uv run pdfeval evaluate <pdf> --provider ollama --model qwen2.5vl:7b
```

Danach die Annotationen nach `reference/README.md` erfassen und mit `uv run pdfeval agreement reference/annotations.csv <reports…>` die Übereinstimmung berechnen.
