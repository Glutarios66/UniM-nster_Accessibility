# ADR-0001: Eigenständiges Python-Paket, direkte PDF-Objektprüfung

**Status:** angenommen

**Kontext:** Das Framework muss jedes beliebige PDF prüfen und darf von keinem Remediation-System abhängen (Kapitel 4 ist ausgeschlossen).

**Entscheidung:**
- `pdfeval` ist ein eigenes uv-Projekt mit eigener `pyproject.toml` und eigenem Lockfile. Es importiert nichts aus anderen Paketen des Repositories.
- **pikepdf** (MPL-2.0) liest die PDF-Objekte: Strukturbaum, RoleMap/Namespaces, ParentTree, Annotationen, Formulare, Aktionen und Metadaten.
- **pdfminer.six** (MIT) interpretiert die Content Streams: Glyphen mit MCID, Artefaktstatus, Füllfarbe und Rendermodus.
- **pypdfium2** (Apache/BSD) rendert die Seiten für Kontrast, Integrität und GenAI-Eingaben.
- **Tesseract** und **veraPDF** laufen als externe Prozesse.

**Konsequenzen:**
- Keine AGPL-Abhängigkeit.
- Die Prüfungen sind unabhängig vom Erzeuger nachvollziehbar.
- Vier externe Komponenten müssen versioniert berichtet werden; der Bericht enthält dafür `methodology.versions`.

Einige Testdaten in `tests/data` stammen aus einem anderen Werkzeug (siehe `tests/data/README.md`). Sie sind reine Eingabedateien, keine Code-Abhängigkeit.
