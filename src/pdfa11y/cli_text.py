"""Plain-language terminal summaries for `pdfa11y process`, `fix`, `evaluate` and `batch`.

The default output answers three questions for a user: what came out, what it means, and what is still open.
Technical figures (stage list, internal requirement counts, experimental score) are printed only with ``--details``.
The internal requirement catalogue is not shown by default because its IDs collide with the thesis catalogue used by
pdfeval (limitations L-EVAL-04); the independent pdfeval result is shown with its requirement titles instead.
pdfeval is not imported (independence, D40): its report is read as JSON.
"""

from __future__ import annotations

from typing import Any, Optional

RUN_STATUS = {
    "succeeded": "fertig",
    "partial": "fertig, mit Hinweisen",
    "failed": "fehlgeschlagen",
    "unavailable": "nicht möglich",
    "queued": "wartet",
    "running": "läuft",
}

STAGE_DE = {
    "parse": "Einlesen", "text_recovery": "Texterkennung (OCR)", "layout": "Layout-Analyse",
    "structure": "Strukturanalyse", "enrich": "Anreicherung", "write": "Schreiben der Tags", "validate": "Prüfung",
}

ROUTE_DE = {
    "R0": "kein Text erkennbar",
    "R1": "die vorhandenen Tags sind brauchbar und werden erhalten",
    "R2": "Abbildungen ohne Bildunterschrift oder Formeln: KI-Unterstützung lohnt sich",
    "R2b": "KI wäre hilfreich, ist aber nicht freigegeben",
    "R3": "gescannte Seiten (Text per OCR erkannt)",
    "R4": "Standardfall ohne KI",
}

PIPELINE_DE = {
    "baseline": "baseline (regelbasiert, ohne KI)",
    "hybrid": "hybrid (regelbasiert mit KI-Unterstützung)",
    "preserve": "preserve (vorhandene Tags erhalten und reparieren)",
    "image_first": "image_first (Struktur aus Seitenbildern per KI)",
    "fix_metadata": "fix (nur Metadaten und Einstellungen)",
    "evaluate": "nur prüfen (PDF bleibt unverändert)",
}

PDFEVAL_STATUS = {
    "baseline_met_plus": "Core und alle Supplemental Requirements erfüllt",
    "baseline_met": "Core Requirements erfüllt",
    "baseline_met_with_findings": "Core Requirements weitgehend erfüllt (Einzelmängel)",
    "baseline_incomplete": "kein Fehler gefunden, aber nicht alles prüfbar",
    "baseline_not_met": "Core Requirements nicht erfüllt",
    "integrity_failed": "Inhalt oder Aussehen weicht vom Original ab",
}


# frequent veraPDF rule groups (clause prefix -> plain German); the most specific prefix wins
VERAPDF_DE = [
    ("5", "PDF/UA-Kennzeichnung fehlt"),
    ("7.1", "Inhalt ist weder getaggt noch als Artefakt markiert, oder beides gemischt"),
    ("7.2", "Strukturelemente sind falsch verschachtelt (z. B. Listen, Tabellen)"),
    ("7.3", "Abbildung ohne Alternativtext"),
    ("7.4", "Überschriftenebenen sind nicht folgerichtig"),
    ("7.5", "Tabellenkopf ohne Zuordnung (Scope/Headers)"),
    ("7.10", "Einstellungen für optionale Inhalte (Ebenen) fehlerhaft"),
    ("7.11", "eingebettete Datei ohne vollständige Dateiangaben"),
    ("7.18", "Link oder Anmerkung ohne Beschreibung oder Tag"),
    ("7.21.4", "Schrift ist nicht eingebettet oder unvollständig eingebettet"),
    ("7.21.5", "Zeichenbreiten der Schrift stimmen nicht überein"),
    ("7.21.7", "Schrift ohne Zuordnung der Zeichen zu Unicode (Text nicht vorlesbar)"),
    ("8.2.5.28", "Abbildung ohne Alternativtext"),
    ("8.4.5", "Schrift ist nicht eingebettet oder unvollständig eingebettet"),
    ("8.10", "Formularfeld ohne Beschriftung"),
    ("8.14", "eingebettete Datei ohne Beschreibung"),
]


def verapdf_text(check_id: str, title: str) -> str:
    """Plain German for a failed veraPDF rule ("V-<clause>-<test>"), the original text otherwise."""
    clause = check_id[2:].rsplit("-", 1)[0] if check_id.startswith("V-") else ""
    best = max((k for k, _ in VERAPDF_DE if clause == k or clause.startswith(k + ".")), key=len, default=None)
    de = dict(VERAPDF_DE).get(best) if best else None
    return f"{de} (Regel {clause})" if de else f"{title[:90]} (Regel {clause})"


def num(x: Optional[float], digits: int = 2) -> str:
    return "–" if x is None else f"{x:.{digits}f}".replace(".", ",")


def mmss(seconds: Optional[float]) -> str:
    if seconds is None:
        return "–"
    s = int(round(seconds))
    return f"{s // 60}:{s % 60:02d} min" if s >= 60 else f"{s} s"


def _route_text(route: Optional[dict], pipeline: str, selected: Optional[str]) -> str:
    sel = selected or (route or {}).get("pipeline") or pipeline
    name = PIPELINE_DE.get(sel, sel)
    if pipeline != "auto" or not route:
        return f"{name} – vom Aufruf vorgegeben"
    key = str(route.get("rule") or "").split(".")[0]
    why = ROUTE_DE.get(key, route.get("reason") or "")
    f = route.get("features") or {}
    extra = []
    if key in ("R2", "R2b") and f.get("uncaptioned_figures"):
        extra.append(f"{f['uncaptioned_figures']} Abbildungen ohne Bildunterschrift")
    if key != "R1" and f.get("already_tagged") and not f.get("existing_tags_usable"):
        extra.append("vorhandene Tags fehlerhaft, Struktur wird neu aufgebaut")
    return f"{name} – automatisch gewählt: {why}" + (f" ({'; '.join(extra)})" if extra else "")


def _verapdf_line(m: dict, failed: list[tuple[str, str]]) -> str:
    if not m.get("verapdf_ran"):
        return "nicht geprüft (veraPDF nicht verfügbar)"
    prof = {"ua1": "PDF/UA-1", "ua2": "PDF/UA-2"}.get(m.get("verapdf_profile"), m.get("verapdf_profile") or "")
    if m.get("verapdf_compliant"):
        claim = "; PDF/UA-Kennzeichnung gesetzt" if m.get("conformance_claimed") else ""
        return f"{prof} erfüllt – 0 verletzte Regeln{claim}"
    # the identification (clause 5) is withheld by design until all other rules pass: not a separate defect
    real = [(cid, t) for cid, t in failed if not cid.startswith("V-5-")]
    n = len(real) if failed else m.get("verapdf_failed_rules")
    txt = (f"{prof} nicht erfüllt – {n} Regel{'n' if n != 1 else ''} verletzt "
           "(die PDF/UA-Kennzeichnung wird erst gesetzt, wenn keine Regel mehr verletzt ist)")
    if real:
        txt += "\n" + "\n".join(f"              · {verapdf_text(cid, t)}" for cid, t in real[:4])
        if len(real) > 4:
            txt += f"\n              · und {len(real) - 4} weitere"
    return txt


def _pdfeval_lines(pe: dict, pdfeval_report: Optional[dict]) -> list[str]:
    if not pe.get("ran"):
        reason = pe.get("reason") or "nicht ausgeführt"
        if "disabled" in reason:
            reason = "abgeschaltet (PDFA11Y_PDFEVAL=off)"
        return [f"Bewertung:    nicht ausgeführt – {reason}",
                "              nachträglich: cd pdfeval && uv run pdfeval evaluate <ausgabe.pdf> --original <original.pdf>"]
    status = pe.get("headline_status") or pe.get("conformance_status")
    lines = [f"Bewertung:    {PDFEVAL_STATUS.get(status, status)} – technischer Wert T = {num(pe.get('T'))} von 1 "
             "(pdfeval, ohne KI-Teil)"]
    titles = []
    if pdfeval_report:
        titles = [f"{r.get('title_de') or r.get('title')} ({r['id']})" for r in pdfeval_report.get("requirements", [])
                  if r.get("status") == "fail"]
    elif pe.get("failing"):
        titles = list(pe["failing"])
    if titles:
        lines.append(f"              nicht erfüllt: {', '.join(titles[:6])}" + (f" und {len(titles) - 6} weitere" if len(titles) > 6 else ""))
    if status == "baseline_incomplete":
        lines.append("              inhaltliche Prüfung (KI) fehlt: pdfeval evaluate … --provider unigpt --model DeepSeek-V4-Flash --allow-external")
    return lines


def run_summary_lines(run: dict, exec_report: Optional[dict], eval_report: Optional[dict],
                      pdfeval_report: Optional[dict], output_path: Optional[str], filename: str,
                      write_mapping: Optional[dict] = None) -> list[str]:
    status = run.get("status")
    m = run.get("metrics") or {}
    head = RUN_STATUS.get(status, status)
    if status in ("succeeded", "partial") and run.get("pipeline") != "evaluate":
        head += " – überarbeitete Fassung erstellt"
    lines = [f"Datei:        {filename}", f"Ergebnis:     {head} ({mmss(run.get('duration_s'))})"]
    if status in ("failed", "unavailable"):
        lines.append(f"              Grund: {(run.get('error') or 'unbekannt')[:300]}")
        return lines + [f"Details:      pdfa11y show {run['id']}"]
    partial = [s for s in run.get("stages") or [] if s.get("status") in ("partial", "failed", "unavailable")]
    wm = write_mapping or {}
    for s in partial[:4]:
        if s["stage"] == "write" and s["adapter"] == "pikepdf_struct_writer" and wm:
            why = []
            if wm.get("default_artifact_text_ops"):
                why.append(f"{wm['default_artifact_text_ops']} Textstücke ohne Zuordnung zu einem Element wurden als Artefakt markiert "
                           "und werden nicht vorgelesen")
            if wm.get("unsplittable_conflicts"):
                why.append(f"{wm['unsplittable_conflicts']} Textstellen gehören zu mehreren Elementen")
            if wm.get("marked_content_state_errors"):
                why.append(f"{wm['marked_content_state_errors']} Fehler in der Inhaltsauszeichnung der Vorlage")
            if why:
                lines.append("              Hinweis: " + "; ".join(why))
                continue
        lines.append(f"              Hinweis: {STAGE_DE.get(s['stage'], s['stage'])} ({s['adapter']}) nur teilweise erfolgreich"
                     + (f": {(s.get('error') or '')[:120]}" if s.get("error") else ""))
    failed = [(str(c.get("check_id", "")), c.get("title", "")) for c in (eval_report or {}).get("checks", [])
              if str(c.get("check_id", "")).startswith("V-") and c.get("status") == "fail"]
    lines.append(f"PDF/UA:       {_verapdf_line(m, failed)}")
    lines.append("              (veraPDF prüft nur maschinell prüfbare Regeln, z. B. nicht die Qualität von Alt-Texten)")
    lines += _pdfeval_lines(m.get("pdfeval") or {}, pdfeval_report)
    sel = (exec_report or {}).get("selected_pipeline")
    lines.append(f"Verfahren:    {_route_text(run.get('route'), run.get('pipeline'), sel)}")
    g = (exec_report or {}).get("genai") or {}
    if g.get("used"):
        lines.append(f"KI:           {g['calls']} Anfragen an {', '.join(g.get('models') or [])}, {num(g.get('credits'), 4)} Credits")
    if output_path:
        lines.append(f"Ausgabe:      {output_path}")
    lines.append(f"Details:      --details beim Aufruf oder: pdfa11y show {run['id']}")
    return lines


def batch_table_lines(rows: list[dict], total_s: Optional[float] = None) -> list[str]:
    """One line per file: result, PDF/UA, chosen method, duration (rows from Service.compare_runs + error)."""
    ok = sum(1 for r in rows if r.get("status") in ("succeeded", "partial"))
    head = f"Ergebnis: {ok} von {len(rows)} Dateien überarbeitet" + (f" ({mmss(total_s)})" if total_s else "")
    width = min(max([len(r.get("filename") or "") for r in rows] + [5]), 46)
    out = [head, f"  {'Datei':<{width}}  {'Ergebnis':<22} {'PDF/UA':<14} {'Verfahren':<10} Dauer"]
    for r in rows:
        name = (r.get("filename") or "")[:width]
        st = r.get("status")
        if st in ("failed", "unavailable"):
            out.append(f"  {name:<{width}}  {RUN_STATUS.get(st, st).upper()}: {(r.get('error') or '')[:70]}")
            continue
        ua = "erfüllt" if r.get("verapdf_failed_rules") == 0 else (
            f"{r.get('verapdf_failed_rules')} Fehler" if r.get("verapdf_failed_rules") is not None else "–")
        out.append(f"  {name:<{width}}  {RUN_STATUS.get(st, st):<22} {ua:<14} {(r.get('route') or r.get('pipeline') or ''):<10} "
                   f"{mmss(r.get('duration_s'))}")
    out.append("  PDF/UA = veraPDF, nur maschinell prüfbare Regeln. Einzelheiten zu einer Datei: pdfa11y show <run-id> "
               "(Run-IDs mit --details)")
    return out
