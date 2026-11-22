"""Interaktion, Navigation, Metadaten (PER-16 Formulare, PER-21, OPE-01–OPE-10, UND-07–UND-10, ROB-01, ROB-02)."""

from __future__ import annotations

import math
import re

from pdfeval.checks.base import CheckContext, Finding, check, overlap

M = "structural:pikepdf"
M_JS = "static:script-analysis"
HIDDEN_FLAGS = 0b100010  # Hidden (2) | NoView (32)
PLACEHOLDER_TITLE = re.compile(r"^\s*(\(?anonymous\)?|untitled|unbenannt|ohne titel|document\d*|dokument\d*|title|titel|"
                               r"microsoft (word|powerpoint|excel) - .*|.*\.(docx?|pptx?|xlsx?|tex|indd|pdf|odt)|[0-9a-f]{16,})\s*$", re.I)


def _visible(a) -> bool:
    return not (a.flags & HIDDEN_FLAGS) and a.flags & 1 == 0


def _owner_role(ctx: CheckContext, objgen):
    own = ctx.facts.objr_owner().get(objgen) if objgen else None
    return (ctx.role(ctx.facts.elems[own[0]]), own[0]) if own else (None, None)


@check("interactive_in_structure")
def interactive_in_structure(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        for a in p.annots:
            if a.subtype not in ("Widget", "Link"):
                continue
            if not _visible(a):
                out.append(Finding("not_applicable", "versteckte Annotation", M, page=p.index, obj=f"Annot p{p.index + 1}#{a.index}"))
                continue
            role, idx = _owner_role(ctx, a.objgen)
            allowed = ("Form",) if a.subtype == "Widget" else ("Link", "Reference")
            ok = role in allowed
            out.append(Finding("pass" if ok else "fail", f"{a.subtype} in {role}" if ok else
                               f"{a.subtype}-Annotation nicht in {'/'.join(allowed)} eingebunden (gefunden: {role})", M, page=p.index,
                               obj=f"Annot p{p.index + 1}#{a.index}", element=ctx.elem_label(idx) if idx is not None else None))
    return out or [Finding("not_applicable", "Keine Widget- oder Link-Annotationen", M)]


@check("keyboard_trap_scripts")
def keyboard_trap_scripts(ctx: CheckContext, rule) -> list[Finding]:
    js = [s for s in ctx.facts.scripts if s.action == "JavaScript"]
    if not js:
        return [Finding("not_applicable", "Kein JavaScript", M_JS)]
    out = []
    for s in js:
        code = s.code or ""
        trig = s.trigger.split(":")[-1]
        if "setFocus" in code and trig in ("Bl", "K"):
            out.append(Finding("fail", f"setFocus bei Auslöser {trig}: mögliche Tastaturfalle", M_JS, obj=s.location, evidence=code[:120]))
        elif "setFocus" in code:
            out.append(Finding("inconclusive", "Fokusmanipulation per Skript (manuell prüfen)", M_JS, obj=s.location, evidence=code[:120]))
        else:
            out.append(Finding("pass", "keine Fokusmanipulation", M_JS, obj=s.location))
    return out


@check("timing_controls")
def timing_controls(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        if p.duration is not None:
            out.append(Finding("fail", f"automatischer Seitenwechsel nach {p.duration} s (/Dur)", M, page=p.index,
                               hint="/Dur entfernen oder Steuerung anbieten."))
    for s in ctx.facts.scripts:
        if s.action == "JavaScript" and re.search(r"setTimeOut|setInterval", s.code or ""):
            out.append(Finding("inconclusive", "Timer im Skript (Zeitlimit/Bewegung manuell prüfen)", M_JS, obj=s.location,
                               evidence=(s.code or "")[:120]))
    return out or [Finding("not_applicable", "Keine Zeitvorgaben, Animationen oder Timer", M)]


@check("flashing_content")
def flashing_content(ctx: CheckContext, rule) -> list[Finding]:
    media = [a for a in ctx.facts.media_annots if a.subtype in ("Screen", "Movie", "RichMedia", "3D")]
    anim = [s for s in ctx.facts.scripts if s.action == "JavaScript" and "setInterval" in (s.code or "")]
    if not media and not anim:
        return [Finding("not_applicable", "Keine Video-, Animations- oder Medieninhalte", M)]
    return [Finding("inconclusive", f"{len(media)} Medienobjekte / {len(anim)} Animationsskripte: Blitzanalyse der Frames ist nicht "
                    "implementiert (manuelle Prüfung, z. B. mit PEAT)", M)]


@check("title_metadata")
def title_metadata(ctx: CheckContext, rule) -> list[Finding]:
    f = ctx.facts
    out = [Finding("pass" if f.xmp_present and f.xmp_title and f.xmp_title.strip() else "fail",
                   f"XMP {'vorhanden' if f.xmp_present else 'fehlt'}, dc:title = {f.xmp_title!r}", M, obj="Catalog /Metadata"),
           Finding("pass" if f.display_doc_title else "fail", f"/DisplayDocTitle = {f.display_doc_title}", M,
                   obj="Catalog /ViewerPreferences")]
    if f.info_title and f.xmp_title and f.info_title.strip() != f.xmp_title.strip():
        out.append(Finding("fail", "Info-/Title und XMP dc:title widersprechen sich", M, evidence=f"{f.info_title!r} vs {f.xmp_title!r}"))
    return out


@check("title_not_placeholder")
def title_not_placeholder(ctx: CheckContext, rule) -> list[Finding]:
    t = (ctx.facts.xmp_title or ctx.facts.info_title or "").strip()
    if not t:
        return [Finding("not_applicable", "Kein Titel (siehe OPE-04-D1)", M)]
    stem = ctx.facts.path.stem.lower()
    if PLACEHOLDER_TITLE.match(t):
        return [Finding("fail", f"Titel {t!r} ist ein Platzhalter", M)]
    if t.lower() == stem:
        # v1.1.0 (ADR-0024): ein Dateiname, der nach dem Inhalt benannt ist ("Mietvertrag.pdf"), macht den richtigen
        # Titel nicht zum Platzhalter: gleicht der Titel der sichtbaren Hauptüberschrift von S. 1, besteht er
        head = _main_heading(ctx)
        if head and _plain(head) == _plain(t):
            return [Finding("pass", f"Titel {t!r} entspricht dem Dateinamen und der sichtbaren Hauptüberschrift von "
                                    "S. 1", M, page=0)]
        return [Finding("fail", f"Titel {t!r} ist der Dateiname", M)]
    return [Finding("pass", f"Titel {t!r}", M)]


def _plain(s: str) -> str:
    return " ".join(re.findall(r"\w+", s.casefold()))


def _main_heading(ctx: CheckContext) -> str | None:
    """Text der größten Schrift auf S. 1, wenn sie deutlich größer ist (>= 1,5x Median) als der übrige Text."""
    if not ctx.facts.pages:
        return None
    lines = [l for l in ctx.facts.pages[0].lines if l.text.strip() and l.artifact_ratio <= 0.5 and l.size > 0]
    if len(lines) < 2:
        return None
    sizes = sorted(l.size for l in lines)
    median = sizes[len(sizes) // 2]
    top = sizes[-1]
    if top < 1.5 * median:
        return None
    big = sorted((l for l in lines if l.size >= 0.95 * top), key=lambda l: -l.bbox[3])
    return " ".join(l.text.strip() for l in big)


@check("outline_present")
def outline_present(ctx: CheckContext, rule) -> list[Finding]:
    n = ctx.facts.n_pages
    minp = ctx.thresholds["outline_min_pages"]
    if n < minp:
        return [Finding("not_applicable", f"{n} Seiten < {minp} (Schwelle)", M)]
    toc = ctx.elems_with_role("TOC")
    ok = bool(ctx.facts.outlines) or bool(toc)
    return [Finding("pass" if ok else "fail", f"{len(ctx.facts.outlines)} Lesezeichen, {len(toc)} TOC-Elemente bei {n} Seiten", M,
                    hint=None if ok else "Lesezeichen aus den Überschriften erzeugen.")]


@check("outline_targets_valid")
def outline_targets_valid(ctx: CheckContext, rule) -> list[Finding]:
    if not ctx.facts.outlines:
        return [Finding("not_applicable", "Keine Lesezeichen", M)]
    out = []
    for o in ctx.facts.outlines:
        ok = bool(o.title and o.title.strip()) and o.target_ok
        out.append(Finding("pass" if ok else "fail", f"{o.title!r}: {o.detail}" + ("" if o.title and o.title.strip() else " (ohne Titel)"),
                           M, page=o.target_page))
    return out


@check("page_labels_valid")
def page_labels_valid(ctx: CheckContext, rule) -> list[Finding]:
    labels = ctx.facts.page_labels
    if not labels:
        return [Finding("not_applicable", "Keine /PageLabels", M)]
    out = []
    if labels[0].get("start_index") != 0:
        out.append(Finding("fail", "PageLabels beginnt nicht bei Seitenindex 0", M))
    for l in labels:
        ok = not l.get("invalid") and l.get("S") in (None, "D", "R", "r", "A", "a") and l.get("St", 1) >= 1 and \
            l["start_index"] < ctx.facts.n_pages
        out.append(Finding("pass" if ok else "fail", f"Bereich ab Index {l['start_index']}: {l}", M))
    return out


@check("links_tagged")
def links_tagged(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        for a in p.annots:
            if a.subtype != "Link" or not _visible(a):
                continue
            role, idx = _owner_role(ctx, a.objgen)
            text = ctx.facts.elem_text(idx, 200) if idx is not None else ""
            ok = role in ("Link", "Reference") and (bool(text) or bool(a.contents and a.contents.strip()))
            msg = (f"in {role}, Text {text[:40]!r}" if ok else
                   ("nicht in Link/Reference eingebunden" if role not in ("Link", "Reference") else "Link ohne Text und ohne /Contents"))
            out.append(Finding("pass" if ok else "fail", msg, M, page=p.index, obj=f"Annot p{p.index + 1}#{a.index}",
                               element=ctx.elem_label(idx) if idx is not None else None))
    return out or [Finding("not_applicable", "Keine Links", M)]


@check("link_targets_valid")
def link_targets_valid(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        for a in p.annots:
            if a.subtype != "Link":
                continue
            out.append(Finding("pass" if a.target_ok else "fail", f"Ziel: {a.target}", M, page=p.index,
                               obj=f"Annot p{p.index + 1}#{a.index}"))
    return out or [Finding("not_applicable", "Keine Links", M)]


@check("tabs_order")
def tabs_order(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        if not [a for a in p.annots if a.subtype != "Popup"]:
            continue
        ok = p.tabs == "S"
        out.append(Finding("pass" if ok else "fail", f"/Tabs = {p.tabs}", M, page=p.index, hint=None if ok else "/Tabs /S setzen."))
    return out or [Finding("not_applicable", "Keine Seiten mit Annotationen", M)]


@check("gesture_only_actions")
def gesture_only_actions(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        for a in p.annots:
            if a.subtype not in ("Widget", "Link", "Screen") or not (a.aa or a.action):
                continue
            keys = set(a.aa)
            pointer_only = keys and keys <= {"D", "E", "X"} and a.action is None
            js = any(v.get("S") == "JavaScript" for v in a.aa.values())
            if pointer_only:
                out.append(Finding("inconclusive" if js else "fail", f"Aktionen nur an Zeigerereignissen {sorted(keys)}", M,
                                   page=p.index, obj=f"Annot p{p.index + 1}#{a.index}"))
            else:
                out.append(Finding("pass", f"Aktivierung über {'A' if a.action else ''}{sorted(keys)}", M, page=p.index,
                                   obj=f"Annot p{p.index + 1}#{a.index}"))
    return out or [Finding("not_applicable", "Keine interaktiven Aktionen", M)]


@check("target_size")
def target_size(ctx: CheckContext, rule) -> list[Finding]:
    tgt = ctx.thresholds["target_size_pt"]
    out = []
    for p in ctx.facts.pages:
        targets = [a for a in p.annots if a.subtype in ("Link", "Widget") and _visible(a)]
        for a in targets:
            x0, y0, x1, y1 = a.rect
            w, h = x1 - x0, y1 - y0
            if w >= tgt and h >= tgt:
                out.append(Finding("pass", f"{w:.0f} × {h:.0f} pt", M, page=p.index, obj=f"Annot p{p.index + 1}#{a.index}"))
                continue
            if a.subtype == "Link" and _inline(p, a.rect):
                out.append(Finding("not_applicable", "Inline-Link im Fließtext (Ausnahme WCAG 2.5.8)", M, page=p.index,
                                   obj=f"Annot p{p.index + 1}#{a.index}"))
                continue
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            r = tgt / 2
            crowded = False
            for b in targets:
                if b is a:
                    continue
                bx, by = (b.rect[0] + b.rect[2]) / 2, (b.rect[1] + b.rect[3]) / 2
                bsmall = (b.rect[2] - b.rect[0]) < tgt or (b.rect[3] - b.rect[1]) < tgt
                if math.hypot(cx - bx, cy - by) < (2 * r if bsmall else r) or overlap((cx - r, cy - r, cx + r, cy + r), b.rect) > 0:
                    crowded = True
                    break
            out.append(Finding("fail" if crowded else "pass",
                               f"{w:.0f} × {h:.0f} pt < {tgt:.0f} pt" + (" und zu geringer Abstand" if crowded else ", aber ausreichender Abstand"),
                               M, page=p.index, obj=f"Annot p{p.index + 1}#{a.index}"))
    return out or [Finding("not_applicable", "Keine Links oder Widgets", M)]


def _inline(page, rect) -> bool:
    for ln in page.lines:
        lb = ln.bbox
        if overlap(lb, rect) > 0 and (lb[0] < rect[0] - 6 or lb[2] > rect[2] + 6):
            return True
    return False


@check("unexpected_actions")
def unexpected_actions(ctx: CheckContext, rule) -> list[Finding]:
    risky = {"SubmitForm", "Launch", "URI", "GoToR", "ImportData", "ResetForm", "GoToE"}
    out = []
    for s in ctx.facts.scripts:
        trig = s.trigger.split(":")[-1].split(">")[0]
        if trig not in ("OpenAction", "O", "Fo", "PO", "PV", "WC", "WS", "DS"):
            continue
        if s.action in risky:
            out.append(Finding("fail", f"{s.action} bei Auslöser {trig} (unerwarteter Kontextwechsel)", M, obj=s.location,
                               evidence=s.target))
        elif s.action == "JavaScript":
            out.append(Finding("inconclusive", f"JavaScript bei Auslöser {trig}", M_JS, obj=s.location, evidence=(s.code or "")[:120]))
        else:
            out.append(Finding("pass", f"{s.action} bei {trig}", M, obj=s.location))
    return out or [Finding("not_applicable", "Keine Öffnen-/Fokus-/Eingabeaktionen", M)]


def _field_label(ctx: CheckContext, f) -> tuple[bool, str]:
    if f.tu and f.tu.strip():
        return True, f"/TU {f.tu!r}"
    for og in f.widget_objgens:
        role, idx = _owner_role(ctx, og)
        if idx is not None:
            e = ctx.facts.elems[idx]
            if (e.alt or "").strip():
                return True, f"Form-Alt {e.alt!r}"
    return False, "kein /TU und kein Alt am Form-Element"


@check("form_labels")
def form_labels(ctx: CheckContext, rule) -> list[Finding]:
    fields = [f for f in ctx.facts.fields if not (f.ft == "Btn" and f.flags & 65536 and not f.widgets)]
    if not fields:
        return [Finding("not_applicable", "Keine Formularfelder", M)]
    out = []
    for f in fields:
        ok, why = _field_label(ctx, f)
        in_form = all(_owner_role(ctx, og)[0] == "Form" for og in f.widget_objgens) if f.widget_objgens else False
        status = "pass" if ok and in_form else "fail"
        out.append(Finding(status, f"{why}; Widget{'s' if len(f.widget_objgens) > 1 else ''} "
                           f"{'in Form-Element' if in_form else 'nicht (vollständig) in Form-Element'}", M,
                           page=f.widgets[0][0] if f.widgets else None, obj=f"Feld {f.name}"))
    return out


@check("input_purpose_identifiable")
def input_purpose_identifiable(ctx: CheckContext, rule) -> list[Finding]:
    fields = [f for f in ctx.facts.fields if f.ft in ("Tx", "Ch")]
    if not fields:
        return [Finding("not_applicable", "Keine Eingabefelder", M)]
    out = []
    for f in fields:
        ok, why = _field_label(ctx, f)
        out.append(Finding("pass" if ok else "fail", why, M, page=f.widgets[0][0] if f.widgets else None, obj=f"Feld {f.name}"))
    return out


def _row_text(ctx: CheckContext, f) -> str:
    """Visible text lines in the row of the field's widgets (vertical overlap > 50 % of the line height)."""
    texts = []
    for pg, ai in f.widgets:
        try:
            r = ctx.facts.pages[pg].annots[ai].rect
        except (IndexError, AttributeError):
            continue
        for ln in ctx.facts.pages[pg].lines:
            h = ln.bbox[3] - ln.bbox[1]
            if not ln.invisible and h > 0 and min(ln.bbox[3], r[3]) - max(ln.bbox[1], r[1]) > 0.5 * h:
                texts.append(ln.text)
    return " ".join(dict.fromkeys(texts))


@check("error_identification")
def error_identification(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    req_re = re.compile(r"pflicht|required|erforderlich|obligatorisch|\*", re.I)
    for f in ctx.facts.fields:
        if f.flags & 2:
            # 1.1.0: the required flag is exposed to AT; the label must make it perceivable, in /TU or visibly in the
            # field's row. A visible "optional" contradicts the flag.
            row = _row_text(ctx, f)
            if req_re.search(f.tu or ""):
                out.append(Finding("pass", "Pflichtfeld mit Hinweis im Label (/TU)", M, obj=f"Feld {f.name}", evidence=f.tu))
            elif req_re.search(row):
                out.append(Finding("pass", "Pflichtfeld mit sichtbarem Hinweis in der Beschriftung", M, obj=f"Feld {f.name}",
                                   evidence=row[:120]))
            elif re.search(r"\boptional", row, re.I):
                out.append(Finding("fail", "als Pflichtfeld markiert, sichtbar aber als optional beschrieben", M,
                                   obj=f"Feld {f.name}", evidence=row[:120]))
            else:
                out.append(Finding("fail", "Pflichtfeld ohne Hinweis im Label oder in der sichtbaren Beschriftung", M,
                                   obj=f"Feld {f.name}", evidence=f.tu))
        for k, v in f.aa.items():
            if k.split(":")[-1] in ("V", "K", "F") and v.get("S") == "JavaScript":
                out.append(Finding("inconclusive", f"Validierungs-/Formatskript ({k}): Fehlermeldung semantisch prüfen", M_JS,
                                   obj=f"Feld {f.name}", evidence=(v.get("JS") or "")[:120]))
    return out or [Finding("not_applicable", "Keine Pflichtfelder oder Validierungen", M)]


@check("auth_redundant_entry")
def auth_redundant_entry(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    names: dict[str, list[str]] = {}
    for f in ctx.facts.fields:
        if (f.ft == "Tx" and f.flags & 8192) or re.search(r"passw|kennwort|\bpin\b|captcha|\btan\b", f.name or "", re.I):
            out.append(Finding("inconclusive", "Authentifizierungsfeld: kognitive Funktionsprüfung manuell prüfen", M, obj=f"Feld {f.name}"))
        base = re.sub(r"(_?confirm|_?repeat|_?wiederholen|_?bestaetigen|\d+)$", "", (f.name or "").lower())
        names.setdefault(base, []).append(f.name)
    for base, ns in names.items():
        if base and len(ns) > 1 and len({n.lower() for n in ns}) > 1:
            out.append(Finding("inconclusive", f"mehrfach abgefragte Angabe {ns}: Vorausfüllung manuell prüfen", M))
    return out or [Finding("not_applicable", "Keine Authentifizierung oder wiederholte Eingaben", M)]


@check("widget_name_role_value")
def widget_name_role_value(ctx: CheckContext, rule) -> list[Finding]:
    if not ctx.facts.fields:
        return [Finding("not_applicable", "Keine Formularfelder", M)]
    out = []
    for f in ctx.facts.fields:
        probs = []
        if not f.ft:
            probs.append("kein Feldtyp /FT")
        ok, _ = _field_label(ctx, f)
        if not ok:
            probs.append("kein zugänglicher Name")
        if f.ft == "Btn" and not f.flags & 65536:  # checkbox / radio
            if f.appearance_states and f.as_state and f.as_state not in f.appearance_states:
                probs.append(f"Zustand /AS {f.as_state} ohne Erscheinungsbild")
            if f.appearance_states and f.as_state is None:
                probs.append("Checkbox/Radio ohne /AS")
        if f.ft == "Ch" and f.options == 0:
            probs.append("Auswahlfeld ohne Optionen")
        if not f.widget_objgens or not all(_owner_role(ctx, og)[0] == "Form" for og in f.widget_objgens):
            probs.append("Widget nicht in Form-Strukturelement (Rolle nicht programmatisch)")
        out.append(Finding("fail" if probs else "pass", "; ".join(probs) or f"Typ {f.ft}, Name vorhanden", M, obj=f"Feld {f.name}",
                           page=f.widgets[0][0] if f.widgets else None))
    if ctx.facts.acroform_xfa:
        out.append(Finding("fail", "XFA-Formular vorhanden (nicht zulässig nach PDF/UA-2 8.10.1)", M))
    return out


@check("dynamic_change_scripts")
def dynamic_change_scripts(ctx: CheckContext, rule) -> list[Finding]:
    js = [s for s in ctx.facts.scripts if s.action == "JavaScript"]
    if not js:
        return [Finding("not_applicable", "Kein JavaScript", M_JS)]
    out = []
    for s in js:
        if re.search(r"\.display\s*=|\.hidden\s*=|\.value\s*=|app\.alert|textColor|fillColor|\.readonly\s*=", s.code or ""):
            out.append(Finding("inconclusive", "Skript ändert Inhalte/Zustände: Zugänglichkeit der Meldung manuell/semantisch prüfen",
                               M_JS, obj=s.location, evidence=(s.code or "")[:120]))
        else:
            out.append(Finding("pass", "keine dynamischen Änderungen erkannt", M_JS, obj=s.location))
    return out


@check("media_autoplay_hover")
def media_autoplay_hover(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        for a in p.annots:
            if a.subtype in ("Screen", "RichMedia", "Sound", "Movie"):
                auto = a.extra.get("activation") in ("PO", "PV") or any(k in ("PO", "PV") for k in a.aa)
                out.append(Finding("fail" if auto else "pass", f"{a.subtype}: {'startet automatisch' if auto else 'kein Autostart'}",
                                   M, page=p.index, obj=f"Annot p{p.index + 1}#{a.index}"))
            if set(a.aa) & {"E", "X"}:
                out.append(Finding("inconclusive", f"Hover-Aktionen {sorted(set(a.aa) & {'E', 'X'})}: Steuerbarkeit manuell prüfen",
                                   M, page=p.index, obj=f"Annot p{p.index + 1}#{a.index}"))
    return out or [Finding("not_applicable", "Keine Medien oder Hover-Aktionen", M)]
