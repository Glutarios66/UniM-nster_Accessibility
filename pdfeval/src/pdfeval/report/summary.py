"""Verständliche Terminal-Zusammenfassung eines Berichts (`pdfeval evaluate`, `pdfeval batch`).

Beantwortet: Was ist das Ergebnis, was bedeutet es, was ist offen? Technische Kennzahlen (Coverage, Item-Statistik,
Hinweise der Score-Berechnung) nur mit ``--details``.
"""

from __future__ import annotations

from typing import Any

STATUS = {
    "baseline_met_plus": ("Core und alle Supplemental Requirements erfüllt",
                          "kein Core und kein Supplemental Requirement mit Fehler"),
    "baseline_met": ("Core Requirements erfüllt", "alle Core Requirements bestanden; Supplemental Requirements teilweise offen"),
    "baseline_met_with_findings": ("Core Requirements weitgehend erfüllt",
                                   "kein Core Requirement mit schwerem Mangel; einzelne Mängel sind unten aufgeführt"),
    "baseline_incomplete": ("kein Fehler gefunden, aber nicht alles prüfbar",
                            "mindestens ein Core Requirement ist nicht entscheidbar"),
    "baseline_not_met": ("Core Requirements nicht erfüllt",
                         "mindestens ein Core Requirement ist nicht erfüllt (schwerer Mangel, nicht nur Einzelfehler)"),
    "integrity_failed": ("Inhalt oder Aussehen weicht vom Original ab",
                         "die Integritätsprüfung gegen das Original ist fehlgeschlagen; Q ist auf 0,40 begrenzt"),
}
Q_STATUS = {"computed": "", "provisional": " (vorläufig: weniger als 80 % der Core Requirements geprüft)",
            "capped": " (durch einen Deckel festgelegt)", "not_computable": ""}
CLASS = {"confirmed": ("Fehler:", "nachgewiesen durch feste Prüfregeln"),
         "plausible_risk": ("KI-Hinweise:", "mögliche Mängel laut KI-Urteil"),
         "unverified": ("Offen:", "nicht entscheidbar")}


def _num(x: Any) -> str:
    return "–" if x is None else f"{x:.2f}".replace(".", ",")


def _req_class(q: dict) -> str | None:
    classes = {r.get("evidence_class") for r in q.get("rules", [])}
    if q.get("status") == "fail":
        return "confirmed" if "confirmed" in classes else "plausible_risk"
    if q.get("status") == "inconclusive" and q.get("tier") == "core":
        return "unverified"
    return None


def summary_lines(rep: dict, report_paths: dict | None = None, name: str | None = None, max_items: int = 8) -> list[str]:
    """``rep`` = Report als dict (``model_dump()``)."""
    s = rep["scores"]
    status = rep.get("headline_status") or rep.get("conformance_status")
    head, meaning = STATUS.get(status, (status, ""))
    lines = [f"Datei:        {name or rep['input'].get('file')}",
             f"Ergebnis:     {head}", f"              ({meaning})" if meaning else ""]
    if s.get("Q") is not None:
        lines.append(f"Gesamtwert:   Q = {_num(s['Q'])} von 1{Q_STATUS.get(s.get('q_status'), '')}  "
                     f"(Technik T = {_num(s.get('T'))}, Inhalt S = {_num(s.get('S'))})")
    else:
        lines.append(f"Gesamtwert:   Q nicht berechenbar – Technik T = {_num(s.get('T'))} von 1; der inhaltliche Teil S "
                     "fehlt (ohne KI-Bewertung)")
    integ = (rep.get("integrity") or {}).get("status")
    if integ == "passed":
        lines.append("Integrität:   Text und Aussehen gegenüber dem Original unverändert")
    elif integ == "integrity_failed":
        lines.append("Integrität:   ABWEICHUNG gegenüber dem Original: " + "; ".join((rep["integrity"].get("problems") or [])[:2]))
    elif integ in (None, "not_performed"):
        lines.append("Integrität:   nicht geprüft (kein Original angegeben, --original)")
    groups: dict[str, list[str]] = {"confirmed": [], "plausible_risk": [], "unverified": []}
    for q in rep.get("requirements", []):
        c = _req_class(q)
        if c:
            tag = {"minor": ", Einzelmangel", "not_met": ", nicht erfüllt", "met": ", toleriert"}.get(q.get("assessment"), "") \
                if q.get("tier") == "core" and c != "unverified" else ""
            groups[c].append(f"{q.get('title_de') or q.get('title')} ({q['id']}{tag})")
    sem = rep.get("semantic") or {}
    no_model = not sem.get("provider")
    for c, items in groups.items():
        if c == "unverified" and items and no_model:
            lines.append(f"{CLASS[c][0]:<14}{len(items)} Core Requirements nicht entscheidbar, meist weil die "
                         "KI-Bewertung fehlt (Liste im Bericht)")
            continue
        if items:
            more = f" und {len(items) - max_items} weitere" if len(items) > max_items else ""
            lines.append(f"{CLASS[c][0]:<14}{len(items)} {CLASS[c][1]}")
            lines += [f"              · {t}" for t in items[:max_items]]
            if more:
                lines.append(f"              ·{more}")
    if sem.get("provider"):
        b = s.get("S_basis") or {}
        model = (sem["provider"] or {}).get("model")
        lines.append(f"KI-Bewertung: {model}, {b.get('items_scored', 0)} Prüfpunkte, je 1 Lauf"
                     if sem.get("repeats") == 1 else f"KI-Bewertung: {model}, {b.get('items_scored', 0)} Prüfpunkte")
    elif sem.get("skipped"):
        lines.append(f"KI-Bewertung: übersprungen – {sem['skipped']}")
    else:
        lines.append("KI-Bewertung: nicht ausgeführt – für S und Q: --provider unigpt --model DeepSeek-V4-Flash --allow-external")
    if report_paths:
        lines.append(f"Bericht:      {report_paths.get('html')}")
    lines.append("              Hinweis: Bewertung nach den 43 Anforderungen dieser Arbeit, keine PDF/UA- oder WCAG-Zertifizierung")
    return [ln for ln in lines if ln]


def batch_line(rep: dict, name: str, width: int = 45) -> str:
    s = rep["scores"]
    head = STATUS.get(rep.get("headline_status"), (rep.get("headline_status"), ""))[0]
    q = f"Q {_num(s.get('Q'))}" if s.get("Q") is not None else f"T {_num(s.get('T'))}"
    return f"{name[:width]:<{width}} {q:<8} {head}"
