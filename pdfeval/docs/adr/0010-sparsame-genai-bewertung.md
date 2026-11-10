# ADR-0010: Sparsame GenAI-Bewertung (Scoring-Konfiguration 1.2.0)

**Status:** angenommen (2026-11-10)

## Kontext

- Die semantische Bewertung kostete im Pipeline-Benchmark im Median **30 Aufrufe und 0,046 Credits je Dokument**
  (42 Bewertungen, `--depth quick`, DeepSeek-V4-Flash). Die Remediation mit `hybrid` kostete 0,017 Credits je
  Dokument. Die Bewertung war damit rund dreimal so teuer wie die Reparatur.
- Feste Wiederholungen bringen wenig: In der Validierung vom 2026-11-04 (evaluation-report.md 2.1) lagen 37 von 37
  Items (gemma-4) bzw. 29 von 37 (DeepSeek) in allen drei Läufen gleich.
- DeepSeek-V4-Flash erzeugt überwiegend Reasoning-Tokens (61 015 Ausgabe-Tokens gegenüber 8 699 bei gemma-4 für
  dieselben Items).

## Entscheidung

1. **Adaptive Wiederholung** (`semantic.repeat_policy: adaptive`, `--depth deep`): Jedes Item wird einmal
   bewertet. Weitere Läufe bis `repeats` (3) folgen nur, wenn das Urteil an der Bestehensgrenze liegt
   (`adaptive_borderline_scores: [2, 3]`; die Grenze 0,75 · 4 = 3 liegt zwischen diesen Stufen) oder die Konfidenz
   unter `adaptive_min_confidence` (0,6) liegt. **Höchstnote 4** (`adaptive_verify_scores: [4]`): ein
   Bestätigungslauf; weicht er um mehr als eine Stufe ab, folgt der dritte. Grund ist die Validierung unten (zwei
   Erstläufe mit 4 wurden danach mit 0 bzw. 2 bewertet) und die ungleichen Fehlerkosten: Eine zu hohe Note verdeckt
   eine Barriere. Die bisherige feste Wiederholung bleibt als `--depth full`.
2. **Überspringen bei festem Q** (`semantic.skip_when_q_capped: true`): Greift ein Deckel (Blocker-Fail oder
   `integrity_failed`) und ist α·T ≥ Deckel, ist Q für jedes S in [0, 1] gleich dem Deckel. Die deterministischen
   Regeln laufen deshalb zuerst; die GenAI-Bewertung entfällt, Q wird als `capped` ausgewiesen. Erzwingen mit
   `--semantic-when-capped`.
3. **Deterministische Vorfilter** (`semantic.prefilter: true`): Nur wo die Rubrik den Fall ausdrücklich als Stufe 0
   nennt, wird ohne Modell bewertet (`method: deterministic`):
   - PER-01-S1 und PER-02-S1: Platzhalter-Alternativtext (leer, Dateiname, „Bild“; `is_placeholder_alt`);
   - OPE-06-S1: Überschrift besteht nur aus einer Nummer (Rubrik: „z. B. nur Nummer“).
4. **Kleinere Stichprobe in `quick`** (`sampling.max_items_quick: 3`).
5. **Grundlage von S** im Bericht (`scores.S_basis`): bewertete Items, davon GenAI und deterministisch, an der
   Grenze, wiederholt. Ein S aus wenigen Items ist weniger belastbar.
6. **Reasoning-Steuerung** als Option (`semantic.reasoning_effort`, `PDFEVAL_REASONING_EFFORT`), Standard aus. Sie
   wird mitgesendet und geht in den Cache-Schlüssel ein. Live-Probe 2026-11-10 (ein Prompt ohne Dokumentinhalt):
   `low` halbierte die Reasoning-Tokens (518 → 242) bei gleichem Urteil; die Variante `reasoning: {effort: low}`
   änderte das Urteil (3 → 4) und wurde nicht übernommen.

## Validierung (2026-11-10)

Aufbau: drei Test Files nach `hybrid`-Remediation (Benchmark-Läufe `fh_hybrid`: Titel, Überschriften, db2516),
Bewerter uniGPT DeepSeek-V4-Flash, je Variante ein Lauf mit frischem Cache. Skript
`tests/Technology Testing/benchmark/semantic_efficiency.py`, Ergebnis `results/semantic_efficiency.json`. Kosten des
Validierungslaufs ≈ 0,24 Credits.

| Messung | Ergebnis |
|---|---|
| `quick` 1.2.0 gegen 1.1.0: bewertete Items (= Aufrufe ohne Cache) | Titel 6 → 6, Überschriften 13 → 12, db2516 79 → 51 (−35 %) |
| `quick` 1.2.0 gegen 1.1.0: S | 0,750 → 0,750; 0,571 → 0,491; 0,783 → 0,807. Stichprobe und Lauf unterscheiden sich; Modellstreuung und Stichprobeneffekt sind mit einem Lauf nicht trennbar |
| `deep` adaptiv mit Bestätigungsregel gegen `full`, Überschriften (13 Items) | 23 statt 39 Aufrufe (−41 %); dieselben 2 Items `inconclusive` wegen Streuung wie bei `full`. Ohne Bestätigungsregel: 17 Aufrufe, aber beide instabilen Items unerkannt |
| Überspringen bei festem Q (rückblickend auf 42 Benchmark-Bewertungen) | hätte bei 3 Bewertungen gegriffen (GPT.pdf, Blocker), 310 von 2 634 Antworten (12 %) |
| Vorfilter | auf den drei Dokumenten nicht ausgelöst (keine Platzhalter-Alt-Texte, keine reinen Nummern-Überschriften); Wirkung auf realen Dokumenten **nicht gemessen** |
| `reasoning_effort: low` gegen Standard (`quick`, 69 gemeinsame GenAI-Items) | 60 exakt gleich (87 %), 66 innerhalb einer Stufe (96 %); Credits 0,0995 → 0,0930 (−7 %); Ausgabe-Tokens Überschriften −30 %, db2516 −13 %, Titel 0 % |

**Entscheidung zu `reasoning_effort`:** bleibt aus. Die Ersparnis (−7 % Credits) ist klein, und ob die
Abweichungen in 9 von 69 Items über die normale Modellstreuung hinausgehen, ist mit einem Lauf nicht zu klären.

## Nicht umgesetzt

- **Bündeln mehrerer Items in einem Aufruf.** Die Items könnten sich gegenseitig beeinflussen (Positions- und
  Kontrasteffekte). Ohne Vergleich mit der Einzelbewertung wäre das eine Änderung des Messinstruments.
- **Ein anderes Bewertermodell.** gemma-4 ist günstiger, aber das Reparaturmodell; der Bewerter muss unabhängig sein.

## Folgen

- Ergebnisse mit config 1.2.0 sind mit 1.1.0 nicht direkt vergleichbar (andere Stichprobe in `quick`, Vorfilter).
  `scoring_config_version` steht in jedem Bericht.
- Bei adaptiver Wiederholung beruhen niedrige Urteile (0, 1) auf einem Lauf; ihre Streuung wird nicht geprüft. Ein
  Sprung nach oben bliebe unentdeckt. Das ist die weniger schädliche Fehlerrichtung (eine Barriere wird eher zu
  streng als zu mild bewertet). Gemessen ist das Verhalten nur an einem Dokument mit 13 Items.
- Berichtsschema 1.2.0: Item-Felder `method`, `runs`, `borderline`; `scores.S_basis`; `q_status: capped`.
