# Abgleich eigener Prüfungen mit veraPDF 1.30 (Profil `ua2`)

**Datengrundlage:** 34 Dokumente: 5 Builder-Fixtures, 21 Mutationen, `tagged_report`, `scanned`, BMUV-Handbuch, arXiv 1706.03762 und die Masterarbeit (v55). Je Anforderung mit Validator-Regel wird der Status der eigenen D-Regeln (ohne `-V1`) mit dem der Validator-Regel `-V1` verglichen. Die vollständige Tabelle steht in `validator-comparison-table.md`; neu erzeugen mit `bash out/final_runs.sh`.

Die meisten Abweichungen haben eine von drei Ursachen:
- Die eigenen Regeln prüfen etwas, das veraPDF nicht prüft.
- veraPDF prüft normative Details, die Tabelle 3 nicht verlangt.
- Die Zählweise von N/A unterscheidet sich.

| Anforderung | Abweichung (eigen/veraPDF) | Erklärung | Bewertung |
|---|---|---|---|
| PER-01 | fail/pass (`alt_placeholder`) | veraPDF prüft nur, ob Alt oder ActualText vorhanden ist. `"image"` besteht dort, scheitert aber an der eigenen Platzhalterprüfung. | eigene Prüfung strenger, gewollt |
| PER-03 | fail/pass (`content_as_artifact`) | Verborgener Fließtext wird nur von der eigenen Heuristik PER-03-D2 erkannt. | eigene Heuristik ergänzt veraPDF |
| PER-03 | pass/fail (`parenttree_broken`) | veraPDF kann MCIDs ohne ParentTree keinem Element zuordnen und meldet den Inhalt als „nicht echt“. Die eigene PER-03-D1 prüft nur das Marked Content; der Fehler erscheint in PER-06-D3. | gleicher Fehler, andere Anforderung |
| PER-06 | fail/pass (`empty_element`, `mcid_dangling`, `parenttree_broken`) | veraPDF prüft weder leere Elemente noch MCID↔ParentTree-Konsistenz. | **Lücke des Validators**; eigene Prüfung notwendig |
| PER-06 | pass/fail (`tagged_report`, BMUV) | ISO 14289-2 8.2.5.2 Test 2 verlangt für Document den PDF-2.0-Namespace. PER-06-D4 akzeptiert Document ohne Namespace. | normative Detailregel; über V1 trotzdem in T enthalten |
| PER-07 | not_applicable/pass | veraPDF prüft das Containment auch ohne Gruppierungselemente (bestandene Prüfungen an Document); PER-07-D1 ist ohne Gruppierung N/A. | Zählweise |
| PER-08 | fail/pass | Übersprungene Ebenen und ungetaggte visuelle Überschriften prüft veraPDF nicht (PDF/UA-2 verlangt keine lückenlose Hierarchie). | eigene Prüfung gemäß Tabelle 3 (WCAG 1.3.1, 2.4.6) |
| PER-11 | fail/not_applicable | Ungetaggte, sichtbare Listen erkennt nur die Heuristik PER-11-D2. | eigene Heuristik |
| PER-11 | fail/pass (BMUV) | Verschachtelte L mit Lbl-Kindern ohne `ListNumbering`. Per Objektinspektion bestätigt (`1827 0 R`: `/S /L`, kein `/A`, LI enthalten `/Lbl`). veraPDF meldet 8.2.5.25-1 für diese PDF-1.4-Datei nicht. | **mögliche Validator-Lücke**, an veraPDF melden |
| PER-13 | fail/pass (`th_to_td`) | 8.2.5.26 greift nur, *wenn* Kopfzellen existieren. Eine Tabelle ganz ohne TH besteht veraPDF; PER-13-D2 verlangt mindestens eine TH. | eigene Prüfung strenger (WCAG 1.3.1) |
| PER-14 | fail/not_applicable (arXiv) | Mathematikschriften ohne Formula-Tag findet nur die Heuristik PER-14-D2. | eigene Heuristik |
| PER-19 | pass/fail (Builder-Dokumente) | 8.4.5.5.1 verlangt eingebettete Schriften; der Builder nutzt Helvetica ohne Einbettung. Die eigenen Regeln prüfen Unicode-Abbildung und OCR-Übereinstimmung, wie es Tabelle 3 für PER-19 vorgibt. | Prüfgegenstand verschieden; Einbettung fließt über V1 ein |
| OPE-05 | pass/fail | 8.8 verlangt Strukturziele für interne Ziele; Lesezeichen mit Seitenzielen bestehen OPE-05-D2. | normative Detailregel |
| OPE-07 | fail/pass (ungetaggte Dokumente, `link_untagged`) | veraPDF bewertet 8.2.5.20 für Links ohne Strukturbezug nicht als Fehler. OPE-07-D1 verlangt Link und OBJR. | eigene Prüfung strenger |
| ROB-01 | fail/pass (`defects`) | Die eigene Prüfung verlangt einen zugänglichen Namen (/TU oder Alt) für jedes Feld; veraPDF verlangt das nur ohne Label. | Prüfgegenstand verschieden |
| UND-01 | fail/pass (`lang_wrong`, `german_en`) | veraPDF prüft nur die Syntax von /Lang, nicht ob sie zur Textsprache passt. | eigene Prüfung notwendig |
| UND-08 | pass/fail | 8.10.2.3 verlangt `/Contents` am Widget, wenn kein Label existiert. Tabelle 3 nennt `/TU`; die eigene Regel folgt Tabelle 3. | Diskrepanz Tabelle 3 ↔ Norm, siehe `catalog-discrepancies.md` |

**Folgerung:** Keine der beiden Prüfquellen ersetzt die andere.
- Die eigenen Prüfungen decken Integritäts-, Hierarchie-, Sprach- und Platzhalterfehler auf, die veraPDF nicht sieht. Mutationen: 42 von 43 erkannt gegenüber 19 durch veraPDF.
- veraPDF deckt normative Detailregeln ab (Namespaces, Strukturziele, Fonteinbettung, Containment), die nicht eigens implementiert sind.
- Deshalb fließen beide als getrennte D-Regeln in T ein. Eine Abweichung wird nicht aufgelöst, sondern in beiden Regeln sichtbar berichtet.
