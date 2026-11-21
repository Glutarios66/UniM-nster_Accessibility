# ADR-0018: PER-07-S1 sieht die Inhaltsblöcke (Katalog 1.8.0)

**Status:** angenommen (2026-11-21) · Katalog 1.7.0 → 1.8.0 · PER-07-S1 1.0.0 → 1.1.0, Prompt 1.0 → 1.1

## Kontext

PER-07-S1 („Gruppierung entspricht den inhaltlichen Abschnitten“) gibt dem Modell eine Gliederung des Strukturbaums und
das Bild der ersten Seite. Die Gliederung (`semantic/inputs.py::_outline`) enthielt bis 1.0.0 nur Gruppierungen,
Überschriften und L/Table/Figure/TOC, aber **keine Absätze** (`P`) und keine Note/Caption.

Bei `01030000000066.pdf` (pdfa11y-Ausgabe, Lauf des Autors am 2026-11-21) war der Baum
`Document > P · L(5 LI) · P · Div/Sect(Figure, Caption) · P · Note · Note · P`. Das Modell sah nur
`Document > L > Div > Sect > Figure`, schrieb „es fehlen Gruppierungen für die Textabschnitte“ und vergab 0. Bei
unveränderter Eingabe wiederholte sich das Urteil in jedem Lauf. PER-07 wurde dadurch „nicht erfüllt“, und das war
der einzige Grund für `baseline_not_met`.

## Entscheidung

Die Gliederung zeigt in Lesereihenfolge:

| Element | Darstellung |
|---|---|
| Gruppierungen (Document, Part, Art, Sect, Div, Aside, DocumentFragment) | Rolle, eingerückt nach Verschachtelung |
| Überschriften (H, H1–H6, Title) | Rolle und Textanfang (70 Zeichen) |
| Inhaltsblöcke (P, BlockQuote, Note, Caption, Code, Formula, Form, Index, Bibliography, Lbl) | Rolle und Textanfang (50 Zeichen); BlockQuote wird wie eine Gruppe weiter aufgeklappt |
| L, Table, Figure, TOC | ein Block, nicht aufgeklappt; L mit Zahl der Einträge; Figure ohne Text mit dem Anfang des Alt |
| mehr als 3 gleiche Blöcke in Folge | die ersten zwei und `[… n weitere P in Folge]` |
| mehr als 120 Zeilen | sichtbarer Hinweis „vom Prüfwerkzeug gekürzt … KEIN Mangel des Dokuments“ (vorher stilles Abschneiden) |

Der Inhalt von Listen, Tabellen, Abbildungen und Absätzen gehört nicht zur Gruppierung und wird nicht aufgeklappt. Die
Rubrik bleibt unverändert.

## Validierung (2026-11-21)

Modell DeepSeek-V4-Flash über uniGPT, Temperatur 0, ein Lauf je Item (`--depth quick`). Rohdaten:
`tests/Technology Testing/benchmark/results/e18_per07_outline.json` im Repository.

- **Auslöser** (`out/batch_2026-11-21_115242/01030000000066.pdf`, mit Original): PER-07-S1 0 → 0,75 (Stufe 3: „Textabsätze,
  Liste und Abbildung mit Caption korrekt gruppiert“; bemängelt werden nur die Fußnoten und die Seitenzahl „18“). Die
  übrigen 16 semantischen Regeln blieben identisch (Antworten aus dem Cache). S 0,852 → 0,902, Q 0,921 → 0,946, Status
  `baseline_not_met` → `baseline_met_with_findings`; strenger Status unverändert `baseline_not_met`. Integrität bestanden.
- **Alt gegen neu, nur PER-07-S1**, auf der neuesten pdfa11y-Ausgabe je Dokumentname in `out/batch_*` (18 Dokumente,
  davon 15 anwendbar) und zwei Kontrollen aus der Testvorlage `GOOD`:

  | | höher | gleich | niedriger | bestanden (Stufe ≥ 3) alt → neu |
  |---|---|---|---|---|
  | 17 anwendbare Dokumente | 8 | 6 | 3 | 8 → 14 |

  - Höher: 066 (0 → 3), gesamtmitdb2632 (0 → 4), gesamt_mit_db2516 (1 → 4), gesamtmitdb2518 (1 → 3), PerEpi (2 → 4),
    info_plagiate (2 → 3), Erstsemester (2 → 3), gesamt_mit_db2522 (3 → 4). Die alten Begründungen bemängelten fehlende
    oder unverständliche Inhalte; die neuen nennen die Absätze und Unterabschnitte.
  - Niedriger: `01030000000038.pdf` 4 → 3 (Datenbeschriftungen als P neben den Abbildungen, jetzt sichtbar),
    `isced_2013…` 4 → 2 (mehrere Table-Elemente für eine Tabelle; nicht geprüft, ob das zutrifft), `good.pdf` 2 → 0.
  - Kontrolle `tree_reversed` (umgekehrte Lesereihenfolge): 0 → 0, der Fehler wird weiterhin erkannt.
  - Kontrolle `good.pdf` (Überschriften und Blöcke direkt unter Document, ohne Sect): 2 → 0. Beide Urteile bemängeln die
    **flache Struktur**; die neue Gliederung macht sie sichtbarer. Ob ein flacher Baum mit korrekten Überschriften die
    Anforderung verletzt, legt die Rubrik nicht fest (offen, siehe Folgen).
- Kosten: 19 Modellaufrufe ohne Cache, 0,0127 uniGPT-Credits.
- Tests: `tests/test_semantic.py::test_grouping_outline_shows_content_blocks`,
  `::test_grouping_outline_marks_long_runs_and_truncation`; Suite 142 bestanden.

## Folgen

- PER-07-S1 bewertet mit 1.1.0 den Baum, den das Dokument tatsächlich hat. Ergebnisse mit Katalog 1.7.0 und früher
  bleiben mit ihrer Version gültig, sind für PER-07-S1 aber nicht direkt vergleichbar.
- Die Eingabe ist länger (066: 9 → 12 Zeilen; lange Dokumente erreichen die Grenze von 120 Zeilen, jetzt mit Hinweis).
- Ein Lauf je Item streut; die Einzelwerte oben sind Einzelurteile, keine Mittelwerte.
- **Offen:** Die Rubrik sagt nicht, ob eine flache Struktur (Überschriften und Blöcke ohne Sect/Div) „keine erkennbare
  Gruppierung“ (Stufe 0) ist. PDF/UA-1 und WCAG 1.3.1 verlangen keine Gruppierungselemente. Eine Klarstellung der Rubrik
  wäre eine eigene Entscheidung mit eigener Messung.
