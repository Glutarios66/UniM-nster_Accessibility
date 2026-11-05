"""Erzeugt catalog/verapdf_mapping.yaml aus den Validierungsprofilen der installierten veraPDF-Version.

Jede Regel (Spezifikation|Klausel|Testnummer) erhält genau einen Eintrag: Anforderungs-ID
oder null mit Begründung.  Die Zuordnung folgt expliziten, versionierten Tabellen (unten);
das Ergebnis wird als Daten eingecheckt und im Bericht referenziert.

Aufruf:  uv run python -m pdfeval.validation.gen_verapdf_mapping
"""

from __future__ import annotations

import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import yaml

MAPPING_VERSION = "1.1.0"
PROFILES = {"ua2": "PDFUA-2-ISO32005.xml", "wt1a": "WTPDF-1-0-Accessibility.xml", "wt1r": "WTPDF-1-0-Reuse.xml",
            "ua1": "PDFUA-1.xml"}

# (Klauselpräfix -> Anforderung, Begründung) für ISO 14289-2 und WTPDF 1.0 (gleiche Klauselnummern)
CLAUSES: list[tuple[str, str | None, str]] = [
    ("5", None, "Konformitätskennzeichnung (pdfuaid) – keine der 43 Anforderungen; Status separat berichtet"),
    ("6.1", None, "WTPDF-Deklaration – keine der 43 Anforderungen"),
    ("6.2", "PER-06", "MarkInfo /Marked"),
    ("8.2.1", "PER-06", "Strukturhierarchie, /P-Einträge"),
    ("8.2.2", "PER-03", "Nicht-echter Inhalt als Artefakt"),
    ("8.2.4", "PER-06", "Namespaces und Rollenmapping"),
    ("8.2.5.2", "PER-06", "Document als einziges Wurzelkind"),
    ("8.2.5.8", "OPE-05", "TOCI mit Ref"),
    ("8.2.5.12", "PER-08", "kein generisches H"),
    ("8.2.5.14", "PER-06", "Note/FENote-Struktur"),
    ("8.2.5.20", "OPE-07", "Link/Reference umschließt Linkannotation"),
    ("8.2.5.23", "PER-06", "Ruby-Struktur"),
    ("8.2.5.24", "PER-06", "Warichu-Struktur"),
    ("8.2.5.25", "PER-11", "Listenstruktur, ListNumbering"),
    ("8.2.5.26", "PER-13", "Regelmäßige Tabellen, Kopfzellenzuordnung"),
    ("8.2.5.27", "PER-04", "Caption erstes/letztes Kind"),
    ("8.2.5.28", "PER-01", "Figure mit Alt/ActualText"),
    ("8.2.5.29", "PER-14", "MathML nur in Formula"),
    ("8.4.3", "PER-19", "PUA nur mit ActualText/Alt"),
    ("8.4.4", "UND-01", "Lang im Catalog, gültige Sprachwerte"),
    ("8.4.5", "PER-19", "Fonts: Einbettung, CMaps, Unicode-Abbildung, .notdef"),
    ("8.6", "PER-19", "Textstrings ohne PUA"),
    ("8.7", None, "Optional Content – keine der 43 Anforderungen"),
    ("8.8", "OPE-05", "Strukturziele für interne Destinationen"),
    ("8.9.2.2", "PER-03", "Versteckte Annotationen als Artefakt"),
    ("8.9.2.3", "PER-06", "Markup-Annotationen in Annot-Elementen"),
    ("8.9.2.4.7", "PER-01", "Stempel-Annotation mit Beschreibung"),
    ("8.9.2.4.8", "PER-01", "Ink-Annotation mit Beschreibung"),
    ("8.9.2.4.9", "PER-06", "Popup nicht im Strukturbaum"),
    ("8.9.2.4.10", None, "AFRelationship bei Dateianhängen – keine der 43 Anforderungen"),
    ("8.9.2.4.11", "PER-05", "Sound/Movie unzulässig"),
    ("8.9.2.4.12", "PER-05", "Screen-Annotation mit Contents"),
    ("8.9.2.4.13", "PER-03", "Widget der Größe 0 als Artefakt"),
    ("8.9.2.4.14", "PER-03", "Druckermarke als Artefakt"),
    ("8.9.2.4.15", None, "TrapNet unzulässig – keine der 43 Anforderungen"),
    ("8.9.2.4.16", "PER-03", "Watermark-Annotation als echter Inhalt in Annot"),
    ("8.9.2.4.19", "PER-05", "3D/RichMedia mit Alternativbeschreibung"),
    ("8.9.3.3", "OPE-08", "/Tabs /S"),
    ("8.9.4.2", "OPE-07", "Alt und Contents identisch"),
    ("8.10.1", "ROB-01", "Widgets in Form; keine XFA"),
    ("8.10.2.3", "UND-08", "Widget-Beschreibung (Contents/Label)"),
    ("8.10.3.3", "ROB-01", "Textfeldwerte RV/V konsistent"),
    ("8.10.3.5", "PER-01", "Alternativtext für Signaturgrafik"),
    ("8.11", "OPE-04", "XMP dc:title, DisplayDocTitle"),
    ("8.14", None, "Desc für eingebettete Dateien – keine der 43 Anforderungen"),
]
# ISO 14289-1: Bewertungsprofil für PDF 1.x (seit 1.1.0; vorher nur Vergleich). Klauselpräfix -> Anforderung,
# feiner pro Testnummer in UA1_TESTS (7.2 mischt Sprache, Tabellen, Listen und Inhaltsverzeichnis). Zuordnung
# wie bei den entsprechenden Klauseln von ISO 14289-2 (CLAUSES).
UA1_CLAUSES: list[tuple[str, str | None, str]] = [
    ("5", None, "PDF/UA-1-Kennzeichnung – keine der 43 Anforderungen; Status separat berichtet"),
    ("6.1", None, "Dateiheader PDF-1.n – keine der 43 Anforderungen"),
    ("6.2", "PER-06", "MarkInfo /Marked"),
    ("7.1", "PER-06", "Strukturbaum, Rollenmapping, /P-Einträge"),
    ("7.2", "UND-01", "Natürliche Sprache"),
    ("7.3", "PER-01", "Figure mit Alt/ActualText"),
    ("7.4", "PER-08", "Überschriften"),
    ("7.5", "PER-13", "Tabellenkopfzellen (Scope/Headers)"),
    ("7.7", "PER-14", "Formeln"),
    ("7.9", "PER-06", "Note-Struktur (ID)"),
    ("7.10", None, "Optional Content – keine der 43 Anforderungen"),
    ("7.11", None, "Eingebettete Dateien – keine der 43 Anforderungen"),
    ("7.15", "ROB-01", "keine dynamischen XFA-Formulare"),
    ("7.16", None, "Verschlüsselung – keine der 43 Anforderungen"),
    ("7.18.1", "PER-06", "Annotationen in Annot-Elementen"),
    ("7.18.2", None, "TrapNet unzulässig – keine der 43 Anforderungen"),
    ("7.18.3", "OPE-08", "/Tabs /S"),
    ("7.18.4", "ROB-01", "Widgets in Form"),
    ("7.18.5", "OPE-07", "Link-Elemente und Linkbeschreibung"),
    ("7.18.6", "PER-05", "Medien mit Alternativbeschreibung"),
    ("7.18.8", "PER-03", "Druckermarke als Artefakt"),
    ("7.20", "PER-03", "Form-XObjects im Strukturbaum, keine Referenz-XObjects"),
    ("7.21", "PER-19", "Fonts: Einbettung, CMaps, Unicode-Abbildung, .notdef"),
]
UA1_TESTS: dict[tuple[str, int], tuple[str | None, str]] = {
    **{("7.1", t): ("PER-03", "Artefakte und getaggter Inhalt") for t in (1, 2, 3)},
    **{("7.1", t): ("OPE-04", "XMP-Metadaten, dc:title, DisplayDocTitle") for t in (8, 9, 10)},
    **{("7.2", t): ("PER-13", "Tabellenstruktur") for t in (*range(3, 17), 36, 37, 38, 39, 41, 42, 43)},
    **{("7.2", t): ("PER-11", "Listenstruktur") for t in (17, 18, 19, 20, 40)},
    **{("7.2", t): ("OPE-05", "Inhaltsverzeichnis-Struktur") for t in (26, 27, 28)},
    ("7.18.1", 2): ("OPE-07", "Beschreibung (Contents) von Annotationen"),
    ("7.18.1", 3): ("UND-08", "Formularfeld-Beschreibung (TU/Alt)"),
}
GROUP = [  # ISO/TS 32005 Table 5: Eltern-Kind-Paare -> spezifischste Anforderung
    ({"L", "LI", "Lbl", "LBody"}, "PER-11", "Listen-Containment"),
    ({"Table", "TR", "TH", "TD", "THead", "TBody", "TFoot"}, "PER-13", "Tabellen-Containment"),
    ({"H", "Hn", "H1", "H2", "H3", "H4", "H5", "H6", "Title"}, "PER-08", "Überschriften-Containment"),
    ({"Caption"}, "PER-04", "Caption-Containment"),
    ({"Formula", "math", "MathML"}, "PER-14", "Formel-Containment"),
    ({"TOC", "TOCI"}, "OPE-05", "Inhaltsverzeichnis-Containment"),
    ({"Link", "Reference", "Annot"}, "OPE-07", "Link/Annot-Containment"),
    ({"Form"}, "ROB-01", "Form-Containment"),
    ({"Part", "Sect", "Div", "Aside", "Art", "DocumentFragment", "BlockQuote"}, "PER-07", "Gruppierungs-Containment"),
]


def _clause_map(clause: str, table) -> tuple[str | None, str] | None:
    best = None
    for prefix, req, basis in table:
        if clause == prefix or clause.startswith(prefix + "."):
            if best is None or len(prefix) > len(best[0]):
                best = (prefix, req, basis)
    return (best[1], best[2]) if best else None


def _containment(clause: str) -> tuple[str, str]:
    m = re.match(r"Table 5\.\s*(.+)$", clause)
    pair = m.group(1) if m else clause
    names = set(re.split(r"[-\s]+", pair))
    for group, req, basis in GROUP:
        if names & group:
            return req, f"ISO/TS 32005 {basis} ({pair})"
    return "PER-06", f"ISO/TS 32005 allgemeines Containment ({pair})"


def find_jar() -> Path:
    exe = shutil.which("verapdf")
    if not exe:
        raise SystemExit("verapdf nicht gefunden")
    base = Path(exe).resolve().parents[1]
    for j in sorted(base.rglob("cli-*.jar")) + sorted(base.rglob("*.jar")):
        with zipfile.ZipFile(j) as z:
            if any(n.endswith("PDFUA-2-ISO32005.xml") for n in z.namelist()):
                return j
    raise SystemExit("veraPDF-Profile nicht gefunden")


def generate(out: Path) -> dict:
    jar = find_jar()
    rules: dict[str, dict] = {}
    counts: dict[str, int] = {}
    with zipfile.ZipFile(jar) as z:
        for prof, fname in PROFILES.items():
            name = next(n for n in z.namelist() if n.endswith("/" + fname))
            root = ET.fromstring(z.read(name))
            ns = re.match(r"\{.*\}", root.tag).group(0)
            counts[prof] = 0
            for ru in root.findall(f".//{ns}rule"):
                i = ru.find(f"{ns}id")
                spec, clause, test = i.get("specification"), i.get("clause"), int(i.get("testNumber"))
                key = f"{spec}|{clause}|{test}"
                counts[prof] += 1
                if key in rules:
                    rules[key]["profiles"].append(prof)
                    continue
                if spec == "ISO_32005":
                    req, basis = _containment(clause)
                elif spec == "ISO_14289_1":
                    req, basis = UA1_TESTS.get((clause, test)) or _clause_map(clause, UA1_CLAUSES) or (None, "nicht zugeordnet")
                else:
                    req, basis = _clause_map(clause, CLAUSES) or (None, "keine Tabellenregel – nicht zugeordnet")
                desc = (ru.find(f"{ns}description").text or "").strip().replace("\n", " ")
                rules[key] = {"requirement_id": req, "basis": basis, "description": desc[:200], "profiles": [prof]}
    data = {"mapping_version": MAPPING_VERSION, "generated_from": f"{jar.name} ({jar.parent.parent.name})",
            "rule_counts": counts,
            "summary": {"total": len(rules), "unmapped": sum(1 for r in rules.values() if r["requirement_id"] is None)},
            "rules": dict(sorted(rules.items()))}
    out.write_text("# GENERIERT von pdfeval.validation.gen_verapdf_mapping – Tabellen dort ändern, dann neu erzeugen.\n"
                   + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")
    return data


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / "catalog" / "verapdf_mapping.yaml"
    d = generate(target)
    print(f"{d['summary']} -> {target}  ({d['rule_counts']})")
