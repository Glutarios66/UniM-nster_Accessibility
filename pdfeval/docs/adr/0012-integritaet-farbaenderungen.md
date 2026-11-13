# ADR-0012: Integrität ohne reine Farbänderungen (Scoring-Konfiguration 1.3.0)

**Status:** angenommen (2026-11-13)

## Kontext

- Die Integritätsprüfung (ADR-0006) vergleicht Original und geprüftes PDF Seite für Seite gerendert. Mehr als 0,2 %
  geänderte Pixel je Seite gelten als `integrity_failed`; Q wird dann auf 0,40 begrenzt.
- pdfa11y färbt seit D34 Text mit zu geringem Kontrast dunkler oder heller (WCAG 1.4.3). Bei GPT.pdf Seite 9 änderten
  sich dadurch 0,15 % der Pixel, knapp unter der Grenze. Ein umgefärbter Absatz würde die Grenze überschreiten, obwohl
  Text, Position und Form gleich bleiben. Die Prüfung soll inhaltliche Veränderungen erkennen, keine
  Barrierefreiheitsreparatur bestrafen.

## Entscheidung

1. Überschreitet eine Seite die Grenze, werden die geänderten Pixel aufgeteilt (`integrity.colour_only_split`):
   - **Farbänderung an Ort und Stelle:** Das Pixel ist in einer Darstellung „Schrift/Zeichnung“ (weicht um mehr als
     die Kanaltoleranz von der vorherrschenden Farbe seines 16-px-Blocks ab), und die andere Darstellung hat im Umkreis
     von 1 px ebenfalls Schrift/Zeichnung.
   - **Sonstige Änderung:** alles andere (verschobener, hinzugefügter oder entfernter Inhalt, geänderter Hintergrund).
2. Die Seite gilt als unverändert, wenn die sonstigen Änderungen höchstens `max_changed_pixel_ratio` ausmachen.
   Bericht je Seite: `changed_pixel_ratio`, `colour_only_ratio`, `shape_change_ratio`.
3. Schalter `integrity.ignore_colour_only_changes` (Standard `true`); Konfiguration 1.2.0 → 1.3.0.
4. Der Textvergleich (fehlende, zusätzliche, doppelte Wörter) bleibt unverändert.

## Validierung (2026-11-13, synthetische Seiten, `tests/test_reports.py`)

| Fall | geänderte Pixel | davon Farbänderung | sonstige | Ergebnis |
|---|---|---|---|---|
| 30 Zeilen grau 0,8 → 0,35 | 10,2 % | 10,2 % | 0 % | bestanden |
| dieselben Zeilen 6 pt verschoben | 8,5 % | 4,7 % | 3,7 % | `integrity_failed` |
| 1 pt verschoben | 5,1 % | 5,0 % | 0,11 % | bestanden |
| grau → dunkler, Schalter aus | 10,2 % | – | – | `integrity_failed` |

## Folgen und Grenzen

- Verschiebungen bis etwa 1 px (bei `render_scale` 1,0 etwa 1 pt) werden nicht mehr als Pixeländerung erkannt.
- Eine geänderte Hintergrundfarbe bleibt eine Änderung; ebenso Text, der von Weiß zu Dunkel wechselt, wenn dabei auch
  die Fläche wechselt.
- Berichte mit 1.3.0 sind in Q nur dann anders als mit 1.2.0, wenn eine Seite vorher wegen reiner Farbänderungen
  `integrity_failed` war.
