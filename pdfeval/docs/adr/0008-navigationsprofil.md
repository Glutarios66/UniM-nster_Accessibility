# ADR-0008: Navigationsprofil (informativ)

**Status:** angenommen (2026-11-04)

**Kontext:** Fehlende Navigationshilfen erschweren das Lesen auch für sehende Nutzerinnen und Nutzer, vor allem bei Vergrößerung, kognitiven oder motorischen Einschränkungen. Typische Fälle: Querverweise wie „siehe Kapitel 3.2“ oder „Abbildung 4“ als bloßer Text, ein nicht klickbares Inhaltsverzeichnis, URLs ohne Link. Weder Tabelle 3 noch WCAG verlangen verlinkte Querverweise. Sie sind ein **Mehrwert über die Konformität hinaus**.

**Entscheidung:**
- **Eigener Berichtsabschnitt:** `pdfeval` misst die Navigationshilfen in `report.navigation` (Modul `pdfeval/navigation.py`, Berichtsschema 1.1.0). Sie fließen **nicht** in T, S oder Q ein. Der Katalog bleibt bei 43 Anforderungen und 111 Regeln, die Scores bleiben mit der Arbeit vergleichbar.
- **Gemessen wird** je Typ: erkannt, mit eindeutigem Ziel, verlinkt, Ziel korrekt (die Linkseite ist die Seite des Ziels). Das gilt für Querverweise, Inhaltsverzeichnis-Einträge und URLs/E-Mail-Adressen. Lesezeichen werden nur gezählt. Dazu kommen Beispiele unverlinkter Verweise und falscher Ziele.
- **Ziele:**
  - Überschriften: getaggte Überschriften mit Nummer; ohne Tags visuell erkannte Überschriften (größer oder fett, kurz, nummeriert).
  - Abbildungen und Tabellen: Zeilen, die mit „Abbildung/Abb./Figure/Tabelle/Table N:“ beginnen.
  - Nur eindeutige Nummern zählen als Ziel.
- **Nicht auflösbar,** und deshalb keine Lücke:
  - Verweise mit „des/der/of“ dahinter (vermutlich ein anderes Dokument);
  - Aufzählungen mit einer nicht vorhandenen Nummer;
  - Bereiche („Kap. 6–7“);
  - Verweise ohne Ziel.
- **Unabhängigkeit:** eigene Implementierung (Wortbildung aus Glyphen, eigene Muster), keine Code-Teilung mit `pdfa11y` (ADR-0001).
- **Vorher/Nachher:** `pdfeval compare` zeigt die Navigationsdifferenz; die Integritätsprüfung belegt zugleich, dass sich der Inhalt nicht verändert hat.

- **URL-Ziele werden geprüft:** Die sichtbare URL wird mit Zeilenumbruch rekonstruiert und mit dem Linkziel verglichen (`urls.correct_target`). Bei einem Umbruch am Bindestrich gelten beide Lesarten als korrekt, mit und ohne Bindestrich.
  - So fielen in „Informationen für Erstsemester“ drei fehlerhafte Links **im Originaldokument** auf: `ww.uni-muenster.de`, ein kaputter Zeichensatz in `bafög.de` und ein Ziel mit eingebettetem Zeilenumbruch.
  - Ebenso fielen abgeschnittene Ziele in einer frühen Version der eigenen Remediation auf.

**Grenzen:**
- Inhaltlich mehrdeutige Verweise erkennt die Messung nur über die Schutzregeln. Ob etwa „in Kap. 2 im Detail“ dieses Dokument oder ein anderes meint, ist nicht entscheidbar.
- Fußnoten, Literaturverweise und Seitenverweise („S. 17“) werden noch nicht gemessen.
