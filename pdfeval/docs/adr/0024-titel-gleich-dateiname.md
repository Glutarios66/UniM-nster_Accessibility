# ADR-0024: Ein Titel gleich dem Dateinamen besteht, wenn er die Hauptüberschrift ist (Katalog 1.14.0)

**Status:** angenommen (2026-11-21) · Katalog 1.13.0 → 1.14.0 · OPE-04-D2 1.0.0 → 1.1.0

## Kontext

OPE-04-D2 wertete einen Dokumenttitel, der dem Dateinamen entspricht, als Platzhalter. Ein nach dem Inhalt benannter
Dateiname („Mietvertrag.pdf“) macht den richtigen Titel „Mietvertrag“ damit zum Fehler.

## Entscheidung

Ein Titel gleich dem Dateinamen besteht, wenn er dem Text der deutlich größten Schrift auf S. 1 entspricht (mindestens
1,5-fache Fließtextgröße, `checks/interactive.py`). Jeder andere Dateiname als Titel fällt weiterhin durch.

## Validierung (2026-11-21)

Mietvertrag: OPE-04-D2 besteht; zusammen mit ADR-0023 T 0,95 → 0,99 und kein Deckel mehr auf Q (Lauf ohne GenAI-Teil).
Test: `tests/test_struck_lines_and_title.py`.

## Folgen

Ob der Titel inhaltlich passt, beurteilt weiterhin OPE-04-S1.
