# Testdaten (nur Eingabedateien)

| Datei | Herkunft | Zweck |
|---|---|---|
| `tagged_report.pdf`, `tagged_preserve.pdf`, `scanned_ocr_tagged.pdf` | Ausgaben eines separaten Remediation-Prototyps im selben Repository (`../examples/`) | reale getaggte Eingaben; **keine Code-Abhängigkeit** |
| `untagged_report.pdf`, `untagged_two_column.pdf`, `scanned_untagged.pdf` | synthetische reportlab-Fixtures (`../fixtures/pilot`) | ungetaggte bzw. gescannte Eingaben |
| `built_good.pdf` | `pdfeval.validation.builder` | getaggte Referenz aus diesem Framework |

Die meisten Testdokumente erzeugt die Testsuite selbst (`tests/conftest.py`: Builder-Spezifikationen und Mutationen).
