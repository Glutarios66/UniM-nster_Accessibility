# GenAI Analyse

Stand: 2026-11-08. Diese Analyse untersucht, wo GenAI (LLM und VLM) in der Remediation und in der Evaluation
barrierefreier PDFs anderen Technologien überlegen ist, wo sie gleichwertig ist und wo sie schlechter abschneidet.

## Grundlage

**Quellen:** Sie stützt sich ausschließlich auf ausgeführte Messungen und auf den Code.

- **TB:** [technology-benchmark.md](technology-benchmark.md), Pipeline-Benchmark 2026-11-07/08 und Technologietest
  T1–T9 2026-11-05/06.
- **ER:** `pdfeval/docs/evaluation-report.md`, Validierung von pdfeval, 2026-11-04.
- **Dn:** [design-decisions.md](design-decisions.md).
- **L-…:** [limitations.md](limitations.md).

**Modelle und Konfiguration:**

- Remediation: `gemma-4-31B-it` über uniGPT (Rollen `llm` und `vlm`), Prompt-Versionen `refine-1.0`, `alt-1.1`,
  `formula-1.0`, `page-1.0` (seit 2026-11-08 `page-1.1`, siehe Abschnitt 5).
- Bewertung: `DeepSeek-V4-Flash` über uniGPT, Template `eval-template-1.1`, temperature 0, `--depth quick`.
- Im Benchmark lief jede Konfiguration einmal. Die Streuung der KI-Ausgaben ist dort nicht gemessen (TB 3.6,
  Abweichung 2).

**Kennzeichnung der Aussagen:**

- Aussagen in der Spalte „Befund“ sind gemessen.
- Die Spalte „Urteil“ fasst den Befund nach der Entscheidungsregel des Benchmarks zusammen (TB 3.4).
- Deutungen und Hypothesen stehen nur im Abschnitt 4 und sind dort als solche markiert.

**Bedeutung der Urteile:**

- **besser:** GenAI schlägt die beste nicht-generative Alternative messbar.
- **gleich:** kein messbarer Unterschied.
- **schlechter:** die Alternative ist messbar besser.
- **ergänzend:** GenAI misst oder liefert etwas, das die Alternative nicht abdeckt, ersetzt sie aber nicht.
- **nicht gemessen:** keine Daten vorhanden.

## 1. Remediation

| Teilaufgabe | Anforderung (Thesis-Katalog) | GenAI-Verfahren | Beste Alternative ohne GenAI | Befund (gemessen) | Urteil | Quelle |
|---|---|---|---|---|---|---|
| Alternativtext für informative Abbildungen | PER-01, PER-02 | VLM `genai_alt_text`: Seitenbild, Ausschnitt, Bildunterschrift und Umgebungstext → JSON mit Konfidenz | Bildunterschrift als Alt-Text (`rule_semantics`), sonst kein Alt-Text | Holdout: ohne KI 2/8 veraPDF-konform, mit KI 8/8. Die 2 verbleibenden Regelverletzungen der Baseline sind in allen 6 Fällen PDF/UA-1 7.3 (Abbildung ohne Alt-Text). Qualität laut Bewerter PER-01-S1 0,97, PER-02-S1 0,95 (n = 6). Dev-Ablation `g_alt`: +4 −0 =2 gegen die Baseline | **besser**, klar. Eine Alternative, die Bildinhalte beschreibt, gibt es nicht | TB 5.1, 8.1, 8.3 |
| Erkennung dekorativer Abbildungen | PER-03 | VLM-Urteil `decorative`, angewendet ab Konfidenz 0,85 und nur ohne Bildunterschrift | sehr kleine oder wiederholte Bilder → Artefakt (Regel) | T7: PER-03-S1 1,0 auf der Stichprobe (24 Bilder). Ein Vergleich mit der Regel ist nicht gemessen | **nicht gemessen** (nur Stichprobe ohne Vergleich) | TB 4 (T7) |
| Formeln: LaTeX aus dem Formelbild | PER-14 | VLM, gegengeprüft mit PP-FormulaNet | PP-FormulaNet allein (lokal) | GPT.pdf: VLM 5/5 exakt richtig, PP-FormulaNet 3/5 (Benchmark) bzw. 4/5 inhaltlich (T9). Ohne Formelschritt werden 0 Formeln ausgezeichnet | **besser**, aber nur auf einem Dokument gemessen (L-SEM-07) | TB 1, 8.3, T9 |
| Formeln: gesprochener Text (`/Alt`) | PER-14 | VLM-Sprechtext | Regelleser `latex_speech` | T9: VLM 5/5. Der Regelleser ist eindeutig, aber wörtlich („open paren … close paren“); seine Verständlichkeit ist nicht gemessen | **nicht gemessen** (nur VLM bewertet) | T9, L-SEM-08 |
| Überschriftenrollen und -ebenen | PER-08 | LLM `llm_refine`, an IDs gebunden, Rollenwechsel ab Konfidenz 0,7 | regelbasierte Klassifikation (Schriftgröße, Fettung, Nummerierung) | Holdout gegen Hybrid ohne `llm_refine`: 3 : 3 : 2, ΔQ 0,000, +68 s und +0,008 Credits je Dokument. PER-08-S1 stieg von 0,52 auf 0,73, PER-07-S1 (Gruppierung) fiel von 0,61 auf 0,47. Dokument „Titel“: der einzige Absatz wurde zur Überschrift (Rollen-F1 1,0 → 0,0). Im Einzeltest T6 sank die Zahl der H6-Ebenen von 67 auf 49 | **gleich** im Gesamturteil; einzelne Verbesserungen und Verschlechterungen heben sich auf | TB 4 (T6), 8.2, 8.3, L-SEM-03 |
| Lesereihenfolge | PER-09 | LLM schlägt je Seite eine Reihenfolge vor; angenommen nur als vollständige Permutation mit Konfidenz ≥ 0,7 | XY-Cut mit Spaltenerkennung | 98 von 110 Vorschlägen in `fh_hybrid` verworfen, weil sie keine gültige Permutation sind. Kein messbarer Effekt auf die Lesereihenfolge gegen die Referenz | **gleich** (praktisch ohne Wirkung) | TB 8.3, L-SEM-02 |
| Seitenstruktur aus dem Seitenbild | PER-06 bis PER-13 | VLM `vlm_page_structure` (Pipeline `image_first`) | regelbasierte Struktur | Dev (gemma-4, vor den Korrekturen R-09/R-10/R-12): T 0,930 statt 0,946, Lesereihenfolge 0,889 statt 0,941, Rollen-F1 0,473 statt 0,597, Median 134 s, 0,115 Credits. Nachtrag mit claude-opus-5-5 und gpt-5.5: Lesereihenfolge besser als Regel und Hybrid (3 Dok.), T und Rollen schlechter als Hybrid (Abschnitt 5) | **schlechter** (Reihenfolge: ergänzend, nicht belastbar) | TB 5.1, TB 13, L-SEM-04 |
| Text, Schrift, Position, vorhandene Tags auslesen | PER-19, PER-06 | nicht eingesetzt | pikepdf + pdfminer mit Zuordnung Glyphe ↔ Operator | Grounding verlangt, dass jedes Tag auf existierende Operatoren zeigt (D2). Erfundene IDs oder Texte werden verworfen. Unbekannte IDs aus LLM-Antworten werden ignoriert und gezählt (`unknown_ids`) | **nicht anwendbar**: GenAI darf hier nur vorschlagen, nicht schreiben | D2, architecture.md §4.1 |
| Strukturbaum schreiben, PDF/UA-Reparaturen | PER-06, ROB-01 bis ROB-03 | nicht eingesetzt | deterministischer Writer und `ua_fixups` | Die Reparaturen erklären den größten Teil des Schritts von „getaggt“ zu „veraPDF-konform“ bei Office-Exporten: vor D15 waren 2/13 konform | **nicht anwendbar**: Spezifikation statt Schätzung | D15, processing-pipeline.md §6 |
| Erhalt vorhandener guter Strukturen | PER-06, PER-09 | – (`preserve` kann VLM-Alt-Texte ergänzen) | `preserve` behält den Baum | Kontrollen: Lesereihenfolge 0,999–1,0, Rollen-F1 0,97–1,0; ein Neuaufbau erreicht dort 0,74–1,0 | GenAI wird nur für fehlende Alt-Texte gebraucht | TB 7.1 |

## 2. Evaluation

| Teilaufgabe | GenAI-Verfahren | Alternative ohne GenAI | Befund (gemessen) | Urteil | Quelle |
|---|---|---|---|---|---|
| Maschinell prüfbare Konformität | – | veraPDF, pdfeval-D-Regeln (T) | Deterministisch und reproduzierbar. GenAI überstimmt nie ein deterministisches `fail` (pdfeval ADR-0004) | **nicht anwendbar**: GenAI ist hier kein Ersatz | evaluation.md §3.2 |
| Inhaltliche Qualität (Alt-Text-Äquivalenz, aussagekräftige Überschriften, Linktexte, Gruppierung) | LLM/VLM-Bewerter, 35 S-Regeln, Rubrik 0–4 | keine: T-Regeln prüfen nur das Vorhandensein, nicht die Bedeutung | S misst, was T nicht sieht. Beispiel PerEpi: PER-02-S1 stieg von 0,38 auf 0,75 durch VLM-Alt-Texte, während T nur „Alt vorhanden“ prüft | **ergänzend** | TB 5.1, 8.3 |
| Konsistenz der Urteile | zwei Modelle auf demselben Dokument | – | gemma-4 und DeepSeek-V4-Flash: 32 von 37 Items exakt gleich, 35 höchstens 1 Punkt auseinander, mittlere absolute Abweichung 0,24 Punkte (synthetisches Dokument, 2026-11-04) | Konsistenz belegt, **Richtigkeit nicht**: zwei Modelle sind keine menschlichen Urteile | ER 2.1 |
| Gültigkeit gegenüber Menschen | – | menschliche Referenzannotationen (Vorlage `pdfeval/reference/`) | Es liegen keine Annotationen vor; die Thesis schließt manuelle Bewertung aus | **nicht gemessen** | ER 2.5, L-EVAL-06 |
| Wiederholbarkeit | `--depth deep`: Median aus 3 Läufen, Streuungsprüfung | deterministische Regeln (immer gleich) | Temperature 0: gemma 37/37 Items ohne Streuung, DeepSeek 29/37. Batch 2 (deep): in 77 % der Items stimmten alle drei Läufe überein, 9 % wurden wegen Streuung `inconclusive`. Auf dev schwankte S bei identischer Struktur um bis zu ±0,05 | **schlechter** als deterministische Prüfung; Unterschiede < 0,05 in S sind nicht belastbar | ER 2.1, D18, TB 11 |
| Visuelle Bewertungsaufgaben (Bildinhalt, Farbe) | VLM mit Bildausschnitten | keine | Das Text-only-Modell `gpt-oss-120b` beschrieb Bilder, die es nicht sah. Bild-Items gehen deshalb nur an Modelle auf einer Positivliste, sonst `inconclusive` | nur mit bildfähigem Modell **verwendbar** | ER 2.2 |
| Empfindlichkeit für die Eingabegestaltung | – | – | Der erste reale Lauf deckte vier Fehler im Framework auf, z. B. stumm gekürzte Texte, die das Modell als Mängel des PDFs bewertete (PER-10-S1 = 0). Nach den Korrekturen urteilte das Modell richtig | Validität von S hängt **stark vom Prompt-Aufbau** ab | ER 2.2 |
| Interner GenAI-Bewerter in pdfa11y (`genai_semantic_eval`) | Rolle `evaluator_vlm`, Rubrik 0–3 | – | Am 2026-11-14 entfernt (D40); nie ausgeführt. Nach jedem Lauf läuft stattdessen der deterministische Teil von pdfeval | **entfernt** |

## 3. Querschnitt: Kosten, Laufzeit, Risiken

| Aspekt | Befund (gemessen bzw. aus dem Code) | Quelle |
|---|---|---|
| Kosten | Credits je Dokument: Hybrid 0,021, Auto 0,017 (Holdout). Gesamter Benchmark: 0,96 Credits Remediation, 1,94 Credits semantische Bewertung. Seit pdfeval-Konfiguration 1.2.0 (2026-11-10, ADR-0010) weniger Bewertungsaufrufe: db2516 79 → 51 in `quick`; `deep` 23 statt 39 Aufrufe auf einem Dokument | TB 3.5, 10 |
| Laufzeit | Hybrid im Mittel +93 s je Dokument gegenüber der Baseline (p = 0,0001). Davon `llm_refine` +68 s ohne messbaren Nutzen. Hybrid ohne `llm_refine`: Median 44 s statt 88 s bei gleicher Qualität | TB 8.1, 8.2, 9.2 |
| Gezielter Einsatz | `auto` nutzt GenAI nur bei Abbildungen ohne Bildunterschrift oder Formeln (R2). Ergebnis: gleich gut wie immer Hybrid (3 : 2 : 9), aber schneller (p = 0,0002) und günstiger (p = 0,0005) | TB 8.2, 9.3 |
| Schutz vor erfundenen Inhalten | Jeder Vorschlag durchläuft drei Stufen: JSON-Schema (ein Wiederholungsversuch), Bindung an existierende IR-IDs, Konfidenzschwelle. Abgelehnte Vorschläge werden als Decision oder Evidence protokolliert | `ai/gateway.py`, architecture.md §4.1 |
| Technische Fehler der Modelle | gemma erzeugte im `json_schema`-Modus endlose Leerzeichen bis `max_tokens`; behoben mit `response_format: json_object` und Prüfung auf Client-Seite | D20, ER 2.2 |
| Reproduzierbarkeit | Entfernte Modelle, keine Modellrevision von uniGPT, Sampling. Die Streuung im Benchmark ist nicht gemessen. Protokolliert werden Modellname, Prompt-Version und Prompt-Hash im Ledger | L-SEM-05, evaluation.md §7 |
| Datenschutz und Einwilligung | Entfernte Anbieter nur mit `PDFA11Y_ALLOW_EXTERNAL_AI=true`. In diesem Projekt gingen nur die Test Files und ihre Ableitungen an uniGPT; Fixtures, `test2` und `test5` liefen ohne KI. Ohne Freigabe fällt `auto` auf die Baseline zurück (R2b) | evaluation.md §5, TB 7.3 |
| Prompt-Injection | Dokumentinhalte werden eingezäunt; pdfeval schickt Items mit Injektionsmustern nicht an das Modell (getestet). Ob ein reales Modell Injektionen außerhalb dieser Muster widersteht, ist nicht getestet | ER 1.1 |
| Anbieterbreite | Benchmark-Ergebnisse liegen nur für uniGPT vor. Anthropic (claude-opus-5-5) und OpenAI (gpt-5.5) liefen live nur für die Seitenstruktur aus dem Bild (Abschnitt 5); Gemini scheiterte am Kontingent; Ollama ist nur gegen einen Test-Stellvertreter geprüft | L-SEM-11, TB 13 |

**Zum Vergleich: gelernte, nicht generative Modelle.** Sie gehören nicht zu GenAI, stehen aber oft als Alternative
zur Wahl.

| Teilaufgabe | Gelerntes Modell | Befund (gemessen) | Quelle |
|---|---|---|---|
| OCR | PaddleOCR, EasyOCR, Tesseract | Wort-F1 0,999 / 0,989 / 0,976; Tesseract nur `eng` 0,837 mit 0 % Umlauten | TB 6.1 |
| Sprache | lingua | Genauigkeit 100 % statt 71 % (Stoppwörter); kein GenAI nötig | TB 4 (T4) |
| Layout-Erkennung | Docling, DocLayout-YOLO, PP-DocLayout | verlieren gegen die Regelstruktur auf 4–6 von 6 Dokumenten, Rollen-F1 0,37–0,61 | TB 5.1 |
| Formelerkennung (Boxen) | PP-DocLayout | 5/5 Formeln gefunden (T9); Grundlage auch für den VLM-Weg | T9 |

## 4. Einordnung

**Muster (Deutung, gestützt auf die Tabellen 1 und 2).**

- GenAI ist dort klar überlegen, wo Information **erzeugt** werden muss, die im PDF nicht steht: Bildbeschreibungen
  und die Bedeutung von Formelbildern.
- Wo die Information **schon im PDF** steht, sind deterministische und heuristische Verfahren gleich gut oder besser.
  Sie sind außerdem schneller und reproduzierbar. Das betrifft Text, Schrift, Position, vorhandene Tags, Rollen und
  die Reihenfolge.
- In der Evaluation **ergänzt** GenAI die deterministische Prüfung um inhaltliche Qualität. Es fehlt aber ein
  Nachweis gegen menschliche Urteile, und Einzelläufe streuen.
- Ein Teil der Qualität entsteht nicht im Modell, sondern in der Architektur um das Modell:
  - Grounding und Schwellen verhindern erfundene Inhalte.
  - Der Router setzt GenAI nur dort ein, wo sie gemessen hilft.
  - Der Prompt-Aufbau bestimmt die Gültigkeit der Bewertung (ER 2.2).

**Hypothesen (nicht getestet).**

- Die geringe Annahme der LLM-Reihenfolgen liegt eher am Prompt als am Modell: Der Prompt zeigt nur
  P-, Caption- und Überschriftenblöcke, verlangt aber eine Permutation aller Blöcke der Seite (L-SEM-02).
- Ein lokales, kleineres Vision-Modell wäre bei Alt-Text und visueller Bewertung deutlich schwächer (ER 2.4,
  dort als Erwartung ohne Messung genannt).

**Offen bzw. nicht gemessen.**

- Übereinstimmung der GenAI-Bewertung mit Menschen.
- Streuung der Remediation (nur ein Lauf je Konfiguration; `--depth deep` nur auf ausdrücklichen Wunsch).
- Formeln über GPT.pdf hinaus.
- Dekorativ-Erkennung im Vergleich zur Regel.
- Andere Modelle als gemma-4 und DeepSeek-V4-Flash, außer für die Seitenstruktur aus dem Bild (Abschnitt 5).
- `llm_refine` mit verbessertem Prompt (Vorschlag P1 in design-decisions.md).

## 5. Nachtrag: Seitenstruktur aus dem Bild mit vier VLMs (2026-11-08)

**Frage:** Liegt die Schwäche von `image_first` (Tabelle 1) am kleinen Modell gemma-4 oder am Ansatz?

**Aufbau (TB 13):**

- 11 digitale Test Files, 112 Seiten, je ein Lauf, Prompt `page-1.1`.
- Modelle: gemma-4-31B-it (uniGPT), gpt-5.5, claude-opus-5-5, gemini-3.5-flash.
- Gemessen sind veraPDF, pdfeval T und Referenzmetriken (3 Dokumente); keine semantische Bewertung.

| Kennzahl | Regel (`fb_baseline`) | Hybrid (gemma-4) | Bild: gemma-4 | Bild: gpt-5.5 | Bild: Claude Opus 5.5 |
|---|---|---|---|---|---|
| veraPDF-konform | 4/11 | **10/11** | 8/11 | 9/11 ¹ | **10/11** |
| T | 0,944 | **0,971** | 0,942 | 0,957 | 0,958 |
| Lesereihenfolge (Referenz) | 0,882 | 0,869 | 0,902 | 0,936 | **0,941** |
| Rollen-F1 (Referenz) | **0,836** | 0,537 | 0,252 | 0,282 | 0,282 |
| gebundene VLM-Regionen | – | – | 0,63 | 0,83 | **0,86** |
| Median je Dokument | 15 s | 39 s | 59 s | 149 s | 43 s |
| Kosten (11 Dokumente) | 0 | 0,16 Credits | 0,14 Credits | ≈ 8,77 $ (geschätzt) | 3,70 $ |

¹ Erstsemester vor der Korrektur R-12 gemessen (TB 13.1).

Gemini ist nicht bewertet: Der kostenlose Tarif brach nach 12 von 112 Seiten mit HTTP 429 ab (TB 13.2).

**Befund (gemessen):**

- Ein stärkeres Modell hilft deutlich. Claude und gpt-5.5 binden 83–86 % der Regionen statt 63 % und erreichen
  9–10 von 11 konformen Dokumenten statt 8.
- Die Lesereihenfolge aus dem Seitenbild ist auf den 3 Referenzdokumenten die beste aller Konfigurationen.
- T und Konformität erreichen höchstens den Hybrid-Wert, nicht mehr. Die Rollen sind deutlich schlechter als bei der
  Regelstruktur.
- Drei Fehler lagen in der Pipeline um das Modell (Pixelboxen, Tabellenzuordnung, Form-XObject-Artefakte). Ihre
  Korrektur hob die Konformität aller Bildläufe.

**Urteil:** Die Seitenstruktur aus dem Bild bleibt **schlechter** als Hybrid. Bei der Lesereihenfolge ist sie
**ergänzend**, mit 3 Referenzdokumenten aber nicht belastbar.

**Deutung (nicht getestet):**

- Die niedrige Rollen-F1 liegt eher am Schema als am Modell. Es fehlen eine TOC-Rolle und Tabellenzellen, und die
  Überschriftenebenen werden ohne Dokumentkontext je Seite vergeben. Dafür spricht, dass gpt-5.5 und Claude auf den
  Referenzdokumenten genau dieselbe Rollen-F1 erreichen (0,282).
- Eine Kombination könnte die Stärken verbinden: Rollen aus der Regelstruktur, Reihenfolge aus dem Seitenbild. Sie ist
  nicht umgesetzt.

