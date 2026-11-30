# ADR-0022: OPE-07-S1 bewertet den Linkzweck im Kontext nach WCAG 2.4.4 (Katalog 1.12.0)

**Status:** angenommen (2026-11-21) · Katalog 1.11.0 → 1.12.0 · OPE-07-S1 1.0.0 → 1.1.0

## Kontext

OPE-07 beruft sich auf WCAG 2.2 SC 2.4.4 (Link Purpose, In Context). Danach genügt es, wenn sich der Zweck aus dem
Linktext zusammen mit seinem programmatisch bestimmten Kontext ergibt (Satz, Absatz, Listeneintrag, Tabellenzelle).
Die Rubrik von OPE-07-S1 verlangte mehr: Ein Fußnotenlink „18“, dessen Zweck aus dem umgebenden Satz klar ist, galt
als nicht bestanden. Das Modell sah außerdem nur den Linktext.

## Entscheidung

- Rubrik an SC 2.4.4 ausgerichtet: Zweck aus Linktext plus programmatischem Kontext eindeutig = 3 (besteht), aus dem
  Linktext allein eindeutig (SC 2.4.9) = 4.
- Eingabe: zu jedem Link der Text des nächsten Blockelements darüber (P, LBody, TD, Note, …), auf ± `width` Zeichen
  um den Link gekürzt (`semantic/inputs.py`).

## Validierung (2026-11-21)

Batch des Autors (44 Dateien), alte Ausgaben neu bewertet: Dateien mit OPE-07 nicht erfüllt 16 → 12 (zusammen mit
den deterministischen Linkregeln; die übrigen 12 gingen mit pdfa11y D67 auf 0). Rohdaten:
`tests/Technology Testing/benchmark/results/e23_batch44/`. Test: `tests/test_offpage_and_link_context.py`.

## Folgen

- Die Auslegung wurde dem Autor zur Bestätigung vorgelegt („Bitte prüfe, ob du diese Auslegung so mitträgst“); eine
  ausdrückliche Bestätigung ist nicht festgehalten.
- Ergebnisse mit OPE-07-S1 1.0.0 sind strenger als WCAG 2.4.4 und nicht direkt vergleichbar.
