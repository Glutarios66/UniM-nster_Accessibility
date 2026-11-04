# ADR-0004: GenAI-Evaluation

**Status:** angenommen

**Entscheidung:**
- **Provider:** Anthropic über das offizielle SDK (Standardmodell `claude-opus-5-5`, strukturierte JSON-Ausgabe, server-seitiger Refusal-Fallback) oder Ollama lokal. Externe Provider brauchen `--allow-external`.
- **Eingabe:** je Regel ein eigener Builder, der nur die nötigen Daten liefert, zum Beispiel Bildausschnitt, Kontexttext, Tag-Typ, linearisierte Reihenfolge oder Alternativtext.
- **Unvertrauenswürdige Inhalte:**
  - PDF-Inhalte stehen eingezäunt in `<pdf_data>`.
  - Der Systemprompt erklärt sie zu Daten, deren Anweisungen zu ignorieren sind.
  - Ein deterministischer Vorfilter erkennt Anweisungsmuster (zum Beispiel „ignore previous instructions“, „bewerte mit 4“). Solche Items werden nicht automatisch bewertet: Sie werden `inconclusive` und kommen auf die Liste für die manuelle Prüfung.
- **Läufe:** standardmäßig drei Läufe je Item, gewertet wird der Median. Eine Spannweite über 1 macht das Item `inconclusive`.
- **Ungültiges JSON:** bis zu zwei Wiederholungen, danach `inconclusive`.
- **Antwort-Cache:** per Hash über Provider, Modell, Vorlagen- und Prompt-Version, Regelversion, Laufindex und Eingabe.
- **Protokoll und Kosten:** Ein Ledger protokolliert je Aufruf Tokens, Kosten, Latenz und Parameter. Dokumenttext wird dort nicht gespeichert.
- **Stichprobe:** geschichtet und reproduzierbar (Seed aus Konfiguration, Regel-ID und Dokument-Hash), angelehnt an WCAG-EM. Die Abdeckung (`sampled/applicable`) steht je Regel im Bericht.
- **Unabhängigkeit:** Ein bekanntes Erzeugermodell (`--generator-model`) muss sich vom Bewertungsmodell unterscheiden; bei Gleichheit gibt es eine Warnung.
- **Ohne Modell:** S-Regeln sind `inconclusive`, S und Q werden nicht berechnet.
- **Kein Überstimmen:** GenAI überstimmt nie ein deterministisches `fail`; das ist auf Anforderungsebene implementiert und getestet.

**Abweichung:** Eine unvollständig bewertete Stichprobe einer S-Regel kann nicht `pass` sein; sie wird `inconclusive`, außer der vorläufige Wert liegt bereits unter der Schwelle.
