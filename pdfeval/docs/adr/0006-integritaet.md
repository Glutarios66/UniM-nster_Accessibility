# ADR-0006: Integritätsprüfung

**Status:** angenommen

Wird `--original` übergeben, vergleicht das Framework:
- **Rendering:** je Seite bei Skalierung 1. Ein Pixel gilt als verändert, wenn ein Kanal um mehr als 24 abweicht. Höchstens 0,2 % veränderte Pixel je Seite sind zulässig.
- **Sichtbarer Text:** als Wort-Multimenge. Fehlende, zusätzliche und doppelte Wörter werden einzeln ausgewiesen; Toleranz 0.
- **Unsichtbarer Text**, etwa eine ergänzte OCR-Schicht, wird separat gezählt und nicht als „erfunden“ gewertet.

Ein Fehlschlag setzt `integrity.status = integrity_failed` und `headline_status = integrity_failed`.

**Entscheidung über den Auftrag hinaus:** Ein Fehlschlag begrenzt Q zusätzlich auf `integrity_cap` = 0,40. Andernfalls könnte ein PDF durch Inhaltsverlust gut abschneiden. Der Konformitätsstatus selbst bleibt die Aussage über die 43 Anforderungen.
