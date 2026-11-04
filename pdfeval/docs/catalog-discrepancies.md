# Unstimmigkeiten in Tabelle 3 (gemeldet, nicht korrigiert)

Grundlage: Masterarbeit Version „-55“, Tabelle 3. Die Normverweise wurden gegen die Regelprofile von veraPDF 1.30 geprüft (`PDFUA-2-ISO32005.xml`, `WTPDF-1-0-*.xml`). Der Normtext von ISO 14289-2 selbst lag nicht vor. Klauseln ohne veraPDF-Regel sind deshalb nicht widerlegt, sondern **nicht verifiziert**.

## A. Stufenregel vs. vorgegebene Stufe

Die Stufenregel des Auftrags lautet: Core, wenn WCAG 2.2 A/AA oder ein normativer PDF/UA-2-Bezug vorliegt; sonst Supplemental.

| ID | Vorgabe | Konflikt |
|---|---|---|
| PER-12 | Supplemental | verweist auf WCAG 2.2 **1.3.1 (A)** und normativ PDF/UA-2 8.2.5.25 → nach der Regel Core. Die Begründung „WTPDF-Reuse“ trägt nur für den WTPDF-Anteil. |
| UND-03 | Supplemental | normativer PDF/UA-2-Bezug **8.4** → nach der Regel Core |
| UND-04 | Supplemental | WCAG 3.1.4 ist AAA (→ Supplemental), aber zugleich normativ PDF/UA-2 **8.2** (→ Core); die Regel ist mehrdeutig |

Umsetzung: Die vorgegebene Stufe wird beibehalten, der Konflikt steht im Katalog (`discrepancies`) und in jedem Bericht.

## B. Klauselverweise, die im veraPDF-Profil nicht vorkommen

| ID | Verweis in Tabelle 3 | Befund |
|---|---|---|
| PER-01, PER-02 | PDF/UA-2 **8.5** | Keine Profilregel unter 8.5; die Figure-Regel liegt unter **8.2.5.28.2**. |
| PER-03 | PDF/UA-2 **8.3** | Die Artefaktregel liegt bei veraPDF unter **8.2.2** („Content that is not considered real shall be an artifact“). |
| PER-08 | PDF/UA-2 **8.2.5.5** | Keine Profilregel; 8.2.5.12 (H unzulässig) ist bestätigt. |
| OPE-05 | PDF/UA-2 **8.12** | Keine Profilregel; Navigationsregeln liegen unter 8.2.5.8 (TOCI) und **8.8** (Strukturziele). |
| PER-21, OPE-02, UND-07, UND-09, ROB-02 | PDF/UA-2 **8.13** | Keine Profilregel unter 8.13. |
| PER-19 | WCAG **1.4.5** (Images of Text) | Inhaltlich passt eher 1.3.1/1.1.1 für fehlende Textschicht; 1.4.5 betrifft Bilder von Text, wenn Text möglich wäre. Plausibel, aber erläuterungsbedürftig. |

Alle Punkte bitte gegen den Normtext von ISO 14289-2:2024 prüfen.

## C. Weitere Beobachtungen aus der Implementierung

- **PER-04:** Nach ISO/TS 32005 ist **Div** für die Eltern-Kind-Prüfung transparent. Eine Gruppierung `Div[Figure, Caption]` direkt unter Document verstößt daher gegen PDF/UA-2, obwohl sie intuitiv „zugeordnet“ wirkt. Die Regel PER-04-D1 folgt der Norm.
- **UND-08:** PDF/UA-2 8.10.2.3 verlangt `/Contents` am Widget, wenn kein Label vorhanden ist. Tabelle 3 nennt `/TU`. Das Framework prüft `/TU` oder einen Alt-Text am Form-Element (PER-16-D2, UND-08-D1); veraPDF (UND-08-V1) prüft `/Contents`. Beide Ergebnisse werden ausgewiesen.
- **OPE-05:** PDF/UA-2 8.8 verlangt für interne Ziele **Strukturziele** (Structure Destinations). Lesezeichen mit Seitenzielen bestehen OPE-05-D2, verletzen aber 8.8 (OPE-05-V1).
