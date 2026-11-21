# ADR-0016: ActualText und Alt decken Wortabstände in UND-03-D2 (Katalog 1.6.0)

**Status:** angenommen (2026-11-21) · Katalog 1.5.0 → 1.6.0 · Regelversion UND-03-D2 1.1.0

## Kontext

UND-03-D2 zählt Wortabstände innerhalb einer Zeile, die nur als Verschiebung kodiert sind (kein Leerzeichen
zwischen den Glyphen). Der Hinweis der Regel empfahl schon „ActualText mit Leerzeichen setzen (ISO 32000-1
14.8.2.5)“, die Prüfung wertete ein `/ActualText` aber nicht aus: Ein Dokument, das genau diese Abhilfe umsetzt,
fiel weiter durch. pdfa11y setzt seit D52 solche ActualTexts (Schritt `word_spaces`).

## Entscheidung

Ein Abstand zählt nicht als fehlend, wenn beide Glyphen unter **demselben** Strukturelement liegen, dessen Text die
Glyphen für Lesende ersetzt:

- ein `/ActualText`, das mindestens ein Leerraumzeichen enthält (ISO 32000-1 14.9.4), oder
- das `/Alt` eines `Formula`- oder `Figure`-Elements (14.9.3).

Ein ActualText ohne Leerzeichen und ein `/Alt` auf anderen Elementen (z. B. Span) decken nichts. Die Meldung nennt die
abgedeckten Abstände getrennt („… weitere durch ActualText mit Leerzeichen oder Alt einer Formel/Abbildung
abgedeckt“). Ob das ActualText inhaltlich stimmt, prüft UND-03-D3 (ADR-0017).

## Validierung (2026-11-21)

- Tests `tests/test_actualtext_spaces.py`: Mutation `spaces_as_kerning` fällt durch; mit ActualText mit Leerzeichen
  besteht sie, mit ActualText ohne Leerzeichen fällt sie weiter durch; `/Alt` zählt nur auf Formula/Figure.
- 37 vorhandene PDFs (remediierte Test Files vom 18.11., Originale der Test Files, Fixtures), alte gegen neue Regel:
  Status und Meldung in 37/37 gleich (keines enthielt ein ActualText mit Leerzeichen).

## Folgen

- Dokumente, die Wortabstände per ActualText reparieren, bestehen UND-03-D2 (pdfa11y-Lauf auf gesamt_mit_db2516 und
  gesamt_mit_db2522: fail → pass, D52).
- Frühere Ergebnisse mit Katalog 1.5.0 bleiben mit ihrer Version gültig.
