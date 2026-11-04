# ADR-0002: Regelkatalog als versionierte Daten im ACT-Rules-Stil

**Status:** angenommen

**Entscheidung:**
- Die Anforderungen (`catalog/requirements.yaml`) und Regeln (`catalog/rules/*.yaml`) sind Daten.
- Jede Regel hat folgende Felder:
  - `rule_id`, `requirement_id`, `tier`, `test_type` (D/S), `version`;
  - `applicability`, `test_input`, `expected_outcome`;
  - `assessment_logic.implementation`, `references`;
  - bei S-Regeln zusätzlich eine Rubrik 0–4.
- H-Anforderungen werden in mindestens eine D- und eine S-Regel zerlegt.
- Zu Anforderungen mit veraPDF-Abdeckung gibt es zusätzlich eine Validator-Regel `*-V1`.

Der Lader validiert beim Start:
- genau 43 Anforderungen;
- Typen passen zu den Regeln (H → D und S);
- gleiche Stufe von Anforderung und Regel;
- vollständige Rubriken.

`pdfeval catalog validate` prüft außerdem, dass zu jeder Regel eine Implementierung bzw. ein Eingabe-Builder existiert.

**Abweichung vom Auftrag:** Die Stufen aus dem Auftrag werden übernommen, auch wo sie der Stufenregel widersprechen (PER-12, UND-03, UND-04). Die Widersprüche stehen als `discrepancies` im Katalog und im Bericht.
