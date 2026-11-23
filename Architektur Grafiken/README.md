# Architektur-Grafiken

Abstrakte Architekturabbildungen von `pdfa11y` und `pdfeval`, Stand 2026-11-16 (00–09 zuerst am 2026-11-08; am 2026-11-14 an D30–D41 angepasst und alle neu erzeugt; am 2026-11-16 04, 07, 13 und 14 an D42, D43 und pdfeval ADR-0013/0014 angepasst; 10–14 neu für Kapitel 4 der Arbeit). Jede Abbildung zeigt
die Eingabe, die Schritte in Ausführungsreihenfolge und das Endergebnis der Stufe. Die Beschriftung ist englisch,
wie die Masterarbeit.

Inhaltliche Quelle ist die Dokumentation in `docs/`. Wo sie Details offenlässt (etwa Reihenfolge, Schwellenwerte
oder Fehlerpfade), wurde der genannte Code gelesen. Es gibt keine weiteren Quellen.

## Dateien

Jede Abbildung liegt in drei Formaten vor:

- `svg/`: Vektor, editierbar.
- `pdf/`: Vektor, für LaTeX (`\includegraphics`).
- `png/`: 2000 px breit, für Word und Folien.

| Datei | Inhalt | Quellen (Doku) | Zusätzlich geprüfter Code |
|---|---|---|---|
| `00_overview` | Sieben Stufen, Engine-Schritte, Standardtechnologien, Ergebnis je Stufe, Run-Verzeichnis, Querschnittsthemen | architecture.md §1, 3, 4, 6, 7 | `pipeline/engine.py` |
| `01_pdf_parsing` | Stufe 1: Parse-Schritte, Seitenmerkmale, Prüfungen auf nutzbare Tags, OCR-Fallback-Kette, unsichtbare Textebene | processing-pipeline.md §1 | `pikepdf_parser.py`, `engine.py::_condition`, `config/pipelines/*.yaml` |
| `02_layout_extraction` | Stufe 2: Grounding (Operatorliste → pdfminer), Wort-Spans, Zeilen, XY-Cut; schematische Mini-Beispiele a–d | processing-pipeline.md §2 | `pdfminer_layout.py` (Parameter, Reihenfolge), `xycut.py` |
| `03a_structure_rule_based` | Stufe 3, regelbasiert: zehn Schritte von `_Analyzer.analyze`, Klassifikationsregeln, Ergebnisbaum | processing-pipeline.md §3.1 | `rule_based.py::analyze` |
| `03b_structure_strategies` | Stufe 3, Strategien: `existing_tags` (preserve), `llm_refine` (hybrid), regionenbasierte Werkzeuge | processing-pipeline.md §3.2–3.4 | `existing_tags.py`, `ai/stage_adapters.py` (RefineParams) |
| `04_enrichment` | Stufe 4: Kette `rule_semantics` → `formula_recognition` → `genai_alt_text` → `navigation_links`, Matrix je Pipeline | processing-pipeline.md §4 | `rule_semantics.py`, `formulas.py`, `navigation.py`, Pipeline-YAMLs |
| `05_tree_construction` | Stufe 5: Writer-Modi, Rebuild-Sequenz, Preserve-Modus, Dokumentebene | processing-pipeline.md §5 | `pikepdf_writer.py::run/_rebuild/_preserve` |
| `05b_tree_construction_example` | Stufe 5 am Beispiel einer Seite: Content-Stream vorher/nachher, Strukturbaum, ParentTree | processing-pipeline.md §5 | `content_tagger.py::tag_page` |
| `06_remediation` | Stufe 6: Reparaturmodule in Code-Reihenfolge, Conformance-Gate | processing-pipeline.md §6, architecture.md §4.3 | `pikepdf_writer.py::run`, `ua_fixups.py::apply`, `validation/stage_adapters.py::ConformanceGate` |
| `07_validation_evaluation` | Stufe 7: interne Validierung und unabhängige Evaluation mit pdfeval | processing-pipeline.md §7, evaluation.md §2–4 | `validation/structural.py` |
| `08_routing` | Router der Pipeline `auto`: Merkmale, Regeln R0–R4 | architecture.md §5 | `pipeline/router.py`, `engine.py::run`, `auto.yaml` |
| `09_genai_integration` | GenAI-Aufrufe: Anfrage, Einwilligung, Budget, Schemaprüfung, Ledger, Grounding, Schwellenwerte | processing-pipeline.md §0, architecture.md §4.1, §7 | `ai/gateway.py::call/provider/_check_budget`, `ai/prompts.py` |
| `10_deployment` | Zwei Wege zur API: Uni-VM (nativ, Caddy, systemd, LiteLLM) und lokaler Docker-Container (D41) | architecture.md §7, deploy/server/README.md, implementation.md §14.1 | `Dockerfile`, `docker-compose.yml` |
| `11_architecture_layers` | Schichtenarchitektur wie umgesetzt, mit den geplanten Komponenten des Entwurfs (Celery, Redis, MinIO, PostgreSQL, PyMuPDF) | architecture.md §1–2, design-decisions.md D1, D5, D10, technology-stack.md | `api/app.py`, `cli.py`, `infrastructure/db.py` |
| `12_intermediate_representation` | Aufbau der IR: Dokumentebene, verankerte Primitive, logische Struktur, Invarianten | ir.md | `ir/models.py`, `ir/validation.py` |
| `13_pdfeval_process` | Ablauf von pdfeval: Katalog, Fakten, veraPDF, D-Regeln, Integrität, Deckel-Prüfung, S-Regeln, Aggregation, Bericht mit Urteil je Anforderung und Belegklassen | pdfeval/README.md, ADR-0001–0006, 0010, 0013, 0014 | `pdfeval/src/pdfeval/runner.py` |
| `14_pdfeval_scoring` | Scoring von pdfeval: Regel → Anforderung (dreistufiges Urteil) → T, S, Q, Deckel, Konformitätsstatus | pdfeval ADR-0005, 0006, 0010, 0014 | `pdfeval/src/pdfeval/scoring.py`, `catalog/scoring.yaml` 1.4.0 |
| `15_architecture_compact` | Kompakte Gesamtarchitektur im Stil der SciA11y-Übersicht (Schwarz-Weiß, 2026-11-19): Quellen bzw. Stufen füllen die DocumentIR, der Grounded Writer erzeugt das getaggte PDF, danach veraPDF und pdfeval | architecture.md §1, Abbildung 00 | – |
| `16_architecture_flow` | Flussdiagramm der Gesamtarchitektur (2026-11-22): Weg eines Dokuments durch Entry-, Application- und Orchestration-Schicht, Stufen-Adapter 1–7, Router `auto` mit fünf Zielen, Ausgabe; rechts Speicher, SQLite, Execution Control, IR, KI-Gateway, externe Werkzeuge; unten pdfeval | `infrastructure/db.py`, `storage.py`, `pipeline/engine.py`, `router.py`, `ports/stage.py` | – |
| `17_pdfeval_flow` | Flussdiagramm von pdfeval (2026-11-23): Eingang, Vorbereitung (Katalog, Fakten, veraPDF), deterministische Regeln und Integrität (T), Entscheidungen Modell verfügbar / Q schon gedeckelt, semantische Regeln mit Stichprobe, Urteil, Median, kritischen Items (S), Aggregation, Scores, Bericht; rechts Katalog, veraPDF, Renderer, Cache, Judge-Modell | `pdfeval/src/pdfeval/runner.py::evaluate`, `semantic/engine.py`, `scoring.py`, `catalog/scoring.yaml` | – |

## Visuelle Konventionen

- **Farben der Operationsklassen** (processing-pipeline.md §0): D = deterministisch (blau), H = heuristisch
  (orange), L = gelerntes Modell (grün), G = GenAI (violett).
- **Gestrichelter Rahmen:** optionaler Schritt (`optional: true` oder Bedingung `when`).
- **Gestrichelte Gruppe:** ein Adapter oder Engine-Schritt.
- **Raute:** Entscheidung.
- **INPUT- und RESULT-Balken:** Eingabe und Endergebnis der Stufe.

Die Code- und Baumbeispiele in 02 und 05b sind ausdrücklich als *schematic* beschriftet. Es sind konstruierte
Beispiele und keine Auszüge aus realen Dokumenten.

Messergebnisse erscheinen nur an zwei Stellen in 03b, beide mit Quelle (technology-benchmark.md):

- 98 von 110 Reihenfolgevorschlägen wurden verworfen.
- Die regionenbasierten Quellen schnitten im Dev-Satz schlechter ab als `rule_based`.

## Vorschläge für Abbildungsunterschriften (englisch)

| Abbildung | Caption |
|---|---|
| 00 | Processing pipeline of pdfa11y: thesis stages, engine steps, default technologies and the result each stage passes on. |
| 01 | Stage 1, PDF parsing: read-only analysis of the source and optional OCR text recovery. |
| 02 | Stage 2, layout and feature extraction: grounded primitives tied to content-stream operators. |
| 03a | Stage 3, rule-based document structure analysis. |
| 03b | Stage 3, structure strategies of the preserve, hybrid and comparison pipelines. |
| 04 | Stage 4, semantic tagging and enrichment chain. |
| 05 | Stage 5, structure tree construction and reading order in the grounded writer. |
| 05b | Stage 5, example of a page before and after rebuild (schematic). |
| 06 | Stage 6, deterministic accessibility repairs and the evidence-gated conformance identification. |
| 07 | Stage 7, internal validation and independent evaluation. |
| 08 | Automatic routing of the auto pipeline. |
| 09 | Control flow of a GenAI call from request to IR change. |
| 10 | Deployment of the framework: shared API on the university VM and a local Docker container. |
| 11 | Layered architecture of the remediation artifact as implemented, with the planned components. |
| 12 | Structure of the intermediate representation. |
| 13 | Evaluation process of pdfeval. |
| 14 | Scoring system of pdfeval. |

## Neu erzeugen

```bash
cd "Architektur Grafiken/_build"
python3 build_figures.py            # alle Abbildungen: SVG + PDF + PNG (PDF/PNG über Google Chrome headless)
python3 build_figures.py 04 06      # nur ausgewählte Abbildungen
python3 build_figures.py --svg-only
```

Das Skript nutzt nur die Python-Standardbibliothek. Alle Texte stehen in `_build/build_figures.py`. Wenn sich ein
Schritt, ein Schwellenwert oder ein Adapter ändert, muss die betroffene Abbildung dort angepasst und neu erzeugt
werden (siehe `CLAUDE.md`).
