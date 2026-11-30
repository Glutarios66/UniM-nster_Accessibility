# ADR-0028: Kleinere versionierte Änderungen ohne eigenes ADR (Katalog 1.11.0, 1.13.0; Bewertung 1.5.0)

**Status:** angenommen (2026-11-21/22) · nachträglich gesammelt, damit jede Versionsänderung belegt ist

| Version | Änderung | Anlass | Prüfung |
|---|---|---|---|
| Katalog 1.11.0 | PER-20-D1 1.1.0: Text in einer Figure zählt nur dann als Fließtext, wenn er mindestens zwei ganze Sätze enthält | Diagrammbeschriftungen (Achsenwerte, Legende) über 200 Zeichen wurden in `01030000000038.pdf` als Fließtext gemeldet | auf 63 gespeicherten Ausgaben änderte sich nur 038 |
| Katalog 1.13.0 | PER-19-D2 1.1.0: eine fast weiße Bildseite (< 0,05 % dunkle Pixel) braucht keine Textschicht | leere Scan-Rückseiten im Mietvertrag (S. 5, 30, 32, 34) deckelten Q auf 0,40 | leere Seiten 0,000–0,003 %, spärlichste Textseite 2,8 %; PER-19 kein Blocker mehr, T ohne Deckel 0,97 |
| Katalog 1.13.0 | S-Regeln eines Dokuments laufen parallel (`PDFEVAL_AI_CONCURRENCY`, Standard 3; uniGPT erlaubt 4 je Schlüssel) | Laufzeit | Eingaben werden nacheinander gebaut, Ergebnisse in Katalogreihenfolge übernommen; Messung der Laufzeit nicht festgehalten |
| Bewertung 1.5.0 | `max_tokens_cap` 16 000: eine bei `max_tokens` abgeschnittene Antwort (`TruncatedReply`) wird mit doppelt so vielen Tokens wiederholt | abgeschnittene JSON-Antworten | Einzelfälle brechen auch bei 16 000 ab (Erstsemester, Mietvertrag; ADR-0026) |

Tests: in `tests/` der jeweiligen Prüfung (PER-20, PER-19-D2, Parallelität, Provider). Ergebnisse älterer Versionen
bleiben mit ihrer Versionsangabe gültig.
