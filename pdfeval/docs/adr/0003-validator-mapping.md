# ADR-0003: veraPDF-Profile und versioniertes Regel-Mapping

**Status:** angenommen

**Kontext:** veraPDF 1.30 enthält die Profile `ua2` (PDF/UA-2 + ISO/TS 32005, 1.727 Regeln), `wt1a` (WTPDF 1.0 Accessibility, 1.723 Regeln) und `wt1r` (WTPDF 1.0 Reuse, 1.710 Regeln).

**Entscheidung:**
- `validation/gen_verapdf_mapping.py` liest die Profil-XMLs aus dem installierten veraPDF-Jar. Es schreibt für **jede** Regel einen Eintrag nach `catalog/verapdf_mapping.yaml`, Version 1.0.0.
- Die Zuordnung erfolgt über eine explizite Klauseltabelle (ISO 14289-2 und WTPDF verwenden dieselbe Klauselnummerierung).
- Containment-Regeln aus ISO/TS 32005 werden nach dem betroffenen Elementpaar zugeordnet, zum Beispiel Listen → PER-11 und Tabellen → PER-13.
- Nicht zuordenbare Regeln (Kennzeichnung, Optional Content, Dateianhänge, TrapNet) stehen mit `requirement_id: null` und Begründung in der Datei und erscheinen im Bericht unter `validator.unmapped`.
- Regeln, die eine neuere veraPDF-Version zusätzlich ausführt, erscheinen unter `not_in_mapping`. Sie werden nie verworfen.
- **Scoring:** In T fließt nur das Profil `ua2` ein, um Doppelzählungen zu vermeiden. `wt1a` und `wt1r` werden berichtet.
- Das Profil `ua2` läuft auch auf PDF-1.x-Dateien. Die daraus entstehenden Kennzeichnungsfehler sind keiner Anforderung zugeordnet.
- Das Matterhorn Protocol 1.1 (PDF/UA-1) dient nur als methodische Orientierung.
