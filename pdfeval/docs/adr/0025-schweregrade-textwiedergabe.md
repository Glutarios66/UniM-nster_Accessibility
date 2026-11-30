# ADR-0025: Schweregrade Minor/Major/Critical in PER-19-S1; Blocker streng nur für D-Regeln (Katalog 2.1.0, Bewertung 1.6.0)

**Status:** angenommen (2026-11-22) · Katalog 2.0.0 → 2.1.0 · PER-19-S1 1.2.0 → 1.3.0 · Bewertungskonfiguration
1.5.0 → 1.6.0

## Kontext

PER-19-S1 gab für OCR-Fehler Punkte ohne Unterschied, ob ein Tippfehler („Energieauswels“) oder ein falscher Betrag
vorlag. Der Mittelwert über die Stichprobe konnte einen falschen Betrag verdecken (1 + 4 + 4 von 12 = 0,75, bestanden).
Umgekehrt machte die strenge Blockerregel (jeder Fehler einer Blocker-Regel = nicht erfüllt) schon geringe OCR-Fehler
zum K.-o.-Kriterium. Die Einteilung stammt vom Autor (2026-11-22):

| Stufe | Bedeutung | Beispiel des Autors |
|---|---|---|
| 1 – Minor | einzelne Zeichen/Wörter falsch, Bedeutung bleibt erhalten | „Energieauswels“ |
| 2 – Major | Bedeutung verändert oder ganzer Absatz schwer verständlich | wichtiger Absatz voller OCR-Fehler |
| 3 – Critical | wesentliche Information fehlt oder ist falsch und kann zu einer falschen Entscheidung führen | 670 € als 870 € erkannt |

## Entscheidung

- **Rubrik PER-19-S1 1.3.0:** Punkte je Seite nach dem schwersten Fehler: 4 keine Fehler, 3 nur Minor, 2 mindestens
  ein Major, 0–1 Critical (Betrag, Zahl, Datum, Frist, Name, Verneinung, §-Verweis falsch oder fehlend; Text weitgehend
  fehlend = 0). Das Modell nennt die Stufe am Anfang der Begründung.
- **Gestrichener Text:** In der Eingabe sind durchgestrichene Zeilen (Erkennung aus ADR-0023) mit „[im Bild
  durchgestrichen]“ markiert, zusammen mit der Angabe, ob das PDF sie als gestrichen auszeichnet. Fehler in
  gekennzeichnetem gestrichenem Text zählen höchstens als Minor; nicht gekennzeichneter gestrichener Text ist Major.
- **Verrechnung:** neue Regeloption `critical_max_score` (PER-19-S1: 1). Ein Item mit Median ≤ diesem Wert ist ein
  kritischer Befund; die Regel scheitert dann unabhängig vom Mittelwert, und die Anforderung ist nicht erfüllt (für
  jede Anforderung, nicht nur Blocker).
- **Blocker (Bewertung 1.6.0):** `strict_blockers: deterministic`: Bei PER-06/PER-19 macht jeder Fehler einer
  **D-Regel** die Anforderung nicht erfüllt; S-Regeln werden abgestuft (Minor/Major), kritische S-Befunde sind immer
  nicht erfüllt. Der Deckel Q = 0,40 gilt wie bisher nur für fehlgeschlagene D-Regeln der Blocker.

## Validierung (2026-11-22)

Mietvertrag, dieselbe Ausgabe (`run-2edf413b6e9e`), neu bewertet (DeepSeek-V4-Flash über uniGPT, `quick`, 4 neue
Aufrufe, Rest aus dem Cache): S. 1 Minor (Sternchen als „火“), S. 12 Minor (Fehler im gekennzeichneten gestrichenen
Hinweis), S. 31 Minor („Energieauswels“, „Selte“). PER-19-S1 0,67 (nicht bestanden) → 0,75 (bestanden), Q 0,88 →
0,89, Status „Core Requirements nicht erfüllt“ → „weitgehend erfüllt“. pdfeval 154 Tests.

## Folgen

- **Critical ist nicht an einem echten Fall geprüft:** Im Mietvertrag kam kein falscher Betrag vor; die Verrechnung
  ist nur mit simulierten Bewertungen getestet.
- Die Eingabe je Seite ist auf 4000 Zeichen begrenzt; auf langen Seiten sieht das Modell nicht den ganzen Text.
- Ergebnisse vor 2.1.0/1.6.0 sind im Status nicht vergleichbar.
