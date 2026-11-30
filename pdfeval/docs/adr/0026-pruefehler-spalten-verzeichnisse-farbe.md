# ADR-0026: Prüffehler bei Spalten, Inhaltsverzeichnissen und Farbe; `resolved_by` (Katalog 2.2.0)

**Status:** angenommen (2026-11-22) · Katalog 2.1.0 → 2.2.0 · OPE-08-S1 1.1.0, PER-08-S1 1.3.0, PER-10-S1 1.1.0,
PER-10-D1 1.1.0, PER-17-D1 1.1.0

## Kontext

Die Analyse des Batches mit Katalog 2.1.0 (44 Dateien, 14 nicht erfüllt, 2 „nicht alles prüfbar“) fand vier
Fehlurteile der Bewertung, zwei davon am Seitenbild nachgeprüft:

| Regel | Fehlurteil | Dateien |
|---|---|---|
| OPE-08-S1 | Das Modell ordnete Links nur von oben nach unten; bei zwei Spalten richtige Reihenfolge mit 0 bewertet | 010, 014 (nachgeprüft); 011, wissen_leben |
| PER-10-D1 | „0 P-Elemente bei 1464 Zeichen“ bei einem reinen, korrekt als TOC getaggten Inhaltsverzeichnis | 018 |
| PER-08-S1, PER-10-S1 | Verzeichniseinträge als fehlende Überschriften bzw. Absätze gewertet | 016 |
| PER-17-D1 | weiße Schrift auf eigenem farbigem Kasten als „nur durch Farbe hervorgehoben“, unentschieden | Erstsemester, info_plagiate |

## Entscheidung

- **OPE-08-S1:** In der Eingabe bekommt jeder Link seine Textspalte (Spalten aus Lücken zwischen den Textzeilen,
  ≥ 6 pt; `semantic/inputs.py::_column_bounds`); die Rubrik sagt, dass die Fokusreihenfolge der Lesereihenfolge
  folgen soll, bei mehreren Spalten erst die ganze linke Spalte. y-Werte verschiedener Spalten werden nicht verglichen.
- **PER-08-S1, PER-10-S1:** Hinweis in der Eingabe (`TOC_HINT`): Einträge eines Inhaltsverzeichnisses sind keine
  Überschriften und keine Absätze.
- **PER-10-D1:** Text in TOC/TOCI, L, Table, Hn und Figure zählt nicht als Fließtext, der ein P braucht.
- **PER-17-D1:** Schrift auf eigener farbiger Fläche (Kasten, Balken) und die Grundfarbe einer Seite (farbige
  Titelseite) gelten nicht als Hervorhebung allein durch Farbe (`checks/text.py::_own_background`, `_page_background`).
- **`resolved_by`** (Katalog): Eine D-Regel, die nur Kandidaten sammelt (bisher PER-17-D1), nennt die S-Regel, die
  diese Kandidaten beurteilt (PER-17-S1). Ist die S-Regel konklusiv (pass/fail), zählen die offenen Kandidaten der
  D-Regel nicht mehr und blockieren die Anforderung nicht.

## Validierung (2026-11-22)

Die 8 betroffenen Dateien neu bewertet (DeepSeek-V4-Flash über uniGPT, `quick`, etwa 0,015 Credits):

| Datei | vorher | nachher | Grund |
|---|---|---|---|
| 010, 014 | nicht erfüllt | weitgehend erfüllt | Spalten in OPE-08-S1 |
| info_plagiate | nicht alles prüfbar | weitgehend erfüllt | PER-17 |
| 011 | nicht erfüllt (PER-09, OPE-08) | nicht erfüllt (nur PER-09) | OPE-08 besteht; Lesereihenfolge ist ein echter Mangel |
| wissen_leben | nicht erfüllt | nicht erfüllt | OPE-08 und PER-17 behoben; Überschriften und Absätze echte Mängel |
| 018 | nicht erfüllt | nicht erfüllt | PER-10-D1 greift nicht mehr; Titel „Contents“ bleibt |
| 016 | nicht erfüllt | nicht erfüllt | das Modell nennt jetzt den echten Mangel (Verzeichnis als H2/P statt TOC getaggt) |
| Erstsemester | nicht alles prüfbar | nicht alles prüfbar | Farbe gelöst; eine Antwort brach bei 16 000 Tokens ab (PER-10) |

pdfeval 158 Tests.

## Folgen

- Ergebnisse mit Katalog ≤ 2.1.0 sind für diese Regeln nicht direkt vergleichbar.
- Abgeschnittene Antworten des Modells bei 16 000 Tokens (Erstsemester, Mietvertrag) sind nicht gelöst.
