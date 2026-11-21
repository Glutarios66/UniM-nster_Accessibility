# ADR-0017: Drei deterministische Kohärenzregeln – verschränkte Spalten, Diagramm-Tabellen, ActualText (Katalog 1.7.0)

**Status:** angenommen (2026-11-21) · Katalog 1.6.0 → 1.7.0 · neue Regeln PER-09-D3, PER-13-D3, UND-03-D3 (je 1.0.0)

## Kontext

Ein Lauf von pdfa11y auf `01030000000038.pdf` (zwei Balkendiagramme, darunter zweispaltiger Text) enthielt drei
schwere Fehler, die keine deterministische Regel fand:

- Ein P las beide Spalten **zeilenweise abwechselnd** („…had laid off January 2021, 20% said…“). PER-09-D2 zählt nur
  Sprünge nach oben und bestand („1 von 11 Übergängen“).
- Beide Diagramme waren als **Table** getaggt (Gitterlinien und Balken als Tabellenlinien, Datenbeschriftungen als
  TH/TD, 70–78 % leere Zellen). PER-13-D1/D2 bestanden, weil die Tabellen formal regelmäßig sind.
- Ein **ActualText** übernahm den verschränkten Text. Keine Regel vergleicht ein ActualText mit den Glyphen, die es
  ersetzt.

Die semantische Bewertung (DeepSeek-V4-Flash, quick; Zustimmung des Autors für dieses Dokument) fand die Tabellen nur
indirekt (PER-13-S1 = 0: „TH-Zellen enthalten Datenwerte“), hielt die Diagramme in PER-13-S2 für Datentabellen und
nannte die verschränkten Spalten in PER-09-S1 nicht.

## Entscheidung

| Regel | Anforderung (Stufe) | Prüfung | Fehler, wenn |
|---|---|---|---|
| PER-09-D3 `blocks_not_interleaved` | PER-09 (core) | Glyphen eines Blockelements (P, H1–H6, LBody, Lbl, Caption …) in **Strukturreihenfolge**; senkrechte leere Spur ≥ 0,5 em, die sie in zwei Spalten Fließtext teilt (je ≥ 3 Zeilen, ≥ 2 Zeilen auf gleicher Höhe, Median ≥ 4 Wörter je Zeile) | die Reihenfolge mehr als zweimal die Seite wechselt |
| PER-13-D3 `tables_plausible` | PER-13 (core) | jede Table: Zellen, leere Zellen, Lage | sie zu ≥ 50 % ihrer Fläche in einer Figure liegt oder ≥ 70 % von ≥ 12 Zellen leer sind |
| UND-03-D3 `actual_text_matches_content` | UND-03 (supplemental) | ActualText eines Textblocks (≥ 10 Zeichen) gegen den Glyphentext des Elements, beide ohne Leerraum und Trennstriche, NFKC | sie sich unterscheiden (fehlende, zusätzliche oder umgestellte Zeichen) |

Bezeichnung/Wert-Zeilen (1–3 Wörter je Seite) gelten nicht als Spalten; ein Absatz, der von einer Spalte in die
nächste läuft, wechselt einmal und besteht.

## Validierung (2026-11-21)

- Tests `tests/test_coherence_checks.py`: je Regel ein Fall, der durchfallen muss, und einer, der bestehen muss
  (spaltenweise Lesung, Bezeichnung/Wert-Zeilen, dünn besetzte Mustertabelle, ActualText mit Trennstrich-Auflösung).
- Auslöser: alter Lauf PER-09-D3 fail (12 Seitenwechsel), PER-13-D3 fail (beide Diagramme); nach pdfa11y D53 PER-09-D3
  pass (1 Wechsel), nach D54 keine Table mehr.
- 37 vorhandene PDFs (s. ADR-0016): erste Fassung von PER-13-D3 (≥ 50 % leer, ≥ 8 Zellen) traf die Mustertabellen des
  Beispiel-Dokuments (56 %, 62 %) und ein Inhaltsverzeichnis in gesamtmitdb2632 (50 %); geändert auf ≥ 70 % / ≥ 12.
  Danach keine Fehlalarme. PER-09-D3 fand einen **echten**, bisher unbekannten Fehler: lehrreich S. 17 (Hybrid-Lauf vom
  18.11.), ein Satz wird vom Kasten „Vorsicht: Dieses Szenario ist erfunden!“ unterbrochen (pdfa11y L-SEM-28).
- UND-03-D3 auf den Ausgaben von pdfa11y `word_spaces` (15 Dokumente): fand in der Fassung 1.1–1.2 fünf Arten falscher
  ActualTexts (Icon-Zeichen, Überdruck „FACHFACH“, „(cid:41)“, Reihenfolge gegen den Inhaltsstrom, verdeckte
  Unterliste); nach pdfa11y D52 1.3 in 13/13 Dokumenten mit ActualText bestanden.

## Folgen

- Die Regelzahl steigt von 113 auf 116; T kann für Dokumente sinken, die diese Fehler haben, und steigt nicht durch
  die neuen Regeln allein bei fehlerfreien Dokumenten über 1.
- PER-09-D3 und PER-13-D3 sind Heuristiken der Geometrie; Grenzfälle (z. B. Spalten mit weniger als drei Zeilen, ein
  Diagramm als Tabelle mit wenig leeren Zellen) bleiben unentdeckt.
- Frühere Ergebnisse mit Katalog 1.5.0/1.6.0 bleiben mit ihrer Version gültig.
