# ADR-0015: Weniger Fehlalarme in PER-11-D2, PER-04-D2, UND-09-D1 und PER-03-S1 (Katalog 1.4.0)

**Status:** angenommen (2026-11-16) · Katalog 1.3.0 → 1.4.0 · Regelversionen PER-11-D2 1.2.0, PER-04-D2 1.1.0,
UND-09-D1 1.1.0, PER-03-S1 1.1.0 (Prompt 1.1)

## Kontext

Eine Durchsicht der Befunde von GPT.pdf (synthetisches Testdokument mit absichtlich eingebauten Fallen) durch ein
zweites KI-Modell nannte mögliche Fehlalarme in neun Regeln. Ein Abgleich mit Code und Befunden bestätigte vier davon
als klar belegt; sie verfälschten den Status direkt:

- **PER-11-D2:** Gleichungsnummern „(1) Einstein relation“ … auf S. 6 galten als nicht getaggte Liste (bekannt als
  L-EVAL-02).
- **PER-04-D2:** Jede Zeile, die mit „Figure N.“ beginnt, musste als Caption getaggt sein. Auf S. 5 steht über jeder
  Abbildung ein fetter Titel „Figure N. …“ und darunter die eigentliche Unterschrift; PDF/UA lässt eine Caption je
  Abbildung zu.
- **UND-09-D1:** Ein Pflichtfeld galt nur dann als gekennzeichnet, wenn der Tooltip `/TU` „required“ o. Ä. enthielt.
  „Full name (required):“ steht sichtbar daneben.
- **PER-03-S1:** Das Seitenbild einer gescannten Seite ist als Artefakt markiert, sein Text liegt als getaggte
  OCR-Schicht vor. Das Modell sah nur das Bild und bewertete „Information verborgen“ (Note 0).

## Entscheidung

1. **PER-11-D2:** Eine Zeile „(n) …“, die in einem Formula- oder Caption-Element liegt, ist keine Listenzeile. Dieselbe
   Nummerierung als Absatz bleibt ein Fehler.
2. **PER-04-D2:** Eine Zeile „Figure/Abb./Table … N“, die nicht als Caption getaggt ist, zählt als nicht anwendbar,
   wenn auf derselben Seite bereits ein Caption-Element mit derselben Art und Nummer getaggt ist. Ohne solche Caption
   bleibt sie ein Fehler; „Table 2“ wird nicht durch „Figure 2“ gedeckt.
3. **UND-09-D1:** Ein Pflichtfeld ist gekennzeichnet, wenn `/TU` **oder** die sichtbare Beschriftung in der Zeile des
   Feldes (Textzeilen mit mehr als 50 % vertikaler Überlappung mit dem Widget) den Hinweis enthält. Steht dort sichtbar
   „optional“, ist das ein eigener Fehler („Pflicht markiert, sichtbar optional“).
4. **PER-03-S1:** Liegt über einem Artefakt-Bild getaggter unsichtbarer OCR-Text, bekommt das Modell diesen Text mit
   der Frage, ob Information fehlt. Ohne OCR-Text bleiben die Daten unverändert.
5. **Prompt-Injection-Muster** (`semantic/engine.py`): Eine „4“ hinter „rate/score/bewerte“ zählt nur als
   alleinstehende Zahl, nicht in „76.4 %“. Anlass: Der OCR-Text von GPT.pdf S. 13 („Average response rate: 76.4%“)
   machte das Item sonst `inconclusive`.

Nicht umgesetzt (offen, Abschnitt Folgen): UND-08-S1 und OPE-05-S1 (Rubriken), UND-04-D1 (Abkürzungen),
PER-17-S1 (Stichprobe trifft die Farbsignale auf S. 9 nicht), eine eigene Belegklasse für heuristische D-Regeln.

## Validierung (2026-11-16)

Daten: `docs/validation/false-positives-2026-11-16/`.

- **Unit-Tests mit Gegenfall** (`tests/test_false_positives.py`, `test_injection_pattern_keeps_instructions_but_not_decimal_numbers`):
  jede Änderung mit einem Fall, der weiter ein Fehler sein muss, und einem, der es nicht mehr sein darf; 11
  Injektionssätze werden weiter erkannt, 7 harmlose nicht.
- **55 Dateien alt gegen neu** (remedierte Test Files aus zwei Läufen, Batch-Ausgaben vom 15. und 16. 11., die
  Originale, 13 Fixtures; ohne veraPDF): 0 Änderungen in allen anderen D-Regeln. PER-11-D2: 15 Fehler entfernt (alle
  Gleichungsnummern auf GPT S. 6), 0 neue. PER-04-D2: 4 entfernt (jeweils die zweite „Figure N.“-Zeile einer
  Abbildung mit getaggter Caption), 0 neue. UND-09-D1: `full_name` wird bestanden; `enable_ocr` und `enable_alt` bleiben
  Fehler mit der Begründung „Pflicht markiert, sichtbar optional“; `preferred_output` bleibt Fehler. T der GPT-Ausgaben
  +0,02; kein Status ändert sich.
- **Mutationstests** der Suite: unverändert bestanden (pdfeval 129 Tests).
- **Semantisch** (DeepSeek-V4-Flash über uniGPT, `quick`, ein Lauf): GPT.pdf-Ausgabe Q 0,896 → 0,915, T 0,937 → 0,960,
  S 0,855 → 0,871; PER-03 bestanden (S. 13: 0 → 4, „vollständige Information als getaggter OCR-Text zugänglich“),
  PER-04 bestanden; Status weiter `baseline_not_met` (UND-09). Gegenprobe PerEpi (keine OCR-Seite): Q, T, S, Status und
  alle Anforderungen unverändert.

## Nachtrag (2026-11-16, Katalog 1.5.0): nummerierte Überschriften in PER-11-D2 1.3.0

- **Befund:** In info_plagiate drückten „1. Was ist ein Plagiat?“ … (korrekt als H2 getaggt) PER-11-D2 auf 0.
- **Entscheidung:** Eine Zeile mit Nummer in einem Überschriftenelement zählt nicht als fehlende Liste, wenn das
  Element höchstens 80 Zeichen hat, nicht auf „,“, „;“ oder „.“ endet und nach der Nummer nicht klein weitergeht.
- **Validierung:** Ein erster Entwurf ohne diese Bedingungen hätte in der `baseline`-Ausgabe von db2522 echte Fehler
  versteckt (als H5 getaggte Listenpunkte wie „2. 1,40 € Beitrag …,“, „5. Ein Rechtsanspruch … besteht nicht.“); er
  wurde zweimal verschärft. Endstand über 55 Dateien: 14 Fehlalarme entfernt (nur kurze nummerierte Überschriften), 0
  neue Fehler, keine andere Regel verändert, ein Statuswechsel (info_plagiate ohne KI: `baseline_not_met` →
  `baseline_incomplete`). Tests in `tests/test_false_positives.py` mit Gegenfällen.

## Folgen und Grenzen

- In älteren Ausgaben mit vertauschter Caption (Titel als Caption, Unterschrift als P) wird die Unterschrift jetzt
  ebenfalls nicht mehr gemeldet; die Abbildung hat dort eine getaggte Caption, aber die falsche Zeile.
- PER-11-D2 erkennt Gleichungsnummern nur über die Tags; in ungetaggten Dokumenten bleiben sie mögliche Fehlalarme.
- Die Zeilenzuordnung in UND-09-D1 erfasst Beschriftungen in derselben Zeile, nicht über dem Feld.
- Der Nutzen ist an einem synthetischen Dokument gezeigt; auf den übrigen Test Files ändert sich nichts.
