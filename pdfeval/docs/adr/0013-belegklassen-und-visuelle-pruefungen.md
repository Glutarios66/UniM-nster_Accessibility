# ADR-0013: Belegklassen im Bericht; falsch getaggte Überschriften (PER-08-S1 1.2.0); Header-Bezüge im Tabellenraster (PER-13-S1 1.1.0)

**Status:** angenommen (2026-11-15) · Katalog 1.2.0 → 1.3.0 · Berichtsschema 1.2.0 → 1.3.0

## Kontext

Der Autor fragte, ob pdfeval Aspekte prüft, die man nur visuell erkennt: Alt-Text gegen Bildinhalt, ob ein Text
wirklich eine Überschrift ist, Lesezeichen, mehrstufige Tabellenköpfe, Lesereihenfolge. Ein Abgleich mit den
Eingabe-Buildern (`semantic/inputs.py`) ergab drei Lücken, die sich ohne Umbau schließen lassen:

1. Der Bericht trennt nicht ausdrücklich zwischen deterministisch belegten Fehlern, Fehlern nach Modellurteil und
   nicht entscheidbaren Prüfungen. Die Information steckte nur verteilt in `test_type`, `status` und `method`.
2. Die Rubrik von PER-08-S1 fragte nach falschen Ebenen und fehlenden Überschriften, nicht nach Text, der fälschlich
   als Überschrift getaggt ist (z. B. eine Zahlenangabe). Nur reine Nummern fing OPE-06-S1 per Vorfilter ab.
3. Das Raster von PER-13-S1 zeigte nur Zelltyp, `Scope` und Text. `/ID`, `/Headers`, RowSpan und ColSpan fehlten; falsche
   Header-Bezüge waren für das Modell unsichtbar.

## Entscheidung

1. **Belegklasse je Regel** (`RuleResult.evidence_class`) und Übersicht `Report.evidence_summary` (Regel-IDs und
   Anzahl je Klasse):
   - `confirmed`: Fehler einer D-Regel (einschließlich veraPDF) oder einer S-Regel, deren bewertete Items alle
     deterministisch bewertet wurden (Vorfilter);
   - `plausible_risk`: Fehler einer S-Regel nach Modellurteil;
   - `unverified`: `inconclusive` (Werkzeugfehler, Streuung, kein Modell, Injection-Verdacht, unvollständige
     Stichprobe, GenAI übersprungen);
   - keine Klasse bei `pass` und `not_applicable`.
   Die Klassen werden nach der Bewertung gesetzt und gehen in keinen Score ein. Der HTML-Bericht zeigt die Übersicht in
   der Kennzahlentabelle und die Klasse an jeder Regel.
2. **PER-08-S1 1.2.0** (Prompt 1.2): Erwartung und Rubrik nennen als Überschrift getaggten Text, der keine ist
   (Zahlen- oder Statistikangabe, Zitat, Bildunterschrift, hervorgehobener Fließtext), als Fehler. Stufe 3 setzt
   voraus, dass alle getaggten Überschriften echte Überschriften sind.
3. **PER-13-S1 1.1.0** (Prompt 1.1): Jede Zelle im Raster trägt `Scope`, `ID`, `Headers` (aus dem Attributobjekt
   `/O /Table`), RowSpan und ColSpan (≠ 1). Die Erwartung sagt ausdrücklich, dass fehlende `Headers` bei gesetztem
   `Scope` kein Mangel sind.

## Validierung (2026-11-15)

Alle Daten: `docs/validation/semantic-probe-2026-11-15/` (Skripte `make_variants.py`, `probe.py`, Manifeste,
Rohergebnisse).

**Belegklassen ändern nichts an der Bewertung.** 14 remedierte Test Files (pdfa11y `baseline`, ohne KI) und ihre
Originale mit Katalog 1.2.0 und 1.3.0 bewertet: 28 von 28 Berichten mit gleichem T, Q, Konformitätsstatus,
`deterministic_digest` und gleichen Regelstatus. Klassen über alle 28 Berichte: 252 `confirmed`, 0 `plausible_risk`,
476 `unverified` (ohne Modell sind alle S-Regeln ungeprüft).

**Sonde für PER-08-S1 und PER-13-S1.** Nur das betroffene Item wurde bewertet, alte und neue Regel, je ein Lauf,
Bewerter DeepSeek-V4-Flash über uniGPT (Temperatur 0, `eval-template-1.1`), Stichprobenkonfiguration 1.3.0.

- *Überschriften:* je Test File der erste kurze Absatz (4–60 Zeichen) mit einer Ziffer auf einer Seite mit
  Überschriften als H2 getaggt (Mutante); Kontrolle = unveränderte Datei. 13 Fälle, z. B. „bis zu 1.500 Euro“,
  „Stand Wintersemester 2025/26“, „SEITEN 6/7“, eine Fußnote, ein Datum.

  | | PER-08-S1 1.1.0 | PER-08-S1 1.2.0 |
  |---|---|---|
  | Mutante als Fehler (Note < 3) | 9 / 13 | 13 / 13 |
  | Kontrolle bestanden (Note ≥ 3) | 7 / 13 | 7 / 13 |
  | Mittel Kontrolle → Mutante | 2,23 → 1,77 | 2,38 → 1,38 |
  | Begründung nennt den umgetaggten Text | 11 / 13 | 13 / 13 |

  Vier Kontrollen erhielten mit alter und neuer Regel verschiedene Noten (0→4, 3→1, 1→0, 0→1). Das entspricht der
  bekannten Streuung von DeepSeek bei einem Lauf (Validierung 2026-11-04: 29 von 37 Items in drei Läufen gleich).

- *Tabellen:* erste Tabelle mit mindestens zwei TH in der ersten Zeile; jede TH erhält eine `/ID`, die TD erhalten
  `/Headers` auf die TH der eigenen Spalte (Kontrolle) bzw. der nächsten Spalte (Mutante). 3 Fälle.

  | Tabelle | 1.0.0: Kontrolle → Mutante | 1.1.0: Kontrolle → Mutante |
  |---|---|---|
  | Beispiel-Dokument (einfacher Kopf) | 4 → 4 | 4 → 2 |
  | GPT.pdf (zweistufiger Kopf mit Spannweiten) | 1 → 1 | 2 → 1 |
  | gesamt_mit_db2516 (Spannweiten) | 3 → 3 | 2 → 3 |

  Mit 1.0.0 sind Kontrolle und Mutante für das Modell gleich. Nur die Beispiel-Tabelle ist eine saubere Kontrolle; bei
  den beiden anderen ist die spaltenweise Zuordnung der Kontrolle wegen der Spannweiten selbst nicht ganz richtig.
  Ein erster Durchlauf (`*_v1_*`) ist **ungültig und ersetzt**: Die Mutation schrieb `/Headers` direkt an das
  Strukturelement statt in das Attributobjekt, und die damalige Erwartung verlangte `Headers` auch bei einfachen
  Tabellen, sodass korrekte Kontrollen abgewertet wurden (Beispiel 4 → 2). Beides wurde vor dem zweiten Durchlauf
  korrigiert.

## Folgen und Grenzen

- Berichte mit Katalog 1.3.0 sind bei PER-08-S1 strenger: Seiten mit fälschlich getaggten Überschriften erhalten
  niedrigere Noten. Die Sonde zeigt das an 13 Mutanten; ob die neue Regel auf echten Dokumenten mehr Fehlalarme
  erzeugt, ist nicht gemessen (die Kontrollen bestanden gleich oft).
- Der Nutzen von PER-13-S1 1.1.0 ist schwach belegt (3 Tabellen, davon 1 saubere Kontrolle, je ein Lauf). Die Regel
  gibt dem Modell Information, die es vorher nicht hatte; eine größere Tabellenmenge mit Referenz fehlt.
- Je ein Lauf je Item (`--depth quick`); Wiederholungen ohne Cache zur Streuungsmessung wurden nicht ausgeführt.
- Die Belegklasse ist eine Kennzeichnung der Beweisart, keine Aussage über Richtigkeit: Auch ein `confirmed`-Fehler
  kann ein Fehlalarm einer deterministischen Regel sein (z. B. PER-08-D1, dokumentierte Fehlalarmquellen).
- Weitere Lücken aus derselben Analyse bleiben offen: OPE-05-S1 vergleicht Lesezeichen nur mit getaggten Überschriften,
  PER-07-S1 sieht nur Seite 1, PER-09-S1 prüft die Reihenfolge nur innerhalb einer Seite, PER-02-S1 fragt bei
  Diagrammen nicht ausdrücklich nach Schritten und Beziehungen.
