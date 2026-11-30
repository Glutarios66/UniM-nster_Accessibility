# ADR-0027: Core und Supplemental Requirements nach WCAG 3 (Katalog 2.0.0)

**Status:** angenommen (2026-11-22, Vorgabe des Autors für die Thesis) · Katalog 1.14.0 → 2.0.0

## Kontext

Die Anforderungen waren in 37 Basis- und 6 Zusatzanforderungen eingeteilt. Der Autor hat die Einteilung an den
Begriffen des WCAG-3-Entwurfs ausgerichtet und festgelegt, welche Anforderungen nicht mehr zum Kern gehören.

## Entscheidung

- Bezeichnungen: **Core Requirements** statt Basisanforderungen, **Supplemental Requirements** statt
  Zusatzanforderungen (Bericht, `pdfa11y process`, README, `ANLEITUNG.md`). Die internen Statusnamen
  (`baseline_not_met` usw.) bleiben, damit API und gespeicherte Berichte weiter funktionieren.
- Von core nach supplemental: PER-04, PER-11, PER-13, OPE-02, OPE-05, OPE-06, OPE-10, UND-07, UND-10. Die bisherigen
  Zusatzanforderungen bleiben supplemental. Ergebnis: **28 core, 15 supplemental**.
- Die 27 Regeln dieser Anforderungen sind mitgezogen; der Katalog prüft beim Laden, dass jede Regel dieselbe Stufe hat
  wie ihre Anforderung.
- Gewichte unverändert (core 3, supplemental 1).

## Validierung (2026-11-22)

Letzter Mietvertrag-Bericht ohne neue KI-Aufrufe neu berechnet (die alte Einstufung ergibt exakt die Werte des
Berichts): T 0,9945 → 0,9978, S 0,7665 → 0,7964, Q 0,8805 → 0,8971; Status bleibt „Core Requirements nicht erfüllt“
(PER-02, PER-08 mit Einzelmängeln, PER-18, PER-19; PER-10 unentschieden).

## Folgen

- Gewichte und Konformitätsstatus hängen von der Stufe ab: Ergebnisse vor 2.0.0 sind in T, S, Q und Status nicht
  direkt vergleichbar. Kapitel 5 der Thesis wurde mit Katalog 1.5.0 und 37 Core Requirements gemessen.
- Die Einstufung in Tabelle 3 der Thesis (Kapitel 2/3) liegt nicht in diesem Repository und muss dort angepasst werden.
- Keine offizielle WCAG-3-Konformität: Der Entwurf legt für PDF keine Einstufung fest; die Zuordnung ist eine
  Festlegung dieser Arbeit.
