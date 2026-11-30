# ADR-0023: Durchgestrichene Zeilen nicht im OCR-Abgleich; deutsches Tesseract-Modell (Katalog 1.14.0)

**Status:** angenommen (2026-11-21) · Katalog 1.13.0 → 1.14.0 · PER-19-D3 1.2.0 → 1.3.0

## Kontext

PER-19-D3 vergleicht die Textebene mit einer eigenen Tesseract-OCR des Seitenbilds. Tesseract lässt durchgestrichene
Zeilen weitgehend aus. Im Mietvertrag (`Mietvertrag.pdf`) zählten deshalb korrekt erkannte, aber gestrichene Klauseln
als „nicht gefunden“ (S. 18: 58 % gefundene Wörter). Zudem war nur das englische Tesseract-Modell installiert;
Umlaute fehlten.

## Entscheidung

- `checks/text.py::_struck_lines`: pdfeval erkennt durchgestrichene Zeilen mit eigenem Code im Seitenbild (Strich
  durch die Zeilenmitte) und nimmt sie aus dem Abgleich; der Befund nennt ihre Zahl („20 durchgestrichene Zeilen
  nicht verglichen“).
- Die Auszeichnung im PDF (pdfa11y D74, `TextDecorationType /LineThrough`) wird dafür bewusst **nicht** verwendet,
  damit die Bewertung unabhängig von pdfa11y bleibt.
- Tesseract nutzt `deu+eng`, wenn das deutsche Modell installiert ist (`deu.traineddata`, aus derselben Quelle wie das
  englische).

## Validierung (2026-11-21)

Mietvertrag S. 18: 58 % → 85 % gefundene Wörter. Test: `tests/test_struck_lines_and_title.py`.

## Folgen

- Mit dem deutschen Modell fallen PER-19-D3-Werte deutscher Dokumente höher aus; Werte vor 1.14.0 (Batch vom
  2026-11-21) sind nicht direkt vergleichbar.
- Die Erkennung gestrichener Zeilen dient auch der Markierung in der Eingabe von PER-19-S1 (ADR-0025).
