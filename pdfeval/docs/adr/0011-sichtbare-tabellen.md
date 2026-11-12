# ADR-0011: Sichtbare Datentabellen müssen getaggt sein (PER-13-S2, Katalog 1.2.0)

**Status:** angenommen (2026-11-12)

## Kontext

- Alle Regeln zu PER-13 (D1, D2, S1, V1) prüfen nur vorhandene `Table`-Elemente („Keine → N/A“). Eine Tabelle, die
  die Remediation als Absätze getaggt hat, senkte den Score nicht (pdfa11y-Limitation L-EVAL-14).
- Beispiel GPT.pdf nach `hybrid` (vor D31): eine von drei Tabellen auf Seite 4 getaggt, die Tabellen auf Seite 10 und
  13 nicht; PER-13-D1/D2 bestanden, PER-13-S1 bewertete nur die eine Tabelle.

## Entscheidung

1. Neue semantische Regel **PER-13-S2** „Sichtbare Datentabellen sind als Tabelle getaggt“ (Stufe core, Aufgabe
   `tables_tagged`, Rubrik 0–4).
2. **Seitenauswahl ohne Modell** (`semantic/inputs.py::_grid_bands`, eigene Methode von pdfeval): Glyphen außerhalb
   von `Table`-Elementen (Artefakte ausgenommen, unsichtbarer OCR-Text eingeschlossen) werden nach Höhe gruppiert; eine
   Zeile zählt, wenn mindestens zwei Textteile mit einer Lücke > 1,2 × Schriftgröße nebeneinander stehen, ein
   Listenzeichen am Anfang nicht als Spalte zählt und mindestens ein Teil höchstens 30 Zeichen lang ist (zweispaltiger
   Fließtext fällt so meist heraus). Kandidat ist eine Seite mit mindestens 3 solchen Zeilen oder mit einer Beschriftung
   „Table/Tabelle N“.
3. **Bündelung:** Kandidatenseiten werden nach der Zahl solcher Zeilen sortiert und zu je 4 Seiten in ein Prüfobjekt
   gebündelt (Seitenbilder und Daten). So sieht auch die kleine `quick`-Stichprobe (höchstens 3 Prüfobjekte) die
   verdächtigsten Seiten.
4. Rubrikstufe 4 gilt auch für Seiten ohne Datentabelle; ein „nicht anwendbar“ je Prüfobjekt kennt die Engine nicht.
5. Katalogversion 1.1.0 → 1.2.0.

## Validierung (2026-11-12)

GPT.pdf, Bewerter uniGPT DeepSeek-V4-Flash, `--depth quick`, je ein Lauf:

| Ausgabe | Prüfobjekte | PER-13-S2 | PER-13-S1 |
|---|---|---|---|
| `hybrid` vor D31 (`run-07647b1a0372`) | Seiten 1, 4, 11, 12 → Stufe 1; Seiten 3, 7, 10, 13 → Stufe 0 | **0,125** (fail) | 0,25 (zweite Kopfzeile von Tabelle 2 als TD) |
| `hybrid` mit D31 (`run-84992fe5c1d9`) | Seite 4 → Stufe 4; Seiten 1, 3, 7, 11 → Stufe 0 | **0,5** (fail) | 1,0 |

- Die Begründungen nennen die richtigen Seiten: vorher „auf Seite 4 … nur eine (Table 2) als Table getaggt“, „Seite
  10 … Seite 13 … keine davon als Table getaggt“; nachher „alle drei Datentabellen auf der Seite sind als Table
  getaggt“.
- Nach D31 bewertet DeepSeek das Verzeichnis auf Seite 11 als nicht getaggte Datentabelle. In der Referenz des
  Tabellenexperiments ist es uneindeutig (pdfa11y technology-benchmark.md §14); pdfa11y verwarf dort einen Vorschlag,
  der alle Zellen als Kopfzellen markierte.
- Kosten: 21 bzw. 15 Antworten für die ganze semantische Bewertung, 0,033 bzw. 0,022 Credits laut uniGPT.
- Tests: `tests/test_semantic.py` (Auswahl bei als Absätze getaggter Tabelle, keine Auswahl bei getaggter Tabelle und
  bei nummerierter Liste, Katalogeintrag). Fixture-Builder: `table(..., as_paragraphs=True)`.

## Folgen und Grenzen

- Berichte mit Katalog 1.2.0 sind in S nicht direkt mit 1.1.0 vergleichbar (eine Regel mehr in PER-13).
- Die Stufe gilt für ein ganzes Bündel: eine nicht getaggte Tabelle auf einer von vier Seiten kann das Bündel auf 0
  setzen („keine davon getaggt“), auch wenn die anderen Seiten keine Tabellen zeigen. Die Bewertung ist dadurch grob.
- Die Seitenauswahl ist eine Heuristik: Tabellen ohne nebeneinanderstehenden Text (eine Spalte) oder mit langen
  Zellen in allen Spalten werden nicht ausgewählt; Inhaltsverzeichnisse und Zwischenzeilen im Zweispaltensatz werden
  ausgewählt und vom Modell als „keine Datentabelle“ bewertet.
- Unabhängigkeit: pdfa11y nutzt für Tabellen gemma-4 ohne Seitenbild; pdfeval bewertet mit einem anderen Modell und
  dem Seitenbild. Die Seitenauswahl ähnelt der Kandidatenauswahl von pdfa11y (nebeneinanderstehender Text), entscheidet
  aber nicht, sondern wählt nur aus.
