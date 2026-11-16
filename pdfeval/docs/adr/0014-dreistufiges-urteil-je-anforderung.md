# ADR-0014: Dreistufiges Urteil je Kernanforderung; Status „weitgehend erfüllt“ (Scoring-Konfiguration 1.4.0)

**Status:** angenommen (2026-11-15) · Scoring-Konfiguration 1.3.0 → 1.4.0 · Berichtsschema 1.3.0 → 1.4.0

## Kontext

- Bis Konfiguration 1.3.0 galt (ADR-0005): Ein Fail irgendeiner Core-Regel oder ein Core-s_r unter 0,75 ergibt
  `baseline_not_met`. Ein einzelner Befund unter Dutzenden bestandenen Instanzen hatte damit dasselbe Gewicht wie ein
  verlorener Inhalt.
- Beispiel (Abschlussbericht PerEpi, `preserve`, DeepSeek-V4-Flash, 2026-11-15): Q = 0,905, T = 0,989, aber
  `baseline_not_met` wegen je einer Instanz in PER-08-D2 (1 von 17), PER-09-D2 (1 von 22), OPE-10-D1 (1 von 103) und
  UND-01-D3 (5 von 88) sowie sechs KI-Urteilen zwischen 0,50 und 0,67.
- Der Autor wünschte eine weniger strikte Bewertung, ohne das System grundsätzlich zu ändern. Der aktuelle Entwurf von
  WCAG 3 (Working Draft 10. September 2026) dient dafür nur als Anregung: Er stuft Mängel nach Schwere ein (Tags
  *Barrier* und *Friction*); Konformität verlangt dort weiterhin alle Kernanforderungen, Bronze/Silber/Gold sind
  Berichtsstufen mit noch offenen Schwellen. Dieses ADR übernimmt keine WCAG-3-Stufen.

## Entscheidung

1. **Urteil je Anforderung** (`RequirementResult.assessment`): `met`, `minor` (Einzelmängel), `not_met`; keines ohne
   konklusive Regel. Die **schlechteste Regel** entscheidet (nicht der Mittelwert t_r, damit ein harter Fehler nicht
   durch bestandene Regeln derselben Anforderung verdeckt wird):
   - D-Regel `fail` mit Instanzwert ≥ `d_met` (0,95): toleriert (`met`); ≥ `d_minor` (0,80): `minor`; darunter `not_met`;
   - S-Regel unter `semantic_pass_threshold` (0,75): ≥ `s_minor` (0,50) `minor`, darunter `not_met`;
   - Blocker-Anforderungen PER-06 und PER-19: jeder Fehler ist `not_met` (`strict_blockers`).
2. **Status** (erste zutreffende Regel; `integrity_failed` bleibt Kopfstatus):
   `baseline_not_met` (eine Kernanforderung `not_met`) → `baseline_incomplete` (eine Core-Regel inconclusive) →
   **`baseline_met_with_findings`** (neu: eine Kernanforderung `minor`) → `baseline_met_plus` → `baseline_met`.
3. Der bisherige Status bleibt als `scores.conformance_status_strict` im Bericht. T, S, Q, Deckel, Coverage und
   Integrität sind unverändert.
4. Schwellen in `scoring.yaml` → `conformance` (gesetzte Werte, nicht kalibriert, wie die bisherige 0,75).

## Validierung (2026-11-15, ohne neue KI-Aufrufe)

Daten und Skripte: `docs/validation/conformance-levels-2026-11-15/`.

- **Gespeicherte Berichte neu berechnet** (128 Berichte mit Regelergebnissen aus `var/storage/runs` und `out/`, je
  Datei-Hash, Bewertungsart und Katalogversion einmal): mit KI-Bewertung 13 Berichte, davon wechselt 1 (PerEpi:
  `baseline_not_met` → `baseline_met_with_findings`); die 12 übrigen bleiben `baseline_not_met` (10 davon mit
  Blocker-Deckel Q = 0,40). Ohne KI 115 Berichte: 8 wechseln von `baseline_not_met` zu `baseline_incomplete` (tolerierte
  Einzelfehler, der inhaltliche Teil bleibt offen), 107 unverändert.
- **Übereinstimmung mit Q** (Berichte mit KI, Paare mit verschiedenem Q und Status): 12 übereinstimmend, 0 gegenläufig.
- **Sensitivität** (d_met ∈ {0,90; 0,95; 0,98}, d_minor ∈ {0,70; 0,80; 0,90}, s_minor ∈ {0,40; 0,50; 0,60}, 27
  Kombinationen): in 18 Kombinationen kein Wechsel; die übrigen 9 betreffen nur PerEpi und nur s_minor = 0,60. PerEpi hat
  drei KI-Werte von genau 0,50 (PER-02, PER-07, OPE-04) und liegt damit an der Grenze.
- **Monotonie mit Mutationen** (ein Skript-Bewerter gibt jedem semantischen Item 4, sodass der Status nur vom
  deterministischen Teil abhängt): Ausgangsdatei Beispiel-Dokument (`baseline`-Ausgabe, neu `baseline_met_with_findings`,
  streng `baseline_not_met`): 23 Mutationen, 0 mit besserem Status, 19 mit schlechterem (streng: 0, weil schon die
  Ausgangsdatei `baseline_not_met` war). Die 4 ohne Statuswechsel: `heading_skip` (PER-08 1 von 11, `minor`, wie schon
  in der Ausgangsdatei), `spaces_as_kerning` (nur die ergänzende UND-03), `content_as_artifact` und
  `listnumbering_removed` (die Regeln PER-03-D2 und PER-11-D1 erkennen diese Mutationen auf diesem Dokument auch einzeln
  nicht: Wert 1,0). Ausgangsdatei ISCED (`preserve`) und die synthetische Datei: schon `baseline_not_met`, 0 Verstöße.

## Folgen und Grenzen

- Ein Bericht nennt jetzt „weitgehend erfüllt“, wenn keine Kernanforderung einen schweren Mangel hat. Welche Mängel
  bleiben, zeigt die Liste der Anforderungen mit `assessment = minor`.
- Toleriert werden Einzelfehler nur über das Verhältnis der Instanzen. Eine einzige fehlende Instanz mit großer
  Wirkung (z. B. ein wichtiger Absatz als Artefakt) kann bei vielen bestandenen Instanzen als toleriert gelten. Die
  Blocker bleiben streng; weitere „harte“ Regeln sind nicht ausgewiesen.
- Die Schwellen sind nicht kalibriert; die Sensitivität zeigt, dass Grenzfälle an s_minor hängen.
- Bei nur 13 Berichten mit KI-Bewertung ist die Wirkung auf echte Dokumente wenig belegt.
