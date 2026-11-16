# ADR-0005: Scoring und Konformitätsstatus

**Status:** angenommen

Die Logik folgt dem Auftrag (Konfiguration `catalog/scoring.yaml`, Version 1.0.0):
- Instanzscore = bestanden / (bestanden + fehlgeschlagen);
- Semantikscore = Median / 4, gemittelt über die Items;
- Anforderungsscore = Mittel der D- bzw. S-Regeln;
- T und S = gewichtete Mittel (Core 3, Supplemental 1);
- Q = α·T + (1 − α)·S mit α = 0,5.

**Präzisierungen:**
- **Getestet** heißt eine Anforderung nur, wenn alle ihre anwendbaren Regeln konklusiv sind (`pass` oder `fail`). Daraus ergibt sich die Coverage, getrennt nach Core und Supplemental sowie nach technischem und semantischem Anteil.
- **Q** wird ohne T oder ohne S nicht ausgewiesen (`not_computable`). Liegt die Core-Coverage unter 0,8, ist Q `provisional`.
- **Blocker-Fail** in PER-06 oder PER-19 (eine D-Regel schlägt fehl) begrenzt Q auf 0,40.
- **Konformitätsstatus:** Ein Fail einer Core-Regel oder ein Core-s_r unter 0,75 ergibt `baseline_not_met`. *Seit Konfiguration 1.4.0 ersetzt durch das dreistufige Urteil je Kernanforderung (ADR-0014); diese strenge Regel bleibt als `conformance_status_strict` im Bericht.* UND-05 ist `report_only` und fließt in S, aber nicht in den Status ein.
- **Sensitivität:** `pdfeval batch` und `pdfeval sensitivity` berechnen Q für α ∈ {0,3; 0,5; 0,7} und Core-Gewichte ∈ {2; 3; 5}. Sie vergleichen die Rangfolge mit Kendall τ.
