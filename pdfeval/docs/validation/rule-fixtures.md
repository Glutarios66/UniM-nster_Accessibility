# Regel-Fixtures (deterministische Regeln)

Automatisch geprüft in `tests/test_rules.py`. Dokumente: Builder-Spezifikationen in `tests/conftest.py` (`good`, `minimal`, `untagged`, `defects`, `german_en`, `various`, `long`, `long_no_outline`), Mutationen `mut_*` von `good`, sowie `scanned`, `scanned_ocr`, `tagged_report` aus `tests/data`.

| Regel | pass | fail | N/A | nur manuell (inconclusive) |
|---|---|---|---|---|
| OPE-01-D1 Interaktive Elemente sind im Strukturbaum erreichbar | good | untagged | minimal |  |
| OPE-01-D2 Keine ableitbaren Tastaturfallen in Skripten | – | – | good | defects |
| OPE-02-D1 Keine unkontrollierten Zeitvorgaben oder Bewegungen | – | defects | good |  |
| OPE-03-D1 Blitzende Inhalte | – | – | good | defects |
| OPE-04-D1 Titel in Metadaten vorhanden und wird angezeigt | good | untagged | – |  |
| OPE-04-D2 Titel ist kein Platzhalter | good | various | untagged |  |
| OPE-05-D1 Lesezeichen oder Inhaltsverzeichnis ab konfigurierter Seitenzahl | long | long_no_outline | good |  |
| OPE-05-D2 Lesezeichenziele sind gültig | good | – | minimal |  |
| OPE-05-D3 Seitenlabels sind gültig | – | – | good |  |
| OPE-07-D1 Links sind als Link-Element mit Annotation im Baum | good | untagged | minimal |  |
| OPE-07-D2 Linkziele sind gültig | good | various | minimal |  |
| OPE-08-D1 Tab-Reihenfolge folgt der Struktur | good | mut_tabs_removed | minimal |  |
| OPE-09-D1 Keine ausschließlich zeiger-/gestenbasierte Bedienung | good | – | minimal |  |
| OPE-10-D1 Zielgröße interaktiver Elemente (WCAG 2.5.8) | good | defects | minimal |  |
| PER-01-D1 Figure-Elemente haben einen inhaltlichen Alternativtext | good | mut_alt_removed | minimal |  |
| PER-03-D1 Aller gezeichneter Inhalt ist getaggt oder als Artefakt gekennzeichnet | good | mut_artifact_untagged | – |  |
| PER-03-D2 Artefakte sind korrekt gekennzeichnet und nicht verschachtelt | good | mut_content_as_artifact | untagged |  |
| PER-04-D1 Caption-Elemente sind korrekt platziert | good | mut_caption_misplaced | minimal |  |
| PER-04-D2 Sichtbare Bild- und Tabellenunterschriften sind als Caption getaggt | good | untagged | minimal |  |
| PER-05-D1 Eingebettete Medien haben eine Textalternative | – | defects | good | various |
| PER-06-D1 Structure Tree vorhanden und Dokument als getaggt markiert | good | untagged | – |  |
| PER-06-D2 Strukturtypen sind gültig oder korrekt rollengemappt | good | mut_roles_nonstandard | untagged |  |
| PER-06-D3 MCID- und ParentTree-Integrität | good | mut_parenttree_broken | untagged |  |
| PER-06-D4 Strukturbaum ist wohlgeformt | good | mut_empty_element | untagged |  |
| PER-07-D1 Gruppierungselemente sind gültig verwendet | tagged_report | – | minimal |  |
| PER-08-D1 Überschriftenhierarchie ohne ungültige Sprünge | good | mut_heading_skip | untagged |  |
| PER-08-D2 Visuell erkennbare Überschriften sind als Überschrift getaggt | good | untagged | – |  |
| PER-09-D1 Aller echte Inhalt ist über den Baum erreichbar, genau einmal | good | defects | untagged |  |
| PER-09-D2 Strukturreihenfolge ist mit der geometrischen Anordnung plausibel | good | mut_tree_reversed | untagged |  |
| PER-10-D1 Fließtext ist in P-Elementen strukturiert | good | mut_empty_element | untagged |  |
| PER-11-D1 Listenstruktur ist gültig | good | mut_listnumbering_removed | minimal |  |
| PER-11-D2 Sichtbare Listen sind als Listen getaggt | good | untagged | minimal |  |
| PER-12-D1 ContinuedList/ContinuedFrom-Referenzen sind gültig | – | – | good |  |
| PER-13-D1 Tabellen sind strukturell gültig und regelmäßig | good | – | minimal |  |
| PER-13-D2 Kopfzellen sind vorhanden und zuordenbar | good | mut_th_to_td | minimal |  |
| PER-14-D1 Formula-Elemente haben MathML oder eine Textalternative | – | – | good |  |
| PER-14-D2 Mathematischer Satz ist als Formula getaggt | – | – | good |  |
| PER-16-D1 Keine erzwungene, inhaltlich unbegründete Ausrichtung | good | – | – |  |
| PER-16-D2 Zweck von Formularfeldern ist programmatisch bestimmbar | good | defects | minimal |  |
| PER-17-D1 Keine Textauszeichnung, die sich nur durch Farbe unterscheidet | good | – | minimal | defects |
| PER-18-D1 Textkontrast erfüllt WCAG 1.4.3 | good | various | – |  |
| PER-18-D2 Nicht-Text-Kontrast grafischer Objekte erfüllt WCAG 1.4.11 | – | – | good |  |
| PER-19-D1 Alle verwendeten Zeichen haben eine Unicode-Abbildung | good | mut_unicode_destroyed | – |  |
| PER-19-D2 Seiten mit Bildinhalt haben eine Textschicht | scanned_ocr | scanned | good |  |
| PER-19-D3 Extrahierbarer Text entspricht dem Seitenbild (OCR-Abgleich) | good | mut_unicode_destroyed | scanned |  |
| PER-20-D1 Voraussetzungen für Reflow und alternative Darstellung | good | untagged | scanned |  |
| PER-21-D1 Keine automatisch startenden Medien oder Hover-Aktionen | various | defects | good |  |
| ROB-01-D1 Widgets haben programmatisch bestimmbaren Namen, Rolle und Wert | good | defects | minimal |  |
| ROB-02-D1 Dynamische Änderungen | – | – | minimal | defects |
| UND-01-D1 Dokumentsprache ist gesetzt und gültig | good | untagged | – |  |
| UND-01-D2 Dokumentsprache stimmt mit der erkannten Sprache überein | good | mut_lang_wrong | untagged |  |
| UND-01-D3 Anderssprachige Passagen sind ausgezeichnet | good | german_en | untagged |  |
| UND-03-D1 Keine verlorenen oder zerlegten Zeichen | good | mut_unicode_destroyed | scanned |  |
| UND-04-D1 Abkürzungen haben eine Langform | minimal | good | – |  |
| UND-07-D1 Keine unerwarteten Kontextwechsel bei Öffnen, Fokus oder Eingabe | – | defects | good |  |
| UND-08-D1 Formularfelder haben Labels und Strukturbezug | good | defects | minimal |  |
| UND-09-D1 Pflichtfelder und Validierungen sind benannt | various | defects | good |  |
| UND-10-D1 Wiederholte Eingabe und Authentifizierung | – | – | good | defects |

## Nicht konstruierte Fälle (–) und Begründung

- **PER-05-D1 pass, PER-16-D1 fail, PER-17-D1 fail, OPE-03-D1, UND-10-D1, ROB-02-D1, OPE-01-D2:** Bei vorhandenem Prüfgegenstand liefern diese Regeln absichtlich `inconclusive`, weil Untertitel, Begründung einer Ausrichtung, farbliche Bedeutung, Blitzfrequenz, Authentifizierungslogik oder Laufzeitverhalten nicht statisch entscheidbar sind. Geprüft wird, dass sie dann **nicht** `pass` melden.
- **PER-07-D1 fail, PER-13-D1 fail:** Der Builder erzeugt keine Gruppierung innerhalb von P und keine unregelmäßigen Tabellen. Die Logik ist über Unit-Ebene und reale Dokumente abgedeckt, ein Fixture fehlt (offener Punkt).
- **PER-12-D1, PER-14-D1/D2, PER-18-D2, OPE-05-D3:** Der Builder unterstützt ContinuedList, Formula/MathML, Vektor-Figuren und PageLabels nicht. Getestet ist nur N/A; PER-14-D2 schlägt im realen arXiv-Dokument an.
- **OPE-02-D1 pass, OPE-09-D1 fail, UND-07-D1 pass:** Fixtures für steuerbare Zeitvorgaben, reine Zeigeraktionen und unkritische Öffnen-Aktionen fehlen (offener Punkt).
- **Validator-Regeln `*-V1`:** in `test_validator_rules` (pass, fail und inconclusive ohne veraPDF).
