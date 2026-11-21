# Technologie-Benchmark und Auswahl der Pipelines

Stand: 2026-11-08 · Code-Stand: Endkonfiguration vom 2026-11-07 (118 Tests bestanden) · Rechner: macOS, Apple
Silicon · Protokoll: [`tests/Technology Testing/benchmark/PROTOCOL.md`](../tests/Technology%20Testing/benchmark/PROTOCOL.md)

Dieser Bericht beantwortet drei Fragen:

- **F1:** Welche Technologie ist je Verarbeitungsschritt die beste für `baseline`, `hybrid` und `preserve`?
- **F2:** Wo verbessert GenAI (LLM/VLM) das Ergebnis messbar, und wo nicht?
- **F3:** Wie gut wählt `auto` je Dokument die passende Pipeline?

Er stützt sich auf zwei Messreihen:

1. **Technologietest T1–T9** (2026-11-05/06). Einzelne Bibliotheken je Schritt, auf Stichprobenseiten.
   Protokoll und Rohdaten: [`tests/Technology Testing/`](../tests/Technology%20Testing/PROTOKOLL.md).
2. **Pipeline-Benchmark** (2026-11-07/08). Ganze Pipelines auf dem Gesamtkorpus mit Ablation, Holdout und Kontrollen.
   Er wurde vorab protokolliert. 271 Remediationsläufe in 26 Konfigurationen.

**Kennzeichnung.** Jede Zahl in diesem Bericht ist gemessen und lässt sich aus den genannten Dateien nachrechnen.
Annahmen, Deutungen und Empfehlungen stehen in eigenen Absätzen und sind als **Deutung**, **Annahme** oder
**Empfehlung** markiert.

---

## 1. Ergebnis in Kürze

| | Ergebnis (gemessen, Hauptkorpus dev + Holdout, n = 14 Dokumente) |
|---|---|
| Hybrid gegenüber Baseline | 10 Siege, 1 Niederlage, 3 Gleichstände. veraPDF-konform 13 statt 4 von 14. Verletzte veraPDF-Regeln im Mittel 0,21 statt 1,50 (Wilcoxon exakt p = 0,0039). T-Score 0,973 statt 0,943 (p = 0,0039, 95-%-KI der Differenz [0,018; 0,042]). Q-Score 0,858 statt 0,827 (n = 8, KI [0,018; 0,044]) |
| Preis dafür | Laufzeit im Mittel 132 s statt 40 s je Dokument, 0,017 Credits je Dokument |
| Woher der Vorteil kommt | Fast ausschließlich von den KI-Alternativtexten (fehlende Alt-Texte sind die häufigste verbleibende Verletzung, PDF/UA-1 7.3) und von der Formelerkennung mit VLM. Die KI-Strukturverbesserung (`llm_refine`) bringt auf dem Holdout nichts Messbares (3 Siege, 3 Niederlagen, 2 Gleichstände; Q-Differenz 0,000) und kostet 44 s je Dokument |
| GenAI ohne Vorteil | Bild-Strukturerkennung (VLM) ist schlechter als regelbasiert. Externe Layout-Werkzeuge (Docling, OpenDataLoader, DocLayout-YOLO, PP-DocLayout) verlieren gegen die eigene Regelstruktur auf 4 bis 6 von 6 Dokumenten |
| Preserve | Erhält gute Strukturen: Auf den 4 Kontrolldokumenten bleiben Lesereihenfolge 0,999–1,0 und Rollen-F1 0,97–1,0 gegenüber dem eigenen Original. Der Neuaufbau erreicht dort nur 0,74–1,0. Preserve verweigert korrekt, wenn keine verwendbaren Tags da sind (11 von 14 Dokumenten) |
| Auto | Trifft auf 12 von 14 Dokumenten die beste Pipeline. Mittlerer Regret 0,003, höchster 0,031 (T/Q-Skala). Gegenüber Baseline 10 : 1 : 3, gegenüber fest Hybrid 3 : 2 : 9 bei weniger Laufzeit (p = 0,0002) und weniger Credits (p = 0,0005) |
| OCR | PaddleOCR Wort-F1 0,999 (Umlaute 100 %), EasyOCR 0,989, Tesseract deu+eng 0,976, Tesseract nur eng 0,837 (Umlaute 0 %) |
| Formeln | VLM mit Gegenprüfung: 5 von 5 Formeln exakt richtig. Lokal (PP-FormulaNet): 3 von 5. Ohne Formelschritt: 0 Formeln ausgezeichnet |

**Empfohlene Kombination (Abschnitt 9):** `auto` als Standard, darunter

- **preserve**, wenn ein verwendbarer Strukturbaum vorhanden ist;
- **hybrid**, wenn Abbildungen ohne Bildunterschrift oder Formeln vorhanden sind und KI freigegeben ist;
- sonst **baseline**.

Messbar besser wäre `hybrid` ohne `llm_refine`: gleiche Qualität, halbe Laufzeit. Das ist eine Empfehlung aus dem
Holdout und noch nicht in die Standardkonfiguration übernommen (Abschnitt 9.2).

---

## 2. Verarbeitungsschritte und Kandidaten

| Schritt (Masterarbeit) | `stage` in pdfa11y | Kandidaten | Art | Gemessen in |
|---|---|---|---|---|
| PDF Parsing | `parse` | pikepdf, pypdf, PyMuPDF | deterministisch | T1 |
| Layout & Feature Extraction | `layout` | pdfminer.six (eigene Zeichenzuordnung), pdfplumber, PyMuPDF, pypdfium2, pypdf | deterministisch | T2, T6b |
| Texterkennung bei Scans | `text_recovery` | Tesseract 5.5 (eng; deu+eng), Apple Vision, EasyOCR, PaddleOCR (PP-OCRv5) | trad. ML / Deep Learning | T3, Benchmark |
| Document Structure Analysis | `structure` | regelbasiert (XY-Cut, Schriftmerkmale), vorhandene Tags, OpenDataLoader, Docling, DocLayout-YOLO, PP-DocLayout, `llm_refine` (LLM), `vlm_page_structure` (VLM) | heuristisch / ML / GenAI | T6, T6b, Benchmark |
| Semantic Tagging & Enrichment: Sprache | `enrich` | Stoppwörter, langdetect, lingua | heuristisch / trad. ML | T4 |
| Semantic Tagging & Enrichment: Alt-Text | `enrich` | Bildunterschrift als Fallback, gemma-4-31B-it, gemma-3-27b-it (VLM) | heuristisch / GenAI | T7, Benchmark |
| Semantic Tagging & Enrichment: Formeln | `enrich` | Erkennen: PP-DocLayout, Docling, DocLayout-YOLO. LaTeX: pix2tex, PP-FormulaNet, Docling CodeFormula, gemma-4 (VLM). Sprechtext: regelbasiert, VLM | ML / GenAI | T9, Benchmark |
| Structure Tree Construction & Reading Order | `write` | pikepdf-Writer (Neuaufbau / Preserve), OpenDataLoader-Tagged-PDF | deterministisch | T6, Benchmark |
| Accessibility Remediation | `write` | deterministische PDF/UA-Reparaturen (`ua_fixups`), Metadaten-Reparatur (`fix_metadata`) | deterministisch | Benchmark (`p_fix`) |
| Validation & Evaluation | `validate` | veraPDF 1.30 (ua1/ua2), pdfeval deterministisch (T), pdfeval semantisch (S, LLM-Bewerter) | deterministisch / GenAI | T8, Benchmark |
| Rendering (Hilfsschritt) | – | pypdfium2, PyMuPDF | deterministisch | T5 |

---

## 3. Methodik

### 3.1 Korpus

Die Definition steht in [`corpus.yaml`](../tests/Technology%20Testing/benchmark/corpus.yaml). Dokumentfamilien
bleiben zusammen, damit kein Geschwisterdokument Entwicklung und Prüfung verbindet. **Jedes Dokument zählt in den
Hauptwerten genau einmal** (Abweichung 1).

| Teil | Dokumente | Zweck |
|---|---|---|
| dev (6) | Beispiel-Dokument_Rev1, PerEpi-Abschlussbericht, GPT.pdf, Informationen für Erstsemester, gesamtmitdb2518, ISCED | Auswahl der Technologien und Router-Regeln |
| Holdout (8) | Beispiel_PDF-mit-Titel, Beispiel_PDF-mit-Ueberschriften, db2516, db2522, db2632, lehrreich, wissen, Plagiate | nur Endkonfiguration, keine Änderung danach |
| Kontrolle (4) | die fremd remediierten Fassungen („barrierefrei“, „PDF-UA_erfuellt“) von Beispiel, PerEpi, Titel, Überschriften | Prüfung, dass `preserve` gute Dokumente nicht verschlechtert |
| Varianten (6, getrennt ausgewertet) | db2518 und Plagiate als Scan (sauber/verrauscht), GPT und Plagiate als PDF 2.0 | OCR, PDF/UA-2 |
| erweitert (15, ohne KI) | 13 synthetische Fixtures, test2, test5 | Robustheit; für diese Dateien liegt keine KI-Freigabe vor |

Die Scans sind gerenderte Seitenbilder (300 dpi; verrauscht: Rauschen, leichte Drehung, JPEG), keine echten
Papierscans ([`derive_corpus.py`](../tests/Technology%20Testing/benchmark/derive_corpus.py)).

### 3.2 Konfigurationen

Jede Konfiguration weicht in genau einem Faktor von ihrer Vergleichsbasis ab (Ablation).

| Gruppe | Konfigurationen | Basis |
|---|---|---|
| Struktur | `s_opendataloader`, `s_docling`, `s_doclayout_yolo`, `s_paddle_layout`, `w_odl_tagged` (OpenDataLoader schreibt selbst) | `b_baseline` |
| GenAI-Ablation | `g_llm` (nur llm_refine), `g_alt` (nur Alt-Text), `g_formula` (nur VLM-Formeln), `g_full` (alle drei), `g_vlm` (Bild-Strukturerkennung) | `b_baseline` |
| Formeln lokal | `f_local` (PP-FormulaNet ohne KI) | `b_baseline` |
| Preserve | `p_det`, `p_ai`, `p_fix` (nur Metadaten) | `c_original` (unverändert) |
| OCR | `o_tess_eng`, `o_tess_deu`, `o_easy`, `o_paddle` | Scan-Varianten |
| Router | `a_auto` | Oracle |
| Endkonfiguration | `fb_baseline`, `fh_hybrid`, `fp_preserve`, `fa_auto`, `fa_auto_noai`, `fh_nollm` (Hybrid ohne llm_refine) | `fb_baseline` |

KI-Modelle (uniGPT): `llm` und `vlm` = gemma-4-31B-it. Bewerter = DeepSeek-V4-Flash. Der Bewerter erzeugt selbst
keine Inhalte.

### 3.3 Metriken

| Gruppe | Metrik | Werkzeug | Unabhängig von pdfa11y? |
|---|---|---|---|
| Robustheit | Lauf erfolgreich, Status | Manifest | – |
| Integrität | Seitenbild und sichtbare Wörter unverändert | pdfeval | ja (eigener Code, liest nur PDFs) |
| Konformität | veraPDF konform, Zahl verletzter Regeln; Profil nach PDF-Version (ua1 / ua2) | veraPDF 1.30 | ja |
| Anforderungen | T-Score (Anteil erfüllter maschinell prüfbarer Anforderungen, core 3 : supplemental 1), Blocker | pdfeval | gleicher Autor |
| Semantik | S-Score (LLM-Bewertung je Regel), Q = 0,5 T + 0,5 S; bei einem Blocker (PER-06, PER-19) höchstens 0,40 | pdfeval + DeepSeek-V4-Flash, `--depth quick` | Modell unabhängig vom Erzeuger |
| Struktur gegen Referenz | Rollen-Makro-F1, Überschriften-F1, Lesereihenfolge (SequenceMatcher über die Wortfolge des Strukturbaums) gegen die fremd getaggte Fassung | [`score_reference.py`](../tests/Technology%20Testing/benchmark/score_reference.py) | ja, Referenzen von Dritten |
| OCR | Wort-F1, Umlaut-Recall gegen die Textschicht der Digitalfassung | [`score_special.py`](../tests/Technology%20Testing/benchmark/score_special.py) | ja |
| Formeln | exakt richtig nach Normalisierung gegen die von Hand erstellte T9-Referenz (5 Formeln) | `score_special.py`, T9 | ja |
| Effizienz | Wandzeit, Spitzen-RSS (`/usr/bin/time -l`), Credits | Manifest | – |

### 3.4 Entscheidungsregel

Je Dokument werden zwei Konfigurationen lexikografisch verglichen:

1. Lauf erfolgreich und Integrität bestanden.
2. veraPDF-konform.
3. Weniger verletzte veraPDF-Regeln.
4. Höherer Q-Score, falls für beide vorhanden, sonst höherer T-Score (ε = 0,005).
5. Höherer Referenzwert (ε = 0,01).
6. Bei Gleichstand: Kosten, dann Laufzeit.

Ein Kandidat ersetzt die Basis nur, wenn er auf keinem Dokument die Schritte 1 oder 2 verschlechtert und mehr
Dokumente gewinnt als verliert. **GenAI gilt als messbar besser**, wenn die Ablation ohne den KI-Anteil schlechter
abschneidet.

**Statistik:** gepaarter exakter Wilcoxon-Test auf Dokumentebene, dazu Bootstrap-95-%-KI der mittleren Differenz
(10 000 Ziehungen, Seed 20261107). Bei n < 10 gibt es nur beschreibende Werte.

### 3.5 Bedingungen

- Läufe seriell, Cache aus.
- GenAI läuft je Konfiguration **einmal** (Abweichung 2).
- Kostendeckel: Reparatur 2,0 Credits, Bewertung 2,5 Credits.
- Verbraucht wurden 0,96 Credits für alle Remediationsläufe des Benchmarks und 1,94 Credits für die semantische
  Bewertung.

### 3.6 Abweichungen vom Protokoll

Die Abweichungen sind im Protokoll datiert und begründet.

1. Inhaltsgleiche Varianten und Kontrollen gehen nicht in die Hauptwerte ein (vor jeder Auswertung).
2. GenAI läuft einmal statt dreimal. Die KI-Schwankung ist deshalb nicht gemessen (vor jeder Auswertung).
3. R1 wird nicht mechanisch nach der Vergleichsregel bewertet, weil der T-Score den Verlust von Tabellen nicht erkennt
   (siehe 7.2).
4. Mängel aus der Dev-Phase wurden behoben, bevor der Holdout lief:
   - Tesseract-Textschicht;
   - Fallback bei Absturz einer Technologie;
   - Inhaltsverzeichnis im Neuaufbau;
   - leere P und Tabellenkopfzellen in `preserve`.

   Die Endkonfiguration lief deshalb zusätzlich auf dev (Vorher/Nachher, 5.2).
5. **Neu (2026-11-08, nach der Auswertung):**
   - Die Ground Truth der synthetischen Fixtures (`fixtures/manifest.json`) wurde den Läufen nicht übergeben. Der
     Validator `ground_truth` meldet deshalb „no ground truth available“. Für den erweiterten Satz liegen nur
     veraPDF und T-Score vor.
   - Die Kontrollen wurden zusätzlich gegen ihr eigenes Original als Referenz gemessen (7.1). Das stand nicht im
     Protokoll, ist aber rein deterministisch.

---

## 4. Ergebnisse der Einzeltests T1–T9

Quelle: [`tests/Technology Testing/results/`](../tests/Technology%20Testing/results/), Testdokumente Erstsemester und
gesamtmitdb2518 (T9: GPT.pdf), Stand 2026-11-05/06. Zeiten sind der Median aus 3 Läufen.

| Test | Schritt | Gewählt | Messwert und Begründung |
|---|---|---|---|
| T1 | Parsen | pikepdf | 7 ms für 32 Seiten. Als einzige Bibliothek mit vollem Lese- und Schreibzugriff auf Strukturbaum und Inhaltsoperatoren |
| T2/T6b | Text und Layout | pdfminer.six mit eigener Zeichenzuordnung | Wort-F1 gleichwertig mit den anderen Bibliotheken. Nur pdfminer liefert die Zuordnung Glyphe ↔ Operator, die das Tagging braucht. Lesereihenfolge gegen eine von Hand geprüfte Referenz 0,78 (Doppelseiten 0,99). Kein Fremdwerkzeug war klar besser (T6b) |
| T3 | OCR | Tesseract deu+eng (damals) | F1 0,81/0,98, Umlaute 90–100 %. Nur eng: Umlaute 0 %. Im Benchmark von PaddleOCR übertroffen (6.1) |
| T4 | Sprache | lingua 2.2 | Genauigkeit 100 % statt 71 % (Stoppwörter), 1,6 ms je Segment |
| T5 | Rendering | pypdfium2 | gleichwertig mit PyMuPDF (2–5 % Pixel mit Unterschieden in der Kantenglättung), schneller, permissive Lizenz statt AGPL |
| T6 | Struktur | regelbasiert (+ llm_refine mit gemma-4) | höchster T-Score. llm_refine verteilt Überschriftenebenen besser (H6 von 67 auf 49). Im Benchmark auf dem Holdout nicht bestätigt (8.3) |
| T7 | Alt-Text | gemma-4-31B-it | Bestwert 1,0 in PER-01/02/03-S1, 74 s statt 123 s (gemma-3) für 24 Bilder |
| T8 | Validierung | veraPDF + pdfeval | veraPDF als einzige lokal lauffähige PDF/UA-Prüfung (1–1,7 s). PAC läuft nur unter Windows |
| T9 | Formeln | Erkennen: PP-DocLayout. LaTeX: gemma-4 (VLM), lokal PP-FormulaNet. Sprechtext: regelbasiert oder VLM | VLM 5/5 inhaltlich richtig, PP-FormulaNet 4/5, pix2tex und Docling schlechter |

---

## 5. Ergebnisse des Pipeline-Benchmarks: Entwicklung (dev)

### 5.1 Ablation vor den Korrekturen (n = 6)

Quelle: `results/matrix.csv`, Konfigurationen mit Präfix `b_`, `s_`, `g_`, `p_`, `w_`, `f_`, `a_`. Werte sind
Mittel über 6 Dokumente. Die Referenzwerte stammen nur aus den 2 Dokumenten mit Referenz (Beispiel, PerEpi).

| Konfiguration | Läufe ok | konform | veraPDF-Regeln | T | Reihenfolge | Rollen-F1 | Überschr.-F1 | Median s | Credits | gegen Baseline (+/−/=) |
|---|---|---|---|---|---|---|---|---|---|---|
| `c_original` (unverändert) | 6 | 0 | 9,50 | 0,718 | 0,988 | 0,897 | 1,000 | – | 0 | – |
| `b_baseline` | 6 | 2 | 1,67 | 0,946 | 0,941 | 0,597 | 0,885 | 8,1 | 0 | Basis |
| `s_opendataloader` | 6 | 1 | 2,33 | 0,911 | 0,936 | 0,431 | 0,692 | 8,9 | 0 | verliert |
| `s_docling` | 6 | 1 | 2,33 | 0,914 | 0,805 | 0,611 | 0,833 | 20,7 | 0 | verliert |
| `s_doclayout_yolo` | 6 | 2 | 2,00 | 0,888 | 0,915 | 0,385 | 0,800 | 18,0 | 0 | verliert |
| `s_paddle_layout` | 6 | 2 | 2,00 | 0,885 | 0,908 | 0,368 | 0,723 | 21,8 | 0 | verliert |
| `w_odl_tagged` | 6 | 0 | 5,33 | 0,853 | 0,940 | 0,431 | 0,692 | 8,5 | 0 | verliert auf allen 6 |
| `f_local` (Formeln lokal) | 6 | 2 | 1,50 | 0,950 | 0,941 | 0,597 | 0,885 | 30,6 | 0 | +1 −0 =5 |
| `g_llm` | 6 | 2 | 1,67 | 0,946 | 0,940 | 0,595 | 0,879 | 45,4 | 0,041 | +0 −0 =6 |
| `g_alt` | 6 | 5 | 0,50 | 0,972 | 0,941 | 0,597 | 0,885 | 18,2 | 0,034 | +4 −0 =2 |
| `g_formula` | 6 | 2 | 1,50 | 0,950 | 0,941 | 0,597 | 0,885 | 32,6 | 0,003 | +1 −0 =5 |
| `g_full` | 6 | 5 | 0,50 | 0,971 | 0,940 | 0,595 | 0,879 | 74,0 | 0,066 | +4 −0 =2 |
| `g_vlm` | 6 | 4 | 1,17 | 0,930 | 0,889 | 0,473 | 0,596 | 133,6 | 0,115 | +3 −3 |
| `p_det` = `p_ai` | 3 (3 abgelehnt) | 3 | 0 | 0,926 | 0,987 | 0,901 | 0,925 | 5,7 | 0 | +1 −5 (Ablehnungen zählen als Niederlage) |
| `p_fix` (nur Metadaten) | 6 | 0 | 6,83 | 0,779 | 0,988 | 0,897 | 1,000 | 4,3 | 0 | – |
| `a_auto` | 6 | 5 | 0,50 | 0,943 | 0,987 | 0,901 | 0,925 | 23,1 | 0,055 | +4 −2 |

Semantische Bewertung auf dev (Q, je Dokument; gpt hat einen Blocker, deshalb Q = 0,40 für alle):

| Dokument | Baseline | g_alt | g_full |
|---|---|---|---|
| Beispiel | 0,936 | 0,922 | 0,919 |
| PerEpi | 0,876 | 0,917 | 0,890 |
| Erstsemester | 0,833 | 0,850 | 0,885 |
| db2518 | 0,865 | 0,899 | 0,897 |
| ISCED | 0,867 | 0,867 | 0,892 |

Alt-Text-Regeln (PerEpi): PER-01-S1 von 0,50 auf 0,83, PER-02-S1 von 0,38 auf 0,75. Auf GPT: von 0,67 auf 1,0 bzw.
von 0,17 auf 0,83.

**Auswahl auf dev nach Regel:**

- Alt-Text per VLM (`g_alt`) und Formeln per VLM (`g_formula`) werden übernommen.
- `llm_refine` (g_full gegen g_alt: 2 Siege, 1 Niederlage, 3 Gleichstände) bleibt knapp nach Regel drin.
- Externe Strukturwerkzeuge, `w_odl_tagged` und `g_vlm` werden verworfen.
- Lokale Formeln (`f_local`) kommen in die Baseline, weil sie dort ohne KI gewinnen (+1, keine Niederlage).

**Deutung:** Die Lesereihenfolge der Baseline (0,941) liegt unter der des Originals (0,988). Die Rollen-F1 (0,597)
ist der größte Abstand zur Referenz: Inhaltsverzeichnis-Einträge und Fußnoten werden als P geschrieben. Daraus folgte
die TOC-Erkennung (Abweichung 4).

### 5.2 Vorher/Nachher der Endkonfiguration auf dev (n = 6)

| Konfiguration | konform | veraPDF-Regeln | T | Reihenfolge | Rollen-F1 | Überschr.-F1 | Median s | max. RSS MB | Credits |
|---|---|---|---|---|---|---|---|---|---|
| `b_baseline` → `fb_baseline` | 2 → 2 | 1,67 → 1,50 | 0,946 → 0,950 | 0,941 → 0,941 | **0,597 → 0,839** | 0,885 → 0,885 | 8,1 → 33,7 | 709 → 8 663 | 0 |
| `g_full` → `fh_hybrid` | 5 → 5 | 0,50 → 0,50 | 0,971 → 0,971 | 0,940 → 0,940 | 0,595 → 0,837 | 0,879 → 0,879 | 74,0 → 96,8 | 1 759 → 8 786 | 0,066 → 0,074 |
| `p_det` → `fp_preserve` | 3 → 3 | 0 → 0 | **0,926 → 0,973** | 0,987 → 0,987 | 0,901 → 0,901 | 0,925 → 0,925 | 5,7 → 5,5 | 806 → 1 007 | 0 |
| `a_auto` → `fa_auto` | 5 → 5 | 0,50 → 0,50 | 0,943 → 0,967 | 0,987 → 0,987 | 0,901 → 0,901 | 0,925 → 0,925 | 23,1 → 22,5 | 1 759 → 8 512 | 0,055 → 0,044 |

Gemessen:

- Die TOC-Erkennung hebt die Rollen-F1 des Neuaufbaus um 0,24, die Inhaltsverzeichnis-F1 von 0 auf 0,99.
- Leere P als Artefakt und Kopfzellen-Erkennung heben den T-Score von `preserve` um 0,047. Auf ISCED wurden 45 leere
  P entfernt.

Kosten der Korrekturen: Der neue optionale Formelschritt der Baseline (`when: maybe_formulas`) startet auf jedem
Dokument mit Abbildungen die Formelerkennung. Das macht die Baseline auf dev im Median 25 s langsamer (8,1 → 33,7 s). OCR läuft auf diesen digitalen Dokumenten nicht. Der Formelschritt
lief auf 21 von 39 Baseline-Läufen und brauchte dabei bis zu 59 s. Formeln fand er nur in GPT.pdf. Der hohe RSS
(8,7 GB) entsteht bei GPT.pdf durch PP-FormulaNet. *Nachtrag 2026-11-20 (T9b, `results/T9b_formula_warm.json`):* mit dem aktuellen Code auf dem Mac nicht reproduziert. PP-FormulaNet braucht für die 5 Formeln 1,5 GB, PP-DocLayout 1,0–1,1 GB, der ganze Baseline-Lauf ohne OCR im größten Prozess 1,7 GB. Die Ursache des früheren Werts ist nicht dokumentiert; die VM wurde nicht gemessen.

---

## 6. Varianten: OCR und PDF/UA-2

### 6.1 OCR (Scan-Varianten von db2518 und Plagiate)

| Technologie | F1 sauber | F1 verrauscht | Umlaut-Recall | Zeit je Dokument | max. RSS |
|---|---|---|---|---|---|
| Tesseract 5.5 eng | 0,837 | 0,807 | 0 | 13–17 s | 320 MB |
| Tesseract 5.5 deu+eng | 0,976 | 0,954 | 0,93 / 1,0 | 13–17 s | 320 MB |
| EasyOCR | 0,989 | 0,984 | 1,0 | 85–115 s | 5,6–12,5 GB |
| **PaddleOCR (PP-OCRv5)** | **0,999** | **0,999** | 1,0 | ~225 s | 11–13 GB |
| Endkonfiguration (PaddleOCR), Plagiate | 0,990 | 0,987 | 1,0 / 0,99 | 213–235 s | 11–13,5 GB |

Werte für db2518, wenn nicht anders angegeben (`results/ocr.json`). Alle Scan-Varianten der Endkonfiguration sind
veraPDF-konform (T 0,986–0,995). Auto wählt für sie korrekt R3 (Baseline). Hybrid ist dort gleich gut, weil Scans
keine Abbildungen ohne Bildunterschrift enthalten.

**Wahl:** PaddleOCR mit Tesseract deu+eng als Fallback. Die Fallback-Kette wurde mit einem simulierten Absturz
geprüft (Test `test_crashing_adapter_uses_its_fallback`).

**Abwägung:** PaddleOCR braucht etwa 11 GB RAM und 15-mal so lange wie Tesseract. Für Rechner mit wenig Speicher
ist Tesseract deu+eng die gemessen zweitbeste Wahl. Sie verliert 2–4,5 Prozentpunkte F1.

### 6.2 PDF 2.0 / PDF/UA-2

- `plagiate_pdf20`: Hybrid konform nach ua2 (T 0,961), Baseline 2 Regeln verletzt (T 0,927).
- `gpt_pdf20`: alle Pipelines mit 4 verletzten Regeln (gleich). Die Ursachen stammen aus dem Ausgangsdokument:
  Formularfelder, nicht eingebettete Schrift, Audio-Anhang.
- Die 6 Formeln von GPT tragen in PDF 2.0 MathML als Associated File.

---

## 7. Preserve und Kontrollen

### 7.1 Keine Verschlechterung guter Dokumente (Kontrollen)

Hier ist das jeweilige fremd remediierte Original selbst die Referenz. Gemessen wird, wie viel seiner Struktur
erhalten bleibt (Abweichung 5).

| Kontrolle | Original: konform / T | `preserve` (= `auto`): konform / T | Reihenfolge | Rollen-F1 | Überschr.-F1 | Neuaufbau `baseline`: konform / T | Reihenfolge | Rollen-F1 |
|---|---|---|---|---|---|---|---|---|
| Beispiel (PDF-UA_erfuellt) | nein (2 Regeln) / 0,884 | ja / 0,980 | 1,000 | 0,990 | 0,979 | ja / 0,979 | 0,921 | 0,739 |
| PerEpi (Barrierefrei) | ja / 0,855 | ja / 0,946 | 0,999 | 0,967 | 0,872 | **nein (2 Regeln)** / 0,962 | 0,961 | 0,939 |
| Titel (barrierefrei) | ja / 1,000 | ja / 1,000 | 1,000 | 1,000 | – | ja / 1,000 | 1,000 | 1,000 |
| Überschriften (barrierefrei) | nein (1 Regel) / 0,998 | ja / 1,000 | 1,000 | 1,000 | 1,000 | ja / 1,000 | 0,726 | 0,770 |

Gemessen:

- `preserve` verschlechtert keine der 4 Kontrollen. Konformität und T steigen oder bleiben gleich, die Struktur
  bleibt zu 97–100 % erhalten.
- Der Neuaufbau verliert bei Überschriften ein Viertel der Lesereihenfolge.
- Der Neuaufbau macht PerEpi nicht konform: Er verliert Alt-Texte, die das Original hatte.
- Auto wählt auf allen 4 Kontrollen R1 (preserve).

### 7.2 Preserve im Hauptkorpus

- `preserve` lief nur auf 3 von 14 Dokumenten: Beispiel, PerEpi, ISCED.
- Die übrigen 11 haben keine Tags oder einen unbrauchbaren Strukturbaum. Dort bricht `preserve` mit Absicht ab
  (Exit-Code 2). Auto leitet diese Dokumente richtig weiter.
- Wo `preserve` lief, ist es konform, T = 0,973 und mit Abstand am nächsten an der Referenz: Reihenfolge 0,987,
  Rollen-F1 0,901, Überschriften-Ebenen 1,0 statt 0,0 beim Neuaufbau.

Der Neuaufbau schreibt die Titelebene als H1 und Kapitel als H2, die Referenz Kapitel als H1. Die Ebenen sind dadurch
durchgehend um eins verschoben. Das ist eine konsistente Konvention, kein Messfehler.

**ISCED (Abweichung 3):**

- Nach der Regel gewinnt der Neuaufbau: T 0,989 gegen 0,957.
- Der Neuaufbau schreibt die 4 Tabellen des Dokuments aber als 70 P-Elemente. `preserve` behält sie.
- pdfeval PER-13 erkennt den Verlust von Tabellen nicht. Für ISCED gibt es keine fremde Referenz.

**Deutung:** Hier ist `preserve` inhaltlich die bessere Wahl, obwohl der T-Score dagegen spricht.

### 7.3 Erweiterter Satz ohne KI (15 Dokumente)

| Konfiguration | Läufe ok | konform | veraPDF-Regeln | T | Median s |
|---|---|---|---|---|---|
| `fb_baseline` | 15 | 12 | 0,53 | 0,971 | 11,1 |
| `fp_preserve` | 2 (13 abgelehnt) | 2 | 0 | 0,924 | 4,5 |
| `fa_auto_noai` | 15 | 12 | 0,53 | 0,963 | 10,7 |

Kein Lauf ist abgestürzt. Auf den beiden synthetischen getaggten Fixtures (`tagged_memo`, `tagged_partial`) wählt
Auto R1. `preserve` erreicht dort T 0,909 bzw. 0,939, der Neuaufbau 0,979 bzw. 0,985. Die vorhandenen Listen der
Fixtures verletzen PER-11, und `preserve` repariert keine Listen. `test2` erkennt Auto korrekt als Fall mit
KI-Nutzen, routet es aber ohne Freigabe zur Baseline (R2b).

---

## 8. Konventionell gegenüber GenAI

### 8.1 Endkonfiguration auf dem Holdout (n = 8, nicht zur Auswahl genutzt)

| Konfiguration | konform | veraPDF-Regeln | T | S | Q | Median s | max. RSS MB | Credits gesamt |
|---|---|---|---|---|---|---|---|---|
| Original | 0 | 8,38 | 0,698 | – | – | – | – | – |
| `fb_baseline` | 2 | 1,50 | 0,937 | 0,716 | 0,827 | 35,6 | 1 452 | 0 |
| `fh_hybrid` | **8** | **0** | **0,974** | 0,741 | **0,858** | 87,6 | 1 578 | 0,164 |
| `fh_nollm` (Hybrid ohne llm_refine) | **8** | **0** | **0,974** | 0,743 | **0,858** | 43,9 | 1 442 | 0,104 |
| `fa_auto` | **8** | **0** | **0,974** | (Route) | (Route) | 82,8 | 1 805 | 0,139 |
| `fp_preserve` | 0 (8 abgelehnt) | – | – | – | – | 4,1 | 656 | 0 |

Je Dokument (T / Q / veraPDF-Regeln):

| Dokument | Baseline | Hybrid | Auto-Route |
|---|---|---|---|
| Titel | 1,000 / 0,875 / 0 | 1,000 / 0,875 / 0 | R4 Baseline |
| Überschriften | 1,000 / 0,772 / 0 | 1,000 / 0,786 / 0 | R4 Baseline |
| db2516 | 0,939 / 0,851 / 2 | 0,984 / 0,883 / 0 | R2 Hybrid |
| db2522 | 0,883 / 0,783 / 2 | 0,929 / 0,844 / 0 | R2 Hybrid |
| db2632 | 0,939 / 0,836 / 2 | 0,985 / 0,854 / 0 | R2 Hybrid |
| lehrreich | 0,916 / 0,820 / 2 | 0,964 / 0,849 / 0 | R2 Hybrid |
| wissen | 0,933 / 0,798 / 2 | 0,981 / 0,849 / 0 | R2 Hybrid |
| Plagiate | 0,890 / 0,877 / 2 | 0,950 / 0,921 / 0 | R2 Hybrid |

Die 2 verletzten Regeln der Baseline sind in allen 6 Fällen PDF/UA-1 7.3: Abbildung ohne Alt-Text.

### 8.2 Gepaarte Vergleiche (dev + Holdout, n = 14; Q nur Holdout, n = 8)

| Vergleich | Siege / Niederl. / gleich | ΔT (KI 95 %, p) | Δ veraPDF-Regeln (p) | ΔQ (KI 95 %) | Δ Zeit s (p) | Δ Credits (p) |
|---|---|---|---|---|---|---|
| Hybrid − Baseline | 10 / 1 / 3 | +0,030 [0,018; 0,042], p = 0,0039 | −1,29, p = 0,0039 | +0,031 [0,018; 0,044] | +93 (p = 0,0001) | +0,017 (p = 0,0001) |
| Auto − Baseline | 10 / 1 / 3 | +0,028 [0,014; 0,041], p = 0,0049 | −1,29, p = 0,0039 | +0,029 [0,014; 0,044] | +74 (p = 0,013) | +0,013 (p = 0,0039) |
| Auto − Hybrid | 3 / 2 / 9 | −0,002 [−0,007; 0,001] | 0 | −0,002 [−0,005; 0] | −19 (p = 0,0002) | −0,004 (p = 0,0005) |
| Hybrid − Hybrid ohne llm_refine (nur Holdout) | 3 / 3 / 2 | +0,000 [0,000; 0,001] | 0 | −0,001 [−0,014; 0,011] | +68 | +0,008 |

Die Auto-Läufe haben keine eigene semantische Bewertung. Sie übernehmen S aus dem Lauf ihrer Route (Protokoll). Die
einzige Niederlage von Hybrid gegen Baseline ist Titel: gleicher Q, aber Rollen-F1 0 statt 1. llm_refine macht
den einzigen Absatz zu einer Überschrift.

### 8.3 Wo GenAI messbar hilft und wo nicht

| Teilfunktion | GenAI-Verfahren | konventionelle Alternative | Befund (gemessen) | Urteil |
|---|---|---|---|---|
| Alternativtexte | VLM gemma-4 | Bildunterschrift als Alt-Text | Ohne KI bleiben auf 6 von 8 Holdout-Dokumenten Abbildungen ohne Alt-Text: nicht konform. Mit KI alle konform. Qualität laut Bewerter PER-01-S1 0,97, PER-02-S1 0,95 (Holdout, n = 6) | **GenAI klar besser.** Es gibt keine konventionelle Technik, die Bildinhalte beschreibt |
| Formeln | VLM + PP-FormulaNet als Gegenprüfung | PP-FormulaNet allein | 5/5 gegen 3/5 exakt richtig (GPT.pdf). 2 Abweichungen zwischen beiden werden zur Prüfung markiert | **GenAI besser.** Lokal brauchbar als Ersatz ohne KI |

*Nachtrag 2026-11-20 (D50, E11):* In `hybrid` ist die Gegenprüfung abgeschaltet; PP-FormulaNet läuft dort nur noch, wenn das VLM ausfällt. Auf 9 Test Files blieben Formeln, Rollen und LaTeX gleich, die Formelstufe wurde 42 % kürzer (`results/e11_formula_candidates.json`).

| Struktur verfeinern | `llm_refine` (LLM, ID-gebunden) | regelbasiert | Holdout 3 : 3 : 2, ΔQ 0,000. Vorgeschlagene Lesereihenfolgen werden in 98 von 110 Fällen verworfen, weil sie keine gültige Permutation der Blöcke sind. Semantische Regeln: Überschriftenebenen (PER-08-S1) 0,52 → 0,73, Gruppierung nach Abschnitten (PER-07-S1) 0,61 → 0,47. Titel: Absatz wird fälschlich Überschrift | **kein messbarer Nutzen** bei +68 s und +0,008 Credits je Dokument |
| Struktur aus dem Seitenbild | `vlm_page_structure` (VLM) | regelbasiert | dev: T 0,930 statt 0,946, Reihenfolge 0,889 statt 0,941, Rollen-F1 0,473 statt 0,597, 134 s, 0,115 Credits | **GenAI schlechter** |
| Layout-Erkennung | Docling, DocLayout-YOLO, PP-DocLayout (Deep Learning) | regelbasiert | verlieren auf 4–6 von 6 Dokumenten, Rollen-F1 0,37–0,61 | konventionell (regelbasiert) besser |
| OCR | PaddleOCR, EasyOCR (Deep Learning) | Tesseract (LSTM, trad. ML) | F1 0,999 / 0,989 / 0,976 | Deep Learning genauer, aber langsamer und speicherhungriger |
| Sprache | – | lingua (trad. ML) | 100 % Genauigkeit | kein GenAI nötig |
| Validierung | LLM-Bewerter (S-Score) | veraPDF, pdfeval T | S misst, was T nicht sieht (Qualität von Alt-Texten, Überschriften, Linktexte), ist aber eine Modellmeinung ohne Ground Truth | **ergänzend**, nicht als Ersatz |

**Deutung:** GenAI lohnt sich dort, wo Inhalte *erzeugt* werden müssen, die im PDF nicht stehen: Bildbeschreibungen
und die Bedeutung von Formelbildern. Wo die Information im PDF schon vorhanden ist (Text, Schrift, Position,
vorhandene Tags), sind deterministische Verfahren gleich gut oder besser, schneller und reproduzierbar.

---

## 9. Auswahl je Schritt und Pipeline

### 9.1 Endkonfiguration (eingefroren 2026-11-07, auf dem Holdout gemessen)

| Schritt | `baseline` | `hybrid` | `preserve` | Beleg |
|---|---|---|---|---|
| Parsen | pikepdf | pikepdf | pikepdf | T1 |
| OCR (nur Scanseiten) | PaddleOCR, Fallback Tesseract deu+eng, dann keine | wie baseline | – | 6.1 |
| Layout / Text | pdfminer.six mit Zeichenzuordnung | wie baseline | wie baseline (Abgleich) | T2, T6b |
| Struktur | regelbasiert (XY-Cut, Schrift, TOC, Listen, Tabellen) | regelbasiert + `llm_refine` | vorhandene Tags + geprüfte Verbesserungen (leere P → Artefakt, Kopfzellen → TH) | 5.1, 7 |
| Sprache, Titel | lingua, Metadaten | wie baseline | wie baseline | T4 |
| Alt-Text | Bildunterschrift, sonst keiner | VLM gemma-4 | VLM gemma-4, wenn freigegeben | T7, 8.3 |
| Formeln | PP-DocLayout + PP-FormulaNet, regelbasierter Sprechtext (`maybe_formulas`) | VLM + PP-FormulaNet als Gegenprüfung | – | T9, 6.2 |
| Strukturbaum schreiben | pikepdf-Writer, Neuaufbau + `ua_fixups` | wie baseline | pikepdf-Writer, Preserve-Modus | 5.1 |
| Validierung | Strukturprüfungen + veraPDF (Profil nach PDF-Version) | wie baseline | wie baseline | T8 |

**Router `auto`** (Standard): Die erste zutreffende Regel gilt.

| Regel | Bedingung | Route |
|---|---|---|
| R0 | kein Text, auch nicht nach OCR | baseline |
| R1 | Strukturbaum verwendbar | preserve |
| R2 | GenAI-Nutzen (Abbildungen ohne Bildunterschrift oder ≥ 20 Zeichen in Mathe-Schriften) und LLM + VLM freigegeben | hybrid |
| R2b | GenAI-Nutzen, aber keine Freigabe | baseline (als Rückfall vermerkt) |
| R3 | Scanseiten | baseline |
| R4 | sonst | baseline |

Spalten und Tabellen lösen kein Hybrid mehr aus. Der Grund: `g_llm` brachte auf dev +0 −0 =6.

Jeder Lauf schreibt `execution_report.json`. Darin stehen:

- gewählte Pipeline mit Regel und Begründung;
- Dokumentmerkmale;
- Technologie je Schritt mit Status und Dauer;
- Entscheidungen, Rückfälle und KI-Nutzung.

### 9.2 Empfehlungen aus dem Holdout (noch nicht umgesetzt)

**Empfehlung 1:** `llm_refine` aus `hybrid` nehmen.

- Auf dem Holdout ist `fh_nollm` gleich gut wie `fh_hybrid`: 8/8 konform, T 0,974, Q 0,858.
- `fh_nollm` ist im Median doppelt so schnell (44 s statt 88 s) und kostet 37 % weniger Credits.
- Ohne llm_refine fällt die Fehlklassifikation auf Titel weg (Rollen-F1 1,0 statt 0,0).
- Auf dev war llm_refine knapp vorn (2 : 1 : 3), zusammen mit dem Holdout 5 : 4 : 5.

Weil der Holdout nicht zur Auswahl dienen sollte, ist das eine neue Entscheidung. Sie wäre als Abweichung 6 zu
dokumentieren und auf einem frischen Korpus zu bestätigen.

**Empfehlung 2:** die Bedingung `maybe_formulas` der Baseline enger fassen.

- Derzeit löst jede Abbildung die Formelerkennung aus: im Median +25 s, Formeln nur in 1 von 14 Dokumenten.
- Eine engere Bedingung (z. B. kleine, breite Abbildungen in Textzeilenhöhe) ist noch nicht gemessen.

**Empfehlung 3:** R1 bei Dokumenten mit Listen- oder Tabellenmängeln prüfen.

- Auf zwei synthetischen Fixtures war der Neuaufbau besser als `preserve` (7.3).
- Bei ISCED ist es umgekehrt (7.2).
- Eine Regel, die beides trennt, bräuchte eine Prüfung, die Tabellenverluste erkennt. pdfeval hat sie bisher nicht.

### 9.3 Router (F3)

| Menge | n | Treffer | schlechter als Oracle | mittlerer Regret | höchster Regret |
|---|---|---|---|---|---|
| dev + Holdout | 14 | 12 | 2 (ISCED, Überschriften) | 0,003 | 0,031 |
| Varianten | 6 | 6 | 0 | 0 | 0 |
| erweitert ohne KI | 15 | 13 | 2 (`tagged_memo`, `tagged_partial`) | 0,008 | 0,070 |

Gemessen:

- ISCED: Regret 0,031 nach T. Inhaltlich siehe 7.2.
- Überschriften: Hybrid wäre um ΔQ 0,014 besser gewesen. Das Dokument hat keine Abbildungen, darum R4.
- Auto ist nie besser als das Oracle. Es kann höchstens gleich gut sein, weil es eine der drei Pipelines ausführt.

---

## 10. Effizienz

| | Baseline | Hybrid | Auto | Preserve |
|---|---|---|---|---|
| Median Wandzeit (Holdout) | 35,6 s | 87,6 s | 82,8 s | 4,1 s (Ablehnung) |
| Median Wandzeit (dev) | 33,7 s | 96,8 s | 22,5 s | 5,5 s |
| Spitzen-RSS digital | 1,0–1,5 GB (mit Formelerkennung), sonst 0,15–0,25 GB | 1,4–1,6 GB | wie Route | 0,13–1,0 GB |
| Spitzen-RSS GPT.pdf (PP-FormulaNet) | 8,7 GB | 8,8 GB | 8,5 GB | – |
| Spitzen-RSS Scans (PaddleOCR) | 11–13,5 GB | 13,3 GB | 13,4 GB | – |
| Credits je Dokument (Holdout) | 0 | 0,021 | 0,017 | 0 |

Die Credits sind die von uniGPT gemeldeten Kosten. Die Remediation des gesamten Benchmarks kostete 0,96 Credits.

---

## 11. Grenzen und Abwägungen

1. **Gelegenheitskorpus.**
   - 14 Hauptdokumente aus dem Hochschulkontext, keine Zufallsstichprobe.
   - Amtliche Bekanntmachungen (db25xx, db2632) machen 4 von 14 aus und ähneln sich im Aufbau.
   - Die Ergebnisse gelten für Dokumente dieses Typs.
2. **Holdout nicht „nie gesehen“.** Der Code entstand früher an einzelnen Test Files. Die Holdout-Dokumente wurden
   nur nicht zur Auswahl dieses Benchmarks genutzt.
3. **GenAI einmal je Konfiguration.**
   - Die Schwankung der KI ist nicht gemessen (Abweichung 2).
   - Auf dev schwankte die semantische Bewertung bei identischer Struktur um bis zu ±0,05.
   - Einzelne Unterschiede kleiner als das sind nicht belastbar. Der Hybrid-Vorteil beruht dagegen auf
     veraPDF-Konformität (deterministisch) und ist davon nicht betroffen.
4. **pdfeval stammt vom selben Autor wie pdfa11y.** Unabhängig sind veraPDF, die fremden Referenzen und die
   OCR-/Formel-Ground-Truth. Bekannte blinde Flecken:
   - PER-13 erkennt verlorene Tabellen nicht (ISCED).
   - PER-11-D2 hält Formel-Nummern „(1) …“ für Listen. Das senkt den T-Score von Hybrid auf GPT.
   - PER-14 bewertet Formelbilder ohne Tags als „nicht anwendbar“.
5. **Wenige Referenzen.**
   - Fremde Referenzen gibt es nur für 4 Dokumente (2 dev, 2 Holdout).
   - Sie sind aus denselben Originalen entstanden. Das begünstigt `preserve`, das die Originalstruktur behält.
6. **Q nur teilweise.**
   - Semantisch bewertet ist der Holdout für Baseline, Hybrid und Hybrid ohne llm_refine.
   - Auf dev wurden nur `b_baseline`, `g_alt` und `g_full` bewertet, vor den Korrekturen.
   - Auto hat kein eigenes S.
7. **Synthetische Scans.** Gerenderte Seitenbilder mit künstlichem Rauschen. Echte Papierscans (Schatten, Wölbung)
   sind nicht dabei.
8. **PAC fehlt.** PAC 2024 läuft nur unter Windows. veraPDF deckt den maschinell prüfbaren Teil von PDF/UA ab, aber
   nicht alle PAC-Prüfungen.
9. **Ressourcen.** PaddleOCR und PP-FormulaNet brauchen 9–13 GB RAM. Auf dem 1&1-Server ist Paddle deshalb aus, dort
   gilt der Tesseract-Fallback.
10. **Ebenen-Konvention.** Die Überschriftenebenen des Neuaufbaus sind gegenüber den Referenzen um eins verschoben
    (5.1). Die Genauigkeit der Ebenen ist deshalb nicht Teil der Entscheidungsregel.
11. **Fixture-Ground-Truth nicht ausgewertet** (Abweichung 5).
12. **Ein Rechner, ein Lauf je Zeitmessung.** Die Zeiten zeigen Größenordnungen, keine Laufzeitverteilung.

---

## 12. Reproduktion

```bash
B="tests/Technology Testing/benchmark"
uv run --with numpy --with pillow python "$B/derive_corpus.py"        # Scans, PDF 2.0
uv run python "$B/run_matrix.py" dev                                   # Ablation (dev)
uv run python "$B/run_matrix.py" final                                 # Endkonfiguration: dev, Holdout, Kontrollen
uv run python "$B/run_matrix.py" ext                                   # erweiterter Satz ohne KI
uv run --with pyyaml python "$B/eval_matrix.py"                        # pdfeval deterministisch + Referenzen
uv run --with pyyaml python "$B/eval_matrix.py" --only '^fh_hybrid$' --semantic '^fh_hybrid$' \
       --docs '^(titel|ueberschriften|db2516|db2522|db2632|lehrreich|wissen|plagiate)$'   # je Konfiguration
uv run python "$B/score_special.py"                                    # OCR, Formeln
cd "$B" && uv run --with scipy --with pyyaml python analyze.py --split holdout --base fb_baseline
uv run --with scipy --with pyyaml python final_analysis.py             # results/final.json
```

Umgebung:

- `TESSDATA_PREFIX=var/models/tessdata` (tessdata_fast 4.1.0: deu, eng, osd);
- veraPDF 1.30;
- uniGPT-Schlüssel in der nicht versionierten `.env`.

Ergebnisdateien:

- `results/runs.jsonl` (271 Läufe);
- `results/matrix.csv` (alle Kennzahlen je Lauf);
- `results/analysis_<split>.json`;
- `results/final.json`;
- `results/ocr.json`, `results/formula.json`.

Die Ausgabe-PDFs liegen unter `var/bench/` und sind nicht versioniert, weil sie Dokumentinhalte enthalten.

---

## 13. Nachtrag 2026-11-08: `image_first` mit vier VLMs

Dieser Nachtrag ist **kein Teil des eingefrorenen Protokolls** (Abschnitte 1–12). Er prüft, wie gut die
Seitenstruktur aus dem gerenderten Seitenbild mit stärkeren externen Modellen wird. Bisher gab es dazu nur gemma-4
über uniGPT (5.1, L-SEM-04). Die Einwilligung für OpenAI, Anthropic und Gemini vom 2026-11-08 gilt nur für die Test
Files und nur für dieses Experiment.

### 13.1 Aufbau

- **Pipeline:** `image_first` ([pipelines.md](pipelines.md)). `vlm_page_structure` rendert jede Seite im Speicher
  (`render_px` 1400) und lässt das VLM Regionen mit Rolle, Box, Textanfang und Alt-Text liefern.
  `build_from_regions` bindet sie an die PDF-Zeilen (Geometrie + Textähnlichkeit ≥ 0,55). Tabellenzellen kommen aus
  der Regelstruktur.
- **Prompt:** `page-1.1` (Boxen in 0–1000; für Anthropic in Pixeln des Bildes, D26).
- **Dokumente:** 11 digitale Test Files aus dev und Holdout, 112 Seiten (ohne Scans, PDF 2.0 und Kontrollen).
  Referenzwerte gibt es nur für Beispiel, Titel und Überschriften.
- **Vergleich:** `fb_baseline` und `fh_hybrid` aus dem Benchmark (Abschnitt 9), dieselben Dokumente.
- **Ein Lauf je Konfiguration und Dokument**, ohne semantische Bewertung (nur pdfeval T, veraPDF 1.30,
  Referenzmetriken).
- **Budget:** `PDFA11Y_MAX_COST_USD` = 3 $ je Lauf; Zeitlimit 300 s je Anfrage.
- **Werkzeug:** `run_matrix.py vision`, `eval_matrix.py`, `vision_analysis.py` → `results/vision.json`.

| Konfiguration | Modell (geliefert) | Provider |
|---|---|---|
| `v_gemma` | gemma-4-31B-it | uniGPT |
| `v_openai` | gpt-5.5 (gpt-5.5-2026-04-23) | OpenAI-API |
| `v_anthropic` | claude-opus-5-5 | Anthropic-API |
| `v_gemini` | gemini-3.5-flash | Gemini-API (OpenAI-kompatibel) |

**Vor dem Lauf behobene Fehler** (alle mit Regressionstest, implementation.md §5/§7):

1. OpenAI lehnte `max_tokens` ab; Gemini-Modelle galten wegen des Präfixes `models/` als nicht verfügbar (R-11).
2. Claude liefert Pixel- statt 0–1000-Boxen; auf Beispiel waren nur 18 von 44 Regionen gebunden, danach 40 (R-10,
   D26).
3. Tabellenregionen bekamen nie Zellen, weil das regelbasierte `Table`-Element keine eigenen Seiten hat (R-09). Das
   betrifft auch frühere Benchmark-Konfigurationen mit Regionen (L-EVAL-10).
4. **Während der Auswertung:** Text, den der Autor in einem Form-XObject als Artefakt markiert hat, kam in getaggte
   Regionen (veraPDF 7.1-1/-2 auf Erstsemester in allen VLM-Läufen). Der Regionenweg übernimmt jetzt die Artefakte des
   Regel-Passes (R-12). Erstsemester wurde danach für `v_anthropic` und `v_gemma` neu gerechnet. Der Lauf von
   `v_openai` auf Erstsemester stammt **von vor dieser Korrektur** (nicht wiederholt, ≈ 2,34 $). db2516, db2518 und
   db2522 enthalten ebenfalls solche Spans. Ihre VLM-Läufe waren schon vorher konform und wurden nicht wiederholt.

Ersetzte Läufe liegen unter `var/bench/superseded/` (`v_anthropic_page-1.0`, `*_tables-bug`,
`*_form-artifact-bug`).

### 13.2 Ergebnis

Mittelwerte über 11 Dokumente, Referenzwerte über 3 Dokumente. Quelle: `results/vision.json`, Läufe vom 2026-11-08.

| Kennzahl | `fb_baseline` | `fh_hybrid` | `v_gemma` | `v_openai` | `v_anthropic` |
|---|---|---|---|---|---|
| veraPDF-konform | 4/11 | **10/11** | 8/11 | 9/11 ¹ | **10/11** |
| verletzte veraPDF-Regeln (Mittel) | 1,36 | **0,27** | 0,64 | 0,55 ¹ | **0,27** |
| T (pdfeval) | 0,944 | **0,971** | 0,942 | 0,957 | 0,958 |
| Lesereihenfolge (Referenz) | 0,882 | 0,869 | 0,902 | 0,936 | **0,941** |
| Rollen-Makro-F1 (Referenz) | **0,836** | 0,537 | 0,252 | 0,282 | 0,282 |
| Überschriften-F1 (Referenz) | 0,527 | 0,549 | 0,453 | **0,584** | **0,584** |
| gebundene VLM-Regionen | – | – | 0,63 | 0,83 | **0,86** |
| nicht abgedeckte Zeilen | – | – | 2441 | 476 | 300 |
| Seiten mit Regel-Fallback | – | – | 3 | 0 | 0 |
| Abbildungen / H1 / TOC | 102 / 81 / 1 | 100 / 81 / 1 | 44 / 147 / 0 | 73 / 147 / 0 | 79 / 101 / 0 |
| Median Laufzeit je Dokument | 15 s | 39 s | 59 s | 149 s | 43 s |
| Kosten (11 Dokumente) | 0 | 0,16 Credits | 0,14 Credits | ≈ 8,77 $ ² | 3,70 $ ³ |

¹ Erstsemester vor der Korrektur R-12 (veraPDF 7.1-1/-2 und 5-1). Nach der Korrektur wurde der Lauf nicht wiederholt.
Bei Claude und gemma verschwand 7.1 durch die Korrektur vollständig. Für OpenAI ist das zu erwarten, aber nicht
gemessen.
² Geschätzt aus den gemeldeten Tokens (0,230 M Eingabe, 0,254 M Ausgabe) mit Listenpreisen aus Drittquellen
(5 $ / 30 $ je 1 M Tokens; [apidog](https://apidog.com/blog/gpt-5-5-pricing/),
[G2](https://www.g2.com/articles/openai-api-pricing)). Nicht vom Anbieter bestätigt.
³ Vom Provider-Adapter aus den Tokens berechnet (Preistabelle in `anthropic_provider.py`: 4 $ / 20 $ je 1 M; 0,294 M Eingabe, 0,126 M Ausgabe).

Die Token-Summen stehen je Konfiguration in `results/vision.json` (`tok_in`, `tok_out`).

**Gemini (ausgeschlossen).** Der Gemini-Schlüssel ist ein kostenloser Tarif. Nach wenigen Seiten antwortete die API
mit HTTP 429 („You exceeded your current quota“). Nur 12 von 112 Seiten (11 %) haben ein Gemini-Ergebnis; die übrigen
fielen auf die Regelstruktur zurück. `vision_analysis.py` schließt Konfigurationen mit weniger als 95 % VLM-Seiten aus
den Mittelwerten aus. Vollständig mit Gemini lief nur Beispiel (3 Seiten): 37 von 44 Regionen gebunden, T 0,968,
Lesereihenfolge 0,874, Rollen-F1 0,406, Überschriften-F1 0,968, konform. Auf demselben Dokument erreichten Claude
0,921 und gpt-5.5 0,905 in der Lesereihenfolge. Ein Dokument reicht für keinen Vergleich. Gemini ist für diese
Aufgabe **nicht bewertet**. Die gemeldeten Tokens (17,2 k Eingabe, 11,2 k Ausgabe) ergeben mit Drittquellen-Preisen
(1,50 $ / 9 $ je 1 M; [apidog](https://apidog.com/blog/gemini-3-5-flash-pricing/),
[CloudZero](https://www.cloudzero.com/blog/gemini-pricing/),
[MetaCTO](https://www.metacto.com/blogs/the-true-cost-of-google-gemini-a-guide-to-api-pricing-and-integration))
etwa 0,13 $. Der kostenlose Tarif berechnet nichts.

### 13.3 Befunde

1. **Stärkere VLMs verbessern den Bildweg deutlich, aber nicht über Hybrid.**
   - Claude und gpt-5.5 binden 83–86 % der Regionen an Textzeilen (gemma 63 %). Sie lassen 300–476 statt 2441
     Zeilen unabgedeckt und brauchen keinen Seiten-Fallback.
   - Bei der Konformität erreicht Claude den Hybrid-Wert (10/11). Beim T-Score bleiben alle VLMs unter Hybrid
     (0,958 gegen 0,971).
2. **Lesereihenfolge ist die Stärke des Bildwegs.** Auf den drei Referenzdokumenten liegen Claude (0,941) und
   gpt-5.5 (0,936) über Regel (0,882) und Hybrid (0,869). Das beruht auf 3 Dokumenten und einem Lauf; die Streuung
   ist nicht gemessen.
3. **Rollen sind die Schwäche.** Die Rollen-F1 liegt bei 0,25–0,28 gegen 0,84 für die Regelstruktur. Gemessen sind
   zwei Ursachen:
   - Das Region-Schema hat keine TOC-Rolle. Inhaltsverzeichnisse werden P oder L (TOC-Zählung 0 gegenüber 1).
   - Die Überschriften sind flacher: gemma und gpt-5.5 setzen 147 H1, die Regelstruktur 81.
4. **Abbildungen.** Die VLMs melden 44–79 Abbildungen, die Regelstruktur 102. Nicht gemeldete Grafiken werden
   Layout-Artefakte. Ob das richtig ist (dekorativ oder übersehen), ist **nicht ausgewertet**.
5. **Tabellen ohne Linien bleiben ohne Zellen.** ISCED: Die VLMs erkennen die Tabellen. Der Regelextraktor findet aber
   keine Zellen, deshalb werden sie P mit `table_without_cells`. Das Schema lässt das VLM keine Zellen liefern.
6. **Kosten und Zeit.**
   - Claude war schneller (Median 43 s) und günstiger (3,70 $) als gpt-5.5 (149 s, ≈ 8,77 $).
   - gpt-5.5 ist ein Reasoning-Modell; es erzeugte etwa doppelt so viele Ausgabe-Tokens (0,254 M gegen 0,126 M).
   - Hybrid kostet 0,16 Credits und erreicht Konformität und T besser.
7. **Ein Teil der Fehler lag in der Pipeline, nicht im Modell.** Pixelboxen, Tabellenzuordnung und Form-XObject-
   Artefakte waren Fehler im regionenbasierten Aufbau (R-09, R-10, R-12). Sie hatten die frühere Bewertung des
   Bildwegs (5.1) mit verschlechtert.

**Urteil nach der Entscheidungsregel (3.4):** `image_first` bleibt **nicht Standard**. Kein VLM schlägt Hybrid in T
oder Konformität. Die externen Modelle kosten Dollar je Seite, Hybrid nur uniGPT-Credits (die Einheiten sind nicht
direkt vergleichbar). Als
Ergänzung ist die Lesereihenfolge aus dem Seitenbild ein Kandidat. Ihr Nutzen ist mit 3 Referenzdokumenten aber nicht
belastbar (Vorschläge in [limitations.md](limitations.md), L-SEM-04).

### 13.4 Reproduktion

```bash
B="tests/Technology Testing/benchmark"
uv run python "$B/run_matrix.py" vision --only '^v_(gemma|openai|anthropic|gemini)$'   # braucht die Schlüssel in .env
cd "$B" && uv run --with pyyaml python eval_matrix.py --only '^v_'
uv run --with scipy --with pyyaml python vision_analysis.py                          # results/vision.json
```

## 14. Nachtrag 2026-11-12: Tabellenerkennung auf GPT.pdf

**Anlass.** In PAC erschienen zwei der drei Tabellen auf Seite 4 von GPT.pdf als einzelne P. Die regelbasierte
Erkennung (pdfplumber, Strategie `lines/lines`) findet nur Tabellen mit Linien in beide Richtungen. Die Autorin bat
darum, Dokumentanalyse-Werkzeuge und uniGPT-Modelle zu vergleichen, nur an GPT.pdf.

### 14.1 Aufbau

- **Referenz:** `tests/Technology Testing/benchmark/tables/gt_gpt.json`, 5 Tabellen (S. 4: T1 nur waagrechte
  Linien, T2 Gitter mit zweizeiligem Kopf und 2 zusammengefassten Zellen, T3 nur Hintergrundfläche; S. 10: T4
  breite Matrix ohne senkrechte Linien; S. 13: T5 gescannte Tabelle). Annotiert von Claude aus Seitenbildern und
  Textebene (2026-11-12). Kopfzellen in der ersten Spalte zählen außer bei T3 nicht als Fehler. Zwei Verzeichnisse
  ohne Linien (S. 11, 12) gelten als uneindeutig und werden getrennt ausgewiesen.
- **Verfahren:** pdfa11y-Regeln (Baseline-Lauf `run-3b00b051cb4e`); pdfplumber `lines/lines`, `text/lines`,
  `text/text`; OpenDataLoader 2.5.15 `default` und `cluster`; Docling 2.142.0 TableFormer `accurate` ohne und mit
  eigener OCR; PaddleOCR 3.7.0 `TableRecognitionPipelineV2`; uniGPT-Modelle mit je einem Aufruf pro Seite (alle 13
  Seiten, damit Fehltreffer zählen). Die Modelle erhalten die Textsegmente der Seite (Wörter einer Zeile, getrennt
  bei Lücken > 1,2 × Schriftgröße, mit IDs und Positionen) und, wenn sie Bilder verarbeiten, das Seitenbild. Sie
  antworten mit Zellen, die auf Segment-IDs verweisen; eigener Text ist nicht möglich.
- **Modelle:** uniGPT bietet über die API nur gemma-4-31B-it, gemma-3-27b-it, DeepSeek-V4-Flash, Llama-3.3-70B,
  gpt-oss-120b, mistral-small und Apertus-8B an. Qwen3.5-35B-A3B, Qwen3.8-27B, Muse-Glimmer-30B, mistral-small-4,
  medgemma und die externen Modelle antworteten mit HTTP 403 („not available for this API key“). Apertus-8B steht
  in `/v1/models`, wurde aber mit HTTP 400 („Invalid model name“) abgelehnt.
- **Maße:** erkannt (Text-Jaccard ≥ 0,5 mit der Referenztabelle derselben Seite), Zellgenauigkeit (Anteil der
  Rasterpositionen mit gleichem Text), Form (Zeilen × Spalten), Kopfzellen-F1, zusammengefasste Zellen,
  Fehltreffer. Ein Lauf je Verfahren. Skript `table_bench.py`, Ergebnis `results/tables_gpt.json`.

### 14.2 Ergebnis

| Verfahren | erkannt | Zellgenauigkeit | Form | Kopf-F1 | Zusammengef. Zellen | Fehltreffer (Seite) |
|---|---|---|---|---|---|---|
| pdfa11y-Regeln (pdfplumber `lines`) | 1/5 | 0,184 | 1/5 | 0,312 | 0/2 | – |
| pdfplumber `text/lines`, `text/text` | 0/5 | 0 | 0/5 | – | 0/2 | fast jede Seite eine Ganzseiten-„Tabelle“ |
| OpenDataLoader `default` / `cluster` | 1/5 / 2/5 | 0,184 / 0,184 | 1/5 | 0,312 / 0,412 | 0/2 | – |
| PaddleOCR TableRecognitionV2 | 4/5 | 0,754 | 4/5 | 0 (keine Kopfzellen) | 0/2 | – |
| Docling TableFormer, ohne OCR | 4/5 | 0,784 | 4/5 | 0,714 | 0/2 | 1 (Inhaltsverzeichnis), 7 |
| Docling TableFormer, mit OCR | 5/5 | 0,984 | 5/5 | 0,714 | 0/2 | 1, 7 |
| uniGPT gemma-3-27b-it | 2/5 | 0,200 | 1/5 | 0,387 | 0/2 | 2, 3, 5, 6, 8, 9 |
| uniGPT Llama-3.3-70B (nur Text) | 2/5 | 0,340 | 1/5 | 0,333 | 0/2 | 1; S. 4 ungültiges JSON |
| uniGPT mistral-small (nur Text) | 4/5 | 0,720 | 2/5 | 0,863 | 2/2 | – |
| uniGPT gpt-oss-120b (nur Text) | 5/5 | 0,967 | 5/5 | 0,962 | 2/2 | 2, 7, 8, 9 |
| uniGPT DeepSeek-V4-Flash (Bild + Text) | **5/5** | **1,000** | **5/5** | **1,0** | **2/2** | 7 |
| uniGPT gemma-4-31B-it (Bild + Text) | **5/5** | **1,000** | **5/5** | **1,0** | **2/2** | 7 |
| uniGPT gemma-4-31B-it (nur Text) | **5/5** | **1,000** | **5/5** | **1,0** | **2/2** | 7 |

Aufwand der Modelle (Summe der 13 Seitenaufrufe, 3 parallel; Credits laut uniGPT-Antwortkopf): gemma-4 99 s,
0,026; gemma-4 nur Text 68 s, 0,023; DeepSeek 108 s, 0,044; gpt-oss 371 s, 0,033; Llama 212 s, mistral-small 66 s,
gemma-3 344 s (je 0 laut Kopf). Laufzeiten von Docling und PaddleOCR wurden nicht gemessen.

### 14.3 Befunde

- Linienbasierte Verfahren (pdfa11y-Regeln, pdfplumber `lines`, OpenDataLoader) finden nur die Gittertabelle T2,
  und auch dort ohne zweite Kopfzeile und ohne zusammengefasste Zellen. Textbasierte pdfplumber-Strategien sind ohne
  Kandidatenauswahl unbrauchbar.
- Docling erkennt alle Tabellen, aber keine zusammengefassten Zellen und keine zweite Kopfzeile; es meldet das
  Inhaltsverzeichnis als Tabelle.
- gemma-4 und DeepSeek bilden alle fünf Tabellen fehlerfrei nach, einschließlich zweizeiligem Kopf, Spannen,
  Zeilenköpfen in T3 und der gescannten Tabelle (über die OCR-Textebene). gemma-4 braucht das Seitenbild dafür
  nicht.
- Alle drei besten Modelle und Docling melden auf Seite 7 eine zweispaltige Liste (Link | Bewertung „descriptive“)
  als Tabelle. In der Referenz ist sie keine Tabelle; inhaltlich ist sie eine Schlüssel-Wert-Liste.
- Der Schutz „IDs gültig, Konfidenz ≥ 0,7, mindestens 2 × 2“ änderte bei den guten Modellen nichts; er filtert
  den Fehltreffer auf Seite 7 nicht.
- **Grenzen:** ein synthetisches Testdokument mit sauberen Tabellen, eine Referenz ohne zweite Annotation, ein Lauf
  je Verfahren (Modellstreuung nicht gemessen). Ob das Ergebnis auf echte Dokumente übertragbar ist, ist offen.

## 15. Nachtrag 2026-11-17: OCR-Engines für die Uni-VM

Frage des Autors: Welche OCR ist schneller und mindestens so gut wie die aktuelle, damit Scans auf der Uni-VM schneller
laufen? Anlass: PaddleOCR brauchte auf der VM 92–112 s für die eine Scanseite von GPT.pdf (Laufprotokolle der VM).

### 15.1 Aufbau

- **Eingaben:** die vier Scan-Varianten aus 6.1 (db2518 und Plagiate, sauber und verrauscht, je 4 Seiten, gerenderte
  Scans) und Seite 13 von GPT.pdf (echte Rasterseite, nur Zeit).
- **Metrik:** Wort-F1 und Umlaut-Recall gegen die Textschicht der Digitalfassung, wie `score_special.py`; Zeit eines
  frischen Prozesses einschließlich Start, Import, Modell-Laden, Rendern bei 300 dpi und Erkennung; Spitzen-RSS über
  `/usr/bin/time`. Gemessen wird nur die OCR, nicht die ganze Pipeline.
- **Rechner:** Mac des Autors und Uni-VM (AMD EPYC, 8 vCPU, 16 GB, Paddle ohne oneDNN wegen R-24), je ein Lauf,
  nacheinander, die API der VM ohne Last.
- **Versionen:** paddleocr 3.7.0 / paddlepaddle 3.3.1, rapidocr 3.10.0 / onnxruntime 1.31.0, Tesseract 5.5.3 (Mac,
  tessdata_fast) bzw. 5.3.4 (VM, Ubuntu-Paket), jeweils `deu+eng`.
- **Kandidaten:** PaddleOCR mit den Modellgrößen PP-OCRv6 medium (aktueller Standard), small, tiny und PP-OCRv5 mobile,
  zum Teil mit verkleinerter Detektion (`text_det_limit_side_len` 1600); RapidOCR (dieselben PP-OCR-Modelle über ONNX
  Runtime) mit Standardeinstellungen und in „voller Auflösung“ (keine Verkleinerung auf 2000 px, kein
  Zeilen-Drehklassifikator, wie `paddle_runner.py`); Tesseract seriell und mit 4 Seiten parallel; EasyOCR 1.7.2 (nachträglich, gleicher Aufbau).
- Skripte: `tests/Technology Testing/scripts/ocr_engines/`; Rohdaten: `results/e8_ocr_engines.json`.

### 15.2 Ergebnis (Uni-VM)

| OCR | F1 sauber | F1 verrauscht | Umlaut-Recall | Zeit je Scan (4 S.) | GPT S. 13 | Spitzen-RSS |
|---|---|---|---|---|---|---|
| PaddleOCR PP-OCRv6 medium (aktuell) | 0,994 | 0,993 | 0,998 | 453 s | 96 s | 7,1 GB |
| PaddleOCR PP-OCRv6 medium, Detektion 1600 px | 0,994 | 0,995 | 0,998 | 201 s | 34 s | 2,3 GB |
| PaddleOCR PP-OCRv6 small | 0,993 | 0,973 | 0,974 | 128 s | 29 s | 3,5 GB |
| PaddleOCR PP-OCRv6 tiny | 0,993 | 0,993 | 1,0 | 63 s | 18 s | 2,7 GB |
| PaddleOCR PP-OCRv5 mobile (latin) | 0,996 | 0,994 | 1,0 | 135 s | 31 s | 3,4 GB |
| RapidOCR PP-OCRv5 mobile, Standard | 0,984 | 0,985 | 0,958 | 11 s | 4 s | 0,9 GB |
| **RapidOCR PP-OCRv5 mobile, volle Auflösung** | **0,995** | **0,996** | **1,0** | **15 s** | **6 s** | 2,0 GB |
| RapidOCR PP-OCRv6 tiny, volle Auflösung | 0,993 | 0,992 | 1,0 | 9 s | 4 s | 1,6 GB |
| RapidOCR PP-OCRv6 small, volle Auflösung | 0,996 | 0,985 | 0,996 | 17 s | 6 s | 2,1 GB |
| RapidOCR PP-OCRv6 medium, volle Auflösung | 0,994 | 0,993 | 0,998 | 63 s | 15 s | 3,6 GB |
| EasyOCR 1.7.2 (`de`, `en`) | 0,993 | 0,990 | 1,0 | 87 s | 24 s | 4,7 GB |
| Tesseract deu+eng | 0,979 | 0,964 | 0,971 | 16 s | 2 s | 0,2 GB |
| Tesseract deu+eng, 4 Seiten parallel | 0,979 | 0,964 | 0,971 | 6 s | 2 s | 0,2 GB |

Auf dem Mac sind die Erkennungswerte gleich (gleiche Modelle, deterministisch; Tesseract wegen anderer Version und
Sprachdaten leicht abweichend), die Zeiten kürzer: aktuell 232 s je Scan, RapidOCR v5 mobile voll 8,9 s, Tesseract
parallel 3,6 s. Spitzen-RSS des aktuellen Modells auf dem Mac 12,1 GB.

### 15.3 Befunde

- RapidOCR mit PP-OCRv5 mobile in voller Auflösung erkennt so gut wie die aktuelle Konfiguration (F1 0,995/0,996
  gegen 0,994/0,993, Umlaute 1,0) und ist auf der VM 29-mal schneller je Scan (15 s statt 453 s) und 17-mal auf der
  GPT-Seite (6 s statt 96 s), bei 2,0 statt 7,1 GB Spitzen-RSS.
- Der Gewinn kommt vor allem von der Laufzeitumgebung, nicht vom Modell: dieselben PP-OCRv5-mobile-Modelle brauchen in
  Paddle (ohne oneDNN) 135 s, in ONNX Runtime 15 s.
- Die Standardeinstellungen von RapidOCR kosten Qualität (F1 0,984, Umlaute 0,958), weil die Seite auf 2000 px
  verkleinert wird.
- Tesseract ist am schnellsten und sparsamsten, verliert aber 1,5–3 Prozentpunkte F1 und Umlaute; auf der GPT-Seite
  fehlen Wörter („Figure“, „Formula“, „Diagram“).
- EasyOCR (nachgemessen auf Frage des Autors) erkennt fast so gut (F1 0,993/0,990), ist auf der VM aber langsamer als
  RapidOCR v6 medium (87 s gegen 63 s je Scan) und braucht mehr Speicher (4,7 GB); im Pipeline-Vergleich nicht getestet.
- Auf der GPT-Seite lesen alle Paddle- und RapidOCR-Varianten denselben Text; sie unterscheiden sich nur in der
  Worttrennung der Testzeile „äöü ß éñ“.
- **Grenzen:** Wort-F1 bewertet keine Positionen; deshalb folgte der Pipeline-Vergleich in 15.4. Gerenderte statt
  echter Papierscans, 17 Seiten, ein Lauf je Messung.

### 15.4 Pipeline-Vergleich (Mac, ohne KI)

- **Aufbau:** Pipelines `paddleocr` und `rapidocr` (gleich bis auf `text_recovery`; Regeln für Struktur, kein
  Kontrast- und Formelschritt), je ein Lauf ohne Cache auf den 4 Scans, GPT.pdf, `fixtures/pilot/scanned.pdf` und
  `fixtures/eval/scanned_memo.pdf`. Struktur mit `score_reference.py` gegen die Regel-Struktur derselben Pipeline auf
  den digitalen Originalen (gesamtmitdb2518.pdf, info_plagiate_prueflinge.pdf, `table.pdf`, `memo.pdf`), also gegen
  das, was die Regeln mit fehlerfreiem Text liefern; pdfeval nur deterministisch (T).
- **Erster Versuch, RapidOCR mit PP-OCRv5 mobile:** gleiche Wort-F1, aber zerstückelte Zeilen (240 statt 132 Kästen
  auf einem Scan, 60 statt 23 auf GPT S. 13). Folge: Überschriften und die Liste im Memo gingen verloren, mittlerer
  Referenzwert 0,723 gegen 0,788. Verworfen. Mit PP-OCRv6 entsprechen die Kästen PaddleOCR (23, 37, 18, 96/97,
  131/132).

| Eingabe | OCR-Zeit PaddleOCR → RapidOCR v6 medium (tiny) | Wort-F1 | T | Referenzwert (combined) |
|---|---|---|---|---|
| db2518 sauber | 224 → 68 s (9 s) | 0,999 / 0,999 (0,996) | 0,995 gleich | 0,849 → 0,805 (0,785) |
| db2518 verrauscht | 219 → 46 s (5 s) | 0,999 / 0,999 (0,994) | 0,995 gleich | 0,804 → 0,809 (0,746) |
| Plagiate sauber | 247 → 51 s (5 s) | 0,990 / 0,990 (0,991) | 0,986 → 0,988 (0,987) | 0,759 → 0,765 (0,753) |
| Plagiate verrauscht | 248 → 53 s (5 s) | 0,987 / 0,988 (0,990) | 0,990 gleich | 0,716 → 0,726 (0,679) |
| GPT.pdf (1 Scanseite) | 52 → 10 s (2 s) | – | 0,914 gleich | – |
| pilot/scanned.pdf | 58 → 13 s (2 s) | – | 1,0 gleich | 0,661 gleich |
| eval/scanned_memo.pdf | 55 → 12 s (2 s) | – | 1,0 gleich | 0,942 → 0,952 (0,942) |

Alle Läufe erfolgreich, veraPDF in allen Varianten gleich (6 konform, GPT.pdf mit dieser verkürzten Pipeline 2
verletzte Regeln). Mittlerer Referenzwert: PaddleOCR 0,788, RapidOCR v6 medium 0,787, v6 tiny 0,761. RapidOCR mit
den Erkennungsschwellen von PaddleOCR (Box 0,6, Unclip 1,5, keine Dilatation, kein Score-Filter) brachte nichts
(medium 0,782, tiny 0,746).

### 15.5 Befunde und Entscheidung (D47)

- Nach der Vergleichsregel (Protokoll) gewinnt RapidOCR v6 medium 6 von 7 Eingaben (2 über den Referenzwert, 4
  Gleichstände über die Laufzeit) und verliert 1 (db2518 sauber, Überschriften). v6 tiny verliert 3 und scheidet aus.
- Die Struktur auf OCR-Seiten reagiert empfindlich auf kleine Unterschiede in den Kästen: dasselbe PaddleOCR-Modell
  ergibt 0,849 auf dem sauberen und 0,804 auf dem verrauschten Scan desselben Dokuments. Die eine Niederlage liegt in
  dieser Größenordnung.
- **Entscheidung:** `baseline`, `hybrid` und `auto` nutzen `rapidocr` mit `model_size: medium`; Fallback
  `paddleocr` → `tesseract_ocr` → `none`. Auf der VM bedeutet das etwa 63 statt 453 s je 4-Seiten-Scan (15.2). Seit
  2026-11-17 auf der VM eingespielt: GPT.pdf (`baseline`) 17 s für die Scanseite statt 92–112 s, dieselben 23 Zeilen.
- Rohdaten: `results/e8_ocr_engines.json` (Schlüssel `pipeline_ab`).

### 15.6 Nachtrag 2026-11-18: Box-Vergrößerung 1,5

Die KI-Prüfung des Autors fand in der VM-Ausgabe von GPT.pdf (RapidOCR) auf Seite 13 drei Fehler, die mit PaddleOCR
nicht auftraten: Tabelle fehlt (PER-13), Tabellenzellen als H3/H4 (PER-08), „ß éñ“ als „ßéñ“ (PER-19). Ursache war
die Box-Vergrößerung von RapidOCR (`unclip_ratio` 1,6 statt 1,5 bei PaddleOCR): leicht andere Zeilen, daraufhin ließen
Regeln und `llm_refine` die Zellen als Überschriften stehen, und `genai_tables` verwarf die Tabelle („text belongs to
['H3', 'H4']“). Mit 1,5 (nur dieser Wert, nicht alle Paddle-Schwellen wie in 15.4) auf der VM:

- `auto` auf GPT.pdf: Tabelle 4×3 angenommen, keine Überschriften in der Tabelle, „ß éñ“, veraPDF-konform, OCR 17 s.
- Regel-Pipeline `rapidocr` auf den 7 Eingaben: Wort-F1 wie PaddleOCR (0,999 / 0,999 / 0,990 / 0,988), veraPDF
  unverändert, Referenzwert 0,803 / 0,807 / 0,746 / 0,731 / 0,661 / 0,952 (Mittel 0,784; PaddleOCR 0,788). OCR-Zeit
  48–54 s je 4-Seiten-Scan, 16–18 s je Einzelseite.
- Rohdaten: `results/e8_ocr_engines.json` (Schlüssel `vm_unclip15_check`).

## 16. Nachtrag 2026-11-18: Formelschritt auf der Uni-VM

Frage des Autors: Warum dauert GPT.pdf auf der VM trotz RapidOCR so lange wie lokal? Die lokal gerechneten Schritte
sind auf der VM etwa doppelt so langsam; der größte ist `formula_recognition` (60 s auf der VM, 29–34 s auf dem Mac).

- **Zeitanteile** (Lauf run-4d08969936d4, aus Zeitstempeln): PP-DocLayout_plus-L auf 3 Kandidatenseiten ≈ 18 s,
  6 VLM-Aufrufe ≈ 5 s, Gegenprüfung mit PP-FormulaNet_plus-M ≈ 37 s.
- **Modellgrößen** (VM, je ein frischer Prozess; `results/e9_formula_vm.json`):

| Modell | Laden | Rechnen | Gesamt | Ergebnis auf GPT.pdf |
|---|---|---|---|---|
| PP-DocLayout_plus-L (aktuell) | 1,8 s | 13,7 s | 18,7 s | 6 Formeln + 1 Fehltreffer (0,59) |
| PP-DocLayout-L | 5,9 s | 8,4 s | 17,3 s | 6 Formeln |
| PP-DocLayout-M | 3,2 s | 3,2 s | 9,2 s | 6 Formeln, Inline-Formel nur 0,66 (< `inline_min_conf` 0,75) |
| PP-DocLayout-S | 3,4 s | 1,1 s | 7,2 s | 5 Formeln, Inline-Formel fehlt |
| PP-FormulaNet_plus-M (aktuell) | 8,8 s | 23,3 s | 35,1 s | 3/5 exakt gegen T9 |
| PP-FormulaNet_plus-S | 11,6 s | 4,4 s | 18,8 s | 2/5 exakt |
| PP-FormulaNet-S | 12,7 s | 4,2 s | 19,8 s | 2/5 exakt |

- oneDNN: PP-DocLayout bricht weiter ab (R-24); PP-FormulaNet ohne oneDNN gleich schnell (34,3 s).
- ONNX über PaddleOCRs High-Performance-Inference: nicht installierbar, das Paket `ultra_infer` liegt nur auf
  `paddle-model-ecology.bj.bcebos.com` und war von der VM aus nicht erreichbar (Zeitüberschreitung).
- **Befund:** Kleinere Modelle sparen nur Zeit, wenn man schlechtere Ergebnisse hinnimmt (Inline-Formel, LaTeX).
  Nicht umgesetzt.

