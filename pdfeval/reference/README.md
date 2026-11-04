# Referenzdaten für die GenAI-Validierung

Hier gibt es **keine** menschlichen Annotationen. Das Framework erzeugt oder schätzt keine; sie müssen von Menschen stammen.

## Vorgehen

1. Bewertungen mit Modell ausführen:
   `pdfeval evaluate doc.pdf --provider anthropic --allow-external -o reports/`
2. Für jede semantische Regel die bewerteten Items aus dem Bericht übernehmen:
   `requirements[].rules[].semantic.items[].item_id`, zusammen mit `input.sha256`.
3. Jede Person vergibt unabhängig, **ohne das Modellergebnis zu sehen**, einen Wert 0–4 nach der Rubrik der Regel (`catalog/rules/*.yaml`). Die Werte kommen in eine Kopie von `annotation_template.csv`.
4. Übereinstimmung berechnen:
   `pdfeval agreement reference/annotations.csv reports/*.report.json`
   Das ergibt je Regel Spearman-ρ, quadratisch gewichtetes Cohen-κ sowie Precision und Recall für „Mangel erkannt“ (Schwelle 3).
5. Bei mehreren Annotierenden zuerst deren Übereinstimmung untereinander berichten (κ zwischen Menschen). Für den Vergleich mit dem Modell den Median der Annotierenden verwenden.

**Empfehlung für den Umfang:** je semantischer Regel mindestens 30 Items aus mindestens 5 Dokumenten, geschichtet nach Dokumenttyp. Ohne diese Daten ist die Zuverlässigkeit der GenAI-Bewertung **nicht belegt**.
