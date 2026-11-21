# ADR-0020: PER-19-S1 kennt auch die getaggten Formeln (Katalog 1.10.0)

**Status:** angenommen (2026-11-21) · Katalog 1.9.0 → 1.10.0 · PER-19-S1 1.1.0 → 1.2.0, Prompt 1.2 → 1.3

## Kontext

In `01030000000111.pdf` sind drei abgesetzte Gleichungen als Pfade gezeichnet (keine Textzeichen). Nach pdfa11y D59
sind sie als `Formula` mit MathML und gesprochenem Alternativtext getaggt; PER-14 ist erfüllt. PER-19-S1 (ADR-0019)
gab dem Modell aber nur den extrahierten Text und die getaggten **Abbildungen**. Es meldete deshalb weiter: „die drei
mathematischen Gleichungen (1), (2) und (3) fehlen vollständig“ (0,5) – mit und ohne Formel-Tags gleich.

## Entscheidung

- `_figures_on_page` listet neben Figure auch Formula-Elemente der Seite („- Formel (Lage); Alt: …“ bzw. „OHNE
  Alt/ActualText“); Überschrift „Getaggte Abbildungen und Formeln dieser Seite“.
- Der Hinweis an das Modell nennt als abgedeckt zusätzlich „eine getaggte Formel MIT Alternativtext (ihre Zeichen sind
  oft nur gezeichnet und deshalb nicht extrahierbar)“. Die Regeln (a)–(d) aus ADR-0019 bleiben.
- `expected_outcome` und `test_input` ergänzt; Rubrik unverändert.

## Validierung (2026-11-21)

DeepSeek-V4-Flash über uniGPT, Temperatur 0, ein Lauf je Item. Rohdaten:
`tests/Technology Testing/benchmark/results/e20_glyph_run_formulas.json` im Repository.

- **Auslöser** (pdfa11y `baseline` mit und ohne D59, mit Original): PER-19-S1 ohne Formeln 0,5 (Kontrolle, „da keine
  getaggten Formeln mit Alternativtext vorhanden sind“), mit Formeln 1,0; Q 0,907 → 0,924.
- **Prompt 1.2 gegen 1.3**, nur PER-19-S1, alle Seiten mit Formula-Elementen (höchstens 3 je Dokument) der neuesten
  Ausgabe von GPT.pdf, arxiv_1706.03762.pdf, 01030000000030.pdf und 111 (6 Seiten): 111 2 → 4, GPT S. 6 (Formeln als
  Bilder) 2 → 4, die übrigen vier Seiten unverändert (4, 4, 3, 2). Echte Fehler bleiben benannt: arxiv S. 4
  „(cid:80)“ statt Summenzeichen, 030 S. 1 „¼“ statt „=“. 0,0067 Credits.
- Test: `tests/test_semantic.py::test_text_image_lists_formulas_with_alt`.

## Folgen

- Ob der Alt einer Formel richtig ist, prüft weiterhin PER-14-S1, nicht PER-19-S1.
- Gezeichnete Gleichungen, die gar nicht getaggt sind (als Artefakte verloren), erkennt nur PER-19-S1; keine
  deterministische Regel sieht sie (siehe L-EVAL-19 in `docs/limitations.md` des Repositorys).
- Ergebnisse mit Katalog ≤ 1.9.0 bleiben mit ihrer Version gültig.
