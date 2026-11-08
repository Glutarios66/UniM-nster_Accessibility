# Testprotokoll Technologievergleich (pdfa11y)

Version 1.0 · 2026-11-05 · Testdokumente: „Informationen für Erstsemester.pdf“ (32 Seiten, getaggt, 21 Bilder) und
„gesamtmitdb2518.pdf“ (4 Seiten, getaggt, 1 Bild) aus `Test Files/`.

## Ziel

Für jeden Verarbeitungsschritt der Remediation die verfügbaren Technologien unter gleichen Bedingungen messen und je
Schritt die beste auswählen. Am Ende steht eine Empfehlung für die Zusammensetzung der Pipeline.

## Allgemeine Regeln

- Gleiche Eingaben für alle Kandidaten. Bei Bibliothekstests zählen dieselben Stichprobenseiten
  (Erstsemester: Seiten 1, 8, 16, 24, 32; gesamtmitdb2518: alle 4 Seiten).
- Zeiten: Median aus 3 Wiederholungen (Ausnahmen: OCR und Pipelineläufe, je 1 Lauf). Gemessen wird auf demselben
  Rechner (macOS, Apple Silicon).
- Bibliotheken laufen in einer isolierten Umgebung (`scripts/benchenv.sh`, `uv run --no-project`, Versionen
  mindestens 2 Wochen alt, Stand 2026-10-20). Die Projektumgebung bleibt unverändert.
- KI über uniGPT (Universität Münster). Dafür liegt eine Freigabe für die Test Files vor (2026-11-04).
  Kostendeckel: 1,5 Credits für alle Reparaturläufe, höchstens 0,30 Credits pro Lauf. Die Bewertung läuft
  semantisch nur bei T7, mit `--depth quick`.
- Unabhängigkeit: Das bewertende Modell (DeepSeek-V4-Flash) erzeugt in keinem Test selbst Inhalte.
- Alle Rohdaten liegen unter `results/`, alle Skripte unter `scripts/`, die Testpipelines unter `pipelines/`.

## Testfälle

| ID | Schritt | Kandidaten | Referenz / Ground Truth | Metriken | Entscheidungsregel |
|---|---|---|---|---|---|
| T1 | PDF parsen | pikepdf, pypdf, PyMuPDF | – | Erfolg, Zeit, erkannte Eigenschaften (Seiten, Strukturbaum, Sprache, Titel, Schriften), Zugriff auf Strukturelemente und Inhaltsoperatoren | Muss: Lesen und Schreiben von Strukturbaum und Operatoren; dann Zeit |
| T2 | Textextraktion | pdfminer.six, pdfplumber, PyMuPDF (normal und `sort=True`), pypdfium2, pypdf | OCR (Apple Vision) des gerenderten Seitenbilds, 200 dpi | Wort-Precision, -Recall, -F1 (Mikro-Mittel), Ähnlichkeit der Wortreihenfolge, unzugeordnete Zeichen und PUA, Zeit pro Seite | höchster F1, bei Gleichstand höhere Reihenfolge-Ähnlichkeit, dann Zeit |
| T3 | OCR | Tesseract 5.5 (eng), Tesseract 5.5 (deu+eng), Apple Vision (ocrmac) | Textschicht der digital erzeugten Seite | Wort-F1, Umlaut-Recall, Zeit pro Seite | höchster F1, Umlaut-Recall ≥ 0,95 |
| T4 | Spracherkennung | pdfa11y-Stoppwörter, langdetect, lingua (8 Sprachen), lingua (75 Sprachen) | händisch beschriftete Segmente (`results/T4_labels.json`) | Genauigkeit, Anteil ohne Antwort, Zeit pro Segment | höchste Genauigkeit |
| T5 | Rendering | pypdfium2, PyMuPDF | gegenseitiger Pixelvergleich | Zeit pro Seite, Anteil abweichender Pixel (> 24 je Kanal) | Gleichwertigkeit, dann Zeit und Lizenz |
| T6 | Strukturerkennung | vorhandene Tags (Preserve), regelbasiert, `llm_refine` mit gemma-4-31B-it / Llama-3.3-70B / mistral-small / gpt-oss-120b, `vlm_page_structure` mit gemma-4-31B-it | veraPDF PDF/UA-1, pdfeval (deterministisch), Integritätsprüfung | Konformität, verletzte Regeln, T-Score, Status der Strukturanforderungen, Rollenzahlen, Zeit, Credits | Integrität bestanden, dann höchster T-Score und wenigste veraPDF-Regeln, dann Kosten |
| T6b | Lesereihenfolge (Nachtest 2026-11-06) | regelbasiert, opendataloader, docling, paddle_layout, doclayout_yolo | von Hand geprüfte Lesebereiche (`scripts/bench_order.py`, `results/T6b_reading_order_reference.json`) | Ähnlichkeit der Wortfolge des Strukturbaums je Seite | Befund; Fremdkomponente nur bei klarem, nicht durch eigenen Fehler erklärbarem Vorsprung |
| T7 | Alternativtexte | Bildunterschrift als Fallback (ohne KI), gemma-4-31B-it, gemma-3-27b-it | pdfeval PER-01-S1/PER-02-S1/PER-03-S1, bewertet von DeepSeek-V4-Flash (quick) | Regelwerte 0–1, Anteil Bilder mit Alt, Zeit, Credits | höchster Mittelwert der drei Regeln, dann Kosten |
| T9 | Formeln (Nachtest 2026-11-06, `GPT.pdf` S. 6) | Erkennen: PP-DocLayout, Docling, DocLayout-YOLO; LaTeX: pix2tex, PP-FormulaNet, Docling CodeFormula, gemma-4-31B-it (uniGPT); Sprechfassung: gemma-4, regelbasiert | Referenz-LaTeX von Hand (`results/T9_formula_ground_truth.json`), inhaltliche Prüfung von Hand | inhaltlich richtig, exakt nach Normalisierung, Zeit, Credits; pdfeval PER-14, veraPDF | höchste Richtigkeit je Teilfunktion; lokale Alternative für den Betrieb ohne KI |
| T8 | Validierung | veraPDF 1.30 (ua1, ua2) | – | Laufzeit, Übereinstimmung mit den deterministischen pdfeval-Prüfungen | Dokumentation (keine Alternative lokal lauffähig: PAC nur unter Windows) |

## Bewertungsgrundlage pdfeval

T-Score = Anteil erfüllter maschinell prüfbarer Anforderungen (gewichtet core 3 : supplemental 1). Der Standard folgt
der PDF-Version, beide Testdokumente sind PDF 1.7 und werden deshalb nach PDF/UA-1 bewertet. Die Integritätsprüfung
vergleicht Seitenbild (Pixel) und sichtbare Wörter mit dem Original.

## Grenzen

- Zwei Dokumente sind eine kleine Stichprobe. Die Ergebnisse gelten für Dokumente dieses Typs (Broschüre mit
  Mehrspaltensatz, amtliche Bekanntmachung) und sind kein allgemeiner Beweis.
- Die T2-Referenz ist selbst eine OCR. Ihre Fehler gehen in alle Kandidaten gleichermaßen ein; bewertet werden
  Unterschiede, keine absolute Genauigkeit. Ihre Reihenfolge ist bei Doppelseiten und Spalten falsch (zeilenweise über den
  Spaltenabstand); die Reihenfolge-Werte aus T2 sind deshalb nur für einspaltige Seiten aussagekräftig. Korrigiert in T6b.
- T4: Beide Dokumente enthalten keinen englischen Fließtext. Gemessen wird deshalb die Zuverlässigkeit bei deutschen
  und kurzen Segmenten, nicht das Erkennen eines Sprachwechsels.
- KI-Ergebnisse schwanken. T6 läuft je Konfiguration einmal, T7 wird mit einem Lauf je Prüfobjekt bewertet (quick).
