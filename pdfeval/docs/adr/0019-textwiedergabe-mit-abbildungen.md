# ADR-0019: PER-19-S1 kennt die getaggten Abbildungen (Katalog 1.9.0)

**Status:** angenommen (2026-11-21) · Katalog 1.8.0 → 1.9.0 · PER-19-S1 1.0.0 → 1.1.0, Prompt 1.0 → 1.2 (1.1 war ein
verworfener Entwurf)

## Kontext

PER-19-S1 („Text der Seite ist korrekt und vollständig extrahierbar“) gab dem Modell das Seitenbild und den
extrahierten Text. Bei `01030000000100.pdf` (pdfa11y hybrid, Lauf des Autors am 2026-11-21) sind die beiden
Balkendiagramme **ein Rasterbild** (0 Textzeichen im Bildbereich). Die Abbildung ist als `Figure` getaggt, und ihr
Alternativtext nennt beide Diagramme und alle acht Werte. Das Modell bemängelte die fehlenden Achsen- und
Legendenbeschriftungen und vergab 2 (0,5). PER-19 wurde dadurch „nicht erfüllt“.

Text, der nur als Teil einer Grafik existiert, kann nicht extrahiert werden; er wird über den Alternativtext
wiedergegeben, und dessen Qualität prüfen PER-01/PER-02. Das Modell wusste aber nicht, welche Bereiche getaggte
Abbildungen mit Alternativtext sind.

## Entscheidung

- Die Eingabe enthält nach dem extrahierten Text die getaggten Abbildungen der Seite: Lage in Prozent der Seite (von
  oben links) und den Anfang des Alt (160 Zeichen, Kürzung markiert) oder „OHNE Alt/ActualText“.
- Der Hinweis an das Modell (vertrauenswürdiger Teil des Prompts) legt fest:
  - **abgedeckt:** Grafiktext in einer getaggten Abbildung MIT Alternativtext (Diagramm- und Achsenbeschriftungen,
    Legenden, Logos, Text in Fotos oder Schaubildern); die Qualität des Alt wird hier nicht bewertet;
  - **weiter bewertet:** (a) sichtbarer Text außerhalb solcher Abbildungen, (b) Text in Abbildungen OHNE Alt,
    (c) Abbildungen, die überwiegend aus Fließtext, Listen oder Tabellen bestehen (Bild von Text, WCAG 1.4.5), auch
    mit Alt, (d) Fehler im extrahierten Text selbst (zerstückelte Wörter, falsche Zeichen, Dopplungen).
- `expected_outcome` und `test_input` der Regel sind entsprechend ergänzt; die Rubrik bleibt unverändert.

## Validierung (2026-11-21)

Modell DeepSeek-V4-Flash über uniGPT, Temperatur 0, ein Lauf je Item. Rohdaten:
`tests/Technology Testing/benchmark/results/e19_running_line_per19.json` im Repository.

- **Alt gegen neu, nur PER-19-S1**, Seiten mit getaggten Abbildungen (höchstens 3 je Dokument) der neuesten
  pdfa11y-Ausgabe je Dokument in `out/batch_*`, dazu die Kontrolle `01030000000100` mit der Mutation `alt_removed`;
  26 Seiten:

  | Fassung | höher | gleich | niedriger | bestanden (Stufe ≥ 3) alt → neu | Credits |
  |---|---|---|---|---|---|
  | Entwurf Prompt 1.1 (nur „Text in Abbildung mit Alt ist abgedeckt“) | 12 | 13 | 1 | 19 → 25 | 0,0140 |
  | **Prompt 1.2 (mit (a)–(d))** | 10 | 14 | 2 | 19 → 23 | 0,0149 |

  - Der Entwurf 1.1 war zu nachsichtig: Auf `wissen_leben` S. 2 übersah er zerstückelte Wörter („I n“, „E ine“), die
    das alte Urteil genannt hatte. 1.2 nennt sie wieder (S. 2: 3 → 3; S. 3: 4 → 3, „I n“) und findet auf `lehrreich`
    S. 3 Trennfehler („eta-bliert“, 4 → 2).
  - Höher mit 1.2: `01030000000100` 2 → 4, `GPT` S. 5 2 → 4, `info_plagiate` S. 1 2 → 4 (Logo), PerEpi S. 9/10
    2/1 → 4 (Gantt-Diagramm und Schaubild aus Textkästen mit Alt), Logos und Fotos in `gesamt_mit_db2522`,
    Erstsemester. Die alten Begründungen nannten jeweils fehlenden Grafiktext.
  - Kontrolle ohne Alt: 2 → 2 („Beschriftungen fehlen, da die Abbildung ohne Alternativtext vorliegt“).
- **Auslöser end to end** (Ausgabe des Autors, mit Original, Katalog 1.9.0): PER-19-S1 0,5 → 1,0; verbleibender Grund
  für `baseline_not_met` ist allein der Titel (OPE-04, pdfa11y D58).
- Tests: `tests/test_semantic.py::test_text_image_lists_figures_with_alt_and_marks_missing_alt`.

## Folgen

- Ob eine Abbildung „Grafik mit Text“ oder „Bild von Text“ ist, entscheidet das Modell; die Grenze (Schaubild aus
  Textkästen gilt als Grafik) ist nicht deterministisch geprüft.
- Eine ganze Seite als Abbildung mit Alt fällt nicht unter diese Regel, solange die Seite weniger als 100 Zeichen
  extrahierten Text hat (keine Prüfposition); dafür sind die deterministischen OCR-Regeln von PER-19 zuständig.
- Ergebnisse mit Katalog ≤ 1.8.0 bleiben mit ihrer Version gültig, sind für PER-19-S1 aber nicht direkt vergleichbar.
- Ein Lauf je Item streut; die Einzelwerte sind Einzelurteile.
