# Benchmark-Protokoll: Pipeline-Vergleich über den Gesamtkorpus

Version 1.0, festgelegt am 2026-11-07, **bevor** Ergebnisse dieses Benchmarks vorlagen. Änderungen nach Beginn der
Messungen stehen unten unter „Abweichungen“.

## Forschungsfragen

- F1: Welche Technologie ist je Verarbeitungsschritt die beste für `baseline`, `hybrid` und `preserve`?
- F2: Wo verbessert GenAI das Ergebnis messbar gegenüber konventionellen Verfahren, und wo nicht?
- F3: Wie nah kommt die automatische Auswahl (`auto`) der je Dokument besten Pipeline?

## Korpus

Definition in `corpus.yaml`. Dokumentfamilien bleiben zusammen, damit kein Geschwisterdokument Entwicklung und
Prüfung verbindet.

- **Entwicklung (dev):** Auswahl der Technologien und Router-Regeln.
- **Prüfung (holdout):** Nur für die Endkonfiguration. Hier wird nichts mehr verändert. Stellt sich dort ein Fehler
  heraus, wird er berichtet, und eine Korrektur ist eine dokumentierte Abweichung.
- **Kontrolle (control):** Fremd-remediierte Referenzen. Prüfen, ob `preserve` gute Dokumente nicht verschlechtert.
- **Abgeleitet:** Gescannte Fassungen (sauber/verrauscht) und PDF-2.0-Fassungen, die den Korpuslücken dienen. Der Text
  ist aus der digitalen Fassung bekannt.
- **Erweitert (extended, ohne KI):** Synthetische Fixtures und zwei weitere Dokumente. Für sie gilt die Freigabe für
  uniGPT nicht, deshalb nur deterministische Konfigurationen.

## Konfigurationen

Jede Konfiguration weicht in genau einem Faktor von ihrer Vergleichsbasis ab (`run_matrix.py`, `pipelines/`).

## Metriken

| Gruppe | Metrik | Quelle |
|---|---|---|
| Integrität | Seitenbild und sichtbare Wörter unverändert | pdfeval |
| Konformität | veraPDF: konform, verletzte Regeln, fehlgeschlagene Prüfungen | veraPDF 1.30, Profil nach PDF-Version |
| Anforderungen | T-Score (deterministisch), Status je Anforderung, Blocker | pdfeval |
| Semantik | S-Score und Q-Score | pdfeval, Bewerter DeepSeek-V4-Flash (`--depth quick`), erzeugt selbst nichts |
| Struktur gegen Referenz | Rollen-Makro-F1, Überschriften-F1, Lesereihenfolge (Wortfolge) gegen fremd getaggte Referenz | `score_reference.py` |
| Fach-Ground-Truth | OCR: Wort-F1, Umlaut-Recall; Formeln: T9; Fixtures: Manifest | Text der Digitalfassung, T9, `fixtures/manifest.json` |
| Effizienz | Laufzeit, Spitzen-RSS der Hauptprozesses, Credits | `/usr/bin/time -l`, Manifest |
| Robustheit | Abbruchquote, Status je Lauf | Manifest |

## Entscheidungsregeln

**Vergleich zweier Konfigurationen je Dokument (lexikografisch):**
1. Lauf erfolgreich und Integrität bestanden.
2. veraPDF-konform.
3. Weniger verletzte veraPDF-Regeln.
4. Höherer Q-Score, falls für beide berechnet, sonst höherer T-Score (Unterschiede < 0,005 gelten als gleich).
5. Höherer Referenzwert (Mittel aus Rollen-F1 und Lesereihenfolge), falls vorhanden (Unterschiede < 0,01 gelten als gleich).
6. Bei Gleichstand: geringere Kosten, dann geringere Laufzeit.

**Technologieauswahl je Schritt (dev):** Ein Kandidat ersetzt die Vergleichsbasis nur, wenn gilt:
- kein Dokument, auf dem er Schritt 1 oder 2 verschlechtert;
- er gewinnt nach der Regel oben auf mehr Dokumenten, als er verliert;
- Effizienz entscheidet nur bei Gleichstand in der Qualität (Ziel 1 ist Qualität, Ziel 2 Effizienz).

**GenAI gilt als messbar besser**, wenn ein Schritt in Abwesenheit des KI-Anteils (Ablation) auf den betroffenen
Dokumenten schlechter abschneidet, also nur der KI-Schritt den Unterschied erklärt.

**Auto (F3):** Oracle = je Dokument beste aus `baseline`, `hybrid`, `preserve` nach der Vergleichsregel. Bericht:
Trefferquote und Regret (Oracle-Wert minus Auto-Wert).

## Statistik

- Gepaarter, exakter Wilcoxon-Vorzeichen-Rang-Test auf Dokumentebene, dazu Median-Differenz und Bootstrap-95-%-KI
  (10 000 Stichproben, Seed 20261107). Bei n < 10 keine Signifikanzaussage, nur beschreibende Werte.
- GenAI läuft je Konfiguration einmal (siehe Abweichung 2). Die Schwankung wird nicht gemessen.

## Bedingungen

- Läufe seriell, nur ein Lauf gleichzeitig, damit die Zeiten vergleichbar sind. Stufen-Cache aus (`--no-cache`).
- Eingaben bleiben unverändert. Ausgaben unter `var/bench/` (von git ausgeschlossen, enthalten Dokumentinhalte).
- KI ausschließlich über uniGPT und nur für Test Files sowie deren abgeleitete Fassungen (Freigabe vom 2026-11-04).
- Kostendeckel: Reparatur 2,0 Credits gesamt, 0,30 je Lauf; Bewertung 2,5 Credits gesamt. Ein Überschreiten beendet
  die betreffenden Läufe und wird berichtet.

## Grenzen, die vorab feststehen

- Die Dokumente sind ein Gelegenheitskorpus, keine Zufallsstichprobe.
- Der Code wurde früher an einzelnen Test Files entwickelt. Die Holdout-Menge ist darum nicht „nie gesehen“, sondern
  „nicht zur Auswahl dieses Benchmarks genutzt“. Dokumente, an denen gezielt Fehler behoben wurden, liegen in dev.
- pdfeval stammt aus demselben Projekt. Unabhängig sind veraPDF und die Referenzmetriken.
- PAC läuft nur unter Windows und ist nicht Teil der Messung.

## Abweichungen

1. 2026-11-07, vor jeder Auswertung, auf Wunsch des Autors: Jedes Dokument zählt in den Hauptwerten genau einmal.
   Inhaltsgleiche Varianten (Scan- und PDF-2.0-Fassungen) gehen nicht in Mittelwerte, Siege oder Tests der Hauptanalyse
   ein. Sie werden nur als eigene Teiltests für OCR und PDF/UA-2 berichtet. Die Kontrollen dienen ausschließlich der
   Prüfung, dass `preserve` nichts verschlechtert. Die Fixtures `scanned_memo` und `tagged_memo` sind Varianten von
   `memo` und werden in der erweiterten Robustheitsauswertung als solche gekennzeichnet.
2. 2026-11-07, während der Dev-Matrix, vor jeder Auswertung, auf Wunsch des Autors: `hybrid` läuft einmal statt dreimal.
   Drei Läufe gibt es nur noch auf ausdrückliche Anforderung. Folge: Die KI-Schwankung ist in diesem Benchmark nicht
   gemessen, Unterschiede einzelner KI-Läufe können Zufall sein. Die pdfeval-Standardtiefe ist jetzt ebenfalls `quick`.
3. 2026-11-07, nach der Dev-Auswertung, vor dem Holdout: Für R1 (vorhandene Tags behalten) wird die Vergleichsregel nicht
   mechanisch angewendet. Sie würde `isced` wegen des höheren T-Scores dem Neuaufbau zuschlagen, der die 4 Tabellen des
   Dokuments als 70 P-Elemente schreibt. Der T-Score erkennt diesen Verlust nicht. Dasselbe Muster zeigt die fremde
   Referenz (Rollen-F1 `preserve` 0,90, Neuaufbau 0,60). Berichtet werden beide Sichten.
4. 2026-11-07, nach der Dev-Auswertung: Festgestellte Mängel wurden im Code behoben, die Dev-Läufe sind dadurch nicht mehr
   der aktuelle Stand: Tesseract-Textschicht, Fallback bei Abstürzen, Inhaltsverzeichnis im Neuaufbau, leere P und
   Kopfzellen in `preserve`. Die Endkonfiguration läuft deshalb zusätzlich auf dev (Vorher/Nachher). pdfeval blieb
   unverändert, bis auf die Standardtiefe aus Abweichung 2.
5. 2026-11-08, nach der Auswertung: Die Ground Truth der synthetischen Fixtures (`fixtures/manifest.json`) wurde den
   Läufen nicht übergeben; der Validator `ground_truth` meldet „no ground truth available“. Für den erweiterten Satz
   liegen deshalb nur veraPDF und T-Score vor. Zusätzlich, nicht vorab geplant und rein deterministisch: Die Kontrollen
   wurden gegen ihr eigenes Original als Referenz gemessen (`self_reference.json`). Auswertung: `final_analysis.py`.
