# ADR-0021: Artefakt-Text außerhalb der sichtbaren Seite ist kein Inhalt (Katalog 1.12.0)

**Status:** angenommen (2026-11-21) · Katalog 1.11.0 → 1.12.0 · PER-03-D2 1.1.0, PER-19-D1 1.1.0, PER-19-D3 1.2.0,
UND-03-D1 1.2.0

## Kontext

Im Batch des Autors (44 Dateien, 2026-11-21) lagen `01030000000027`–`030.pdf` bei Q = 0,40. Diese Buchauszüge
enthalten Text, der vollständig außerhalb der CropBox gezeichnet ist (Reste des Satzspiegels des ganzen Buchs).
pdfa11y markiert ihn als Layout-Artefakt (D51). pdfeval zählte ihn trotzdem als extrahierten, aber verborgenen
Fließtext und wertete das als Fehler der Textwiedergabe (Blocker PER-19).

## Entscheidung

- `facts.py`: Eine Glyphe, die als Artefakt markiert ist und vollständig außerhalb des sichtbaren Seitenbereichs
  (CropBox innerhalb der MediaBox) liegt, wird weder als gezeigter noch als gelesener Text gezählt (ISO 32000-1:
  Inhalt außerhalb der CropBox wird nicht dargestellt).
- Betroffen sind PER-03-D2, PER-19-D1, PER-19-D3 (OCR-Abgleich) und UND-03-D1.
- Getaggter Text außerhalb der Seite bleibt ein Befund.

## Validierung (2026-11-21)

Neubewertung der alten Ausgaben mit Katalog 1.12.0 (DeepSeek-V4-Flash über uniGPT, `quick`, ein Lauf;
`tests/Technology Testing/benchmark/results/e23_batch44/` im Repository): 027 und 028 bestehen alle deterministischen
Prüfungen, Q von 0,40 auf über 0,9. 029/030 blieben bei 0,40 wegen ihrer TeX-Mathematikschriften (später pdfa11y D75).
Test: `tests/test_offpage_and_link_context.py`.

## Folgen

- Die Korrektur ändert die Messung, nicht die PDFs. Im Vergleich „alte PDFs, korrigiertes pdfeval“ ist ihr Anteil
  getrennt ausgewiesen (36 → 34 Dateien nicht erfüllt, Q 0,862 → 0,891, zusammen mit ADR-0022).
- Ergebnisse mit Katalog ≤ 1.11.0 bleiben mit ihrer Version gültig.
