"""Build the test report PDF from results/*.json (data) and results/findings.json (interpretation).

scripts/benchenv.sh python "tests/Technology Testing/scripts/bench_report.py"
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

BASE = Path(__file__).resolve().parents[1]
RES = BASE / "results"
OUT = BASE / "Technologietest_Protokoll.pdf"

FONT_DIRS = [Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts")]
for name, file in (("Body", "Arial.ttf"), ("Body-Bold", "Arial Bold.ttf"), ("Body-Italic", "Arial Italic.ttf")):
    for d in FONT_DIRS:
        if (d / file).exists():
            pdfmetrics.registerFont(TTFont(name, str(d / file)))
            break
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold", italic="Body-Italic", boldItalic="Body-Bold")

ss = getSampleStyleSheet()
ST = {
    "title": ParagraphStyle("t", parent=ss["Title"], fontName="Body-Bold", fontSize=20, leading=24, alignment=TA_LEFT),
    "h1": ParagraphStyle("h1", parent=ss["Heading1"], fontName="Body-Bold", fontSize=15, leading=19, spaceBefore=10, spaceAfter=6),
    "h2": ParagraphStyle("h2", parent=ss["Heading2"], fontName="Body-Bold", fontSize=12, leading=15, spaceBefore=8, spaceAfter=4),
    "p": ParagraphStyle("p", parent=ss["BodyText"], fontName="Body", fontSize=9.5, leading=13, spaceAfter=4),
    "small": ParagraphStyle("s", parent=ss["BodyText"], fontName="Body", fontSize=8, leading=10.5),
    "cell": ParagraphStyle("c", parent=ss["BodyText"], fontName="Body", fontSize=7.6, leading=9.6),
    "cellb": ParagraphStyle("cb", parent=ss["BodyText"], fontName="Body-Bold", fontSize=7.6, leading=9.6),
    "hdr": ParagraphStyle("hdr", parent=ss["BodyText"], fontName="Body-Bold", fontSize=7.6, leading=9.6, textColor=colors.white),
}
ACCENT = colors.HexColor("#1f4e79")
WIN = colors.HexColor("#e2efda")


def load(name):
    p = RES / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def P(text, style="p"):
    return Paragraph(text, ST[style])


def esc(x) -> str:
    s = "–" if x is None else str(x)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fmt(x, nd=3):
    if x is None:
        return "–"
    if isinstance(x, bool):
        return "ja" if x else "nein"
    if isinstance(x, float):
        return (f"{x:.1f}" if abs(x) >= 10 else f"{x:.{nd}f}").replace(".", ",")
    return esc(x)


def short(doc: str) -> str:
    return "Erstsemester" if "Erstsemester" in doc else doc


def r1(x):
    return f"{x:.1f}".replace(".", ",") if isinstance(x, (int, float)) and not isinstance(x, bool) else fmt(x)


def r4(x):
    return f"{x:.4f}".replace(".", ",") if isinstance(x, (int, float)) and not isinstance(x, bool) else fmt(x)


def table(header, rows, widths, win_rows=()):
    data = [[Paragraph(esc(h), ST["hdr"]) for h in header]]
    for r in rows:
        data.append([c if isinstance(c, Paragraph) else Paragraph(c if isinstance(c, str) and c.startswith("<") else fmt(c), ST["cell"])
                     for c in r])
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), ACCENT), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
             ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#9fb3c8")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    for i in win_rows:
        style.append(("BACKGROUND", (0, i + 1), (-1, i + 1), WIN))
    for i in range(len(rows)):
        if i not in win_rows and i % 2:
            style.append(("BACKGROUND", (0, i + 1), (-1, i + 1), colors.HexColor("#f4f7fa")))
    t.setStyle(TableStyle(style))
    return t


def findings_block(story, key, F):
    f = F.get(key, {})
    if f.get("result"):
        story.append(P("<b>Ergebnis.</b> " + f["result"]))
    for b in f.get("notes", []):
        story.append(P("• " + b))
    if f.get("decision"):
        story.append(P("<b>Entscheidung.</b> " + f["decision"]))


def best_idx(rows, key, reverse=True):
    vals = [(i, r[key]) for i, r in enumerate(rows) if isinstance(r[key], (int, float))]
    if not vals:
        return ()
    best = max(v for _, v in vals) if reverse else min(v for _, v in vals)
    return tuple(i for i, v in vals if v == best)


def build():
    F = load("findings.json") or {}
    env = load("environment.json") or {}
    story = []
    story.append(P("Technologietest pdfa11y: Testprotokoll und Ergebnisse", "title"))
    story.append(P(f"Stand {date.today().isoformat()} · Testdokumente: „Informationen für Erstsemester.pdf“ (32 Seiten) und "
                   "„gesamtmitdb2518.pdf“ (4 Seiten) · Rohdaten und Skripte: Ordner <i>tests/Technology Testing</i>", "small"))
    story.append(Spacer(1, 6))
    story.append(P("Zusammenfassung", "h1"))
    for b in F.get("summary", []):
        story.append(P("• " + b))
    rec = F.get("recommendation", [])
    if rec:
        story.append(P("Empfohlene Zusammensetzung", "h2"))
        story.append(table(["Schritt", "Empfehlung", "Begründung (kurz)"], [[a, b, c] for a, b, c in rec], [30, 45, 100]))

    # protocol
    story.append(PageBreak())
    story.append(P("1 Testprotokoll", "h1"))
    for para in F.get("protocol_intro", []):
        story.append(P(para))
    story.append(table(["ID", "Schritt", "Kandidaten", "Referenz", "Metriken", "Entscheidungsregel"],
                       F.get("protocol_table", []), [9, 20, 38, 33, 40, 35]))
    story.append(P("Allgemeine Regeln", "h2"))
    for b in F.get("protocol_rules", []):
        story.append(P("• " + b))

    # T1
    story.append(PageBreak())
    story.append(P("2 Ergebnisse je Verarbeitungsschritt", "h1"))
    t1 = load("T1_parsing.json")
    if t1:
        story.append(P("T1 PDF parsen", "h2"))
        rows = []
        for doc, v in t1.items():
            for lib, x in v.items():
                rows.append([doc, lib, x.get("ok"), x.get("time_s"), x.get("pages"), x.get("struct_tree"), x.get("lang"),
                             x.get("fonts"), x.get("access_struct_elems"), x.get("access_content_ops")])
        story.append(table(["Dokument", "Bibliothek", "ok", "Zeit s", "Seiten", "Struktur", "Lang", "Schriften",
                            "Strukturelemente", "Inhaltsoperatoren"], rows, [24, 18, 8, 13, 11, 13, 13, 14, 32, 32]))
        findings_block(story, "T1", F)
    t2 = load("T2_text_extraction.json")
    if t2:
        story.append(P("T2 Textextraktion", "h2"))
        story.append(P("Referenz: " + esc(t2["reference"]) + ". Precision/Recall/F1 als Mikro-Mittel über alle Wörter der "
                       "Stichprobenseiten; Reihenfolge = Ähnlichkeit der Wortfolge (0–1).", "small"))
        for doc, v in t2["docs"].items():
            rows = [[k, a["aggregate"]["precision"], a["aggregate"]["recall"], a["aggregate"]["f1"],
                     a["aggregate"]["order_similarity"], a["aggregate"]["time_s_per_page"], a["aggregate"]["unmapped"]]
                    for k, a in v.items()]
            story.append(KeepTogether([P(f"<b>{esc(doc)}</b>", "small"),
                                       table(["Extraktor", "Precision", "Recall", "F1", "Reihenfolge", "s/Seite", "unzugeordnet"],
                                             rows, [44, 20, 20, 20, 22, 20, 20], best_idx(rows and [dict(f1=r[3]) for r in rows], "f1"))]))
            story.append(Spacer(1, 4))
        t6 = load("T6_structure.json") or []
        ro = [r for r in t6 if r.get("reading_order_similarity") is not None]
        if ro:
            story.append(P("Lesereihenfolge des geschriebenen Strukturbaums (pdfa11y-Layout mit XY-Cut, gegen dieselbe "
                           "Referenz):", "small"))
            story.append(table(["Konfiguration", "Dokument", "Reihenfolge"],
                               [[r["config"], r["doc"], r["reading_order_similarity"]] for r in ro], [70, 60, 25]))
        findings_block(story, "T2", F)
    t3 = load("T3_ocr.json")
    if t3:
        story.append(P("T3 OCR", "h2"))
        story.append(P("Ground Truth: " + esc(t3["ground_truth"]) + f", {t3['dpi']} dpi.", "small"))
        rows = []
        for doc, v in t3["docs"].items():
            for k, a in v.items():
                g = a["aggregate"]
                rows.append([doc, k, g["precision"], g["recall"], g["f1"], g["umlaut_recall"], g["time_s"]])
        story.append(table(["Dokument", "Engine", "Precision", "Recall", "F1", "Umlaute", "s/Seite"], rows,
                           [26, 46, 20, 20, 20, 20, 18], best_idx([dict(f1=r[4]) for r in rows], "f1")))
        findings_block(story, "T3", F)
    t4 = load("T4_language.json")
    if t4:
        story.append(P("T4 Spracherkennung", "h2"))
        story.append(P(f"{t4['segments']} Segmente (Zufallsstichprobe und gezielte Stichprobe), Beschriftung von Hand. "
                       "Segmente ohne eindeutige Sprache (Adressen, Namen) sind ausgenommen.", "small"))
        rows = [[k, v["accuracy"], v["n"], v["no_answer"], v["time_ms_per_segment"],
                 ", ".join(f"{e['id']}→{e['pred'] or 'keine Antwort'}" for e in v["errors"][:6]) or "–"] for k, v in t4["detectors"].items()]
        story.append(table(["Verfahren", "Genauigkeit", "n", "ohne Antwort", "ms/Segment", "Fehler (Auszug)"], rows,
                           [36, 20, 10, 18, 18, 73], best_idx([dict(a=r[1]) for r in rows], "a")))
        findings_block(story, "T4", F)
    t5 = load("T5_rendering.json")
    if t5:
        story.append(P("T5 Rendering", "h2"))
        rows = [[doc, v["pypdfium2_s_per_page"], v["pymupdf_s_per_page"], v["pixels_diff_gt24_mean"]] for doc, v in t5["docs"].items()]
        story.append(table(["Dokument", "pypdfium2 s/Seite", "PyMuPDF s/Seite", "Pixel abweichend (Anteil)"], rows, [50, 35, 35, 45]))
        findings_block(story, "T5", F)
    t6 = load("T6_structure.json")
    if t6:
        story.append(PageBreak())
        story.append(P("T6 Strukturerkennung", "h2"))
        rows = []
        for r in t6:
            rows.append([r["config"], short(r["doc"]), r.get("status"), r.get("integrity"), r.get("T"),
                         r.get("struct_pass_share"), len(r["verapdf_failed_rules"]) if r.get("verapdf_failed_rules") is not None else None,
                         r1(r.get("t_repair")), r4(r.get("credits_header"))])
        story.append(table(["Konfiguration", "Dokument", "Status", "Integrität", "T", "Struktur-Anf.", "veraPDF Regeln",
                            "Zeit s", "Credits"], rows, [48, 20, 14, 18, 12, 16, 15, 13, 14]))
        story.append(Spacer(1, 4))
        story.append(P("Rollen im erzeugten Strukturbaum (Auszug):", "small"))
        rrows = [[r["config"], short(r["doc"])] + [(r.get("roles") or {}).get(k) for k in ("H1", "H2", "H3", "H4", "H5", "H6", "P", "L", "Table", "Figure", "TOC")]
                 for r in t6 if r.get("roles") and r.get("status") != "failed"]
        story.append(table(["Konfiguration", "Dokument", "H1", "H2", "H3", "H4", "H5", "H6", "P", "L", "Table", "Figure", "TOC"],
                           rrows, [48, 20, 9, 9, 9, 9, 9, 9, 10, 8, 10, 11, 9]))
        story.append(Spacer(1, 4))
        story.append(P("Nicht erfüllte Strukturanforderungen und verletzte veraPDF-Regeln:", "small"))
        frows = [[r["config"], short(r["doc"]), ", ".join(k for k, v in (r.get("struct_reqs") or {}).items() if v == "fail") or "–",
                  ", ".join(r.get("verapdf_failed_rules") or []) or ("–" if r.get("verapdf_failed_rules") is not None else "kein Lauf"),
                  (r.get("error") or "")[:90]] for r in t6]
        story.append(table(["Konfiguration", "Dokument", "Anforderungen fail", "veraPDF", "Fehler"], frows, [44, 20, 36, 40, 35]))
        findings_block(story, "T6", F)
    t6b = load("T6b_reading_order.json")
    if t6b:
        story.append(P("T6b Lesereihenfolge (Nachtest mit von Hand geprüfter Referenz)", "h2"))
        story.append(P("Referenz: Lesebereiche je Seite von Hand nach Sichtprüfung festgelegt (Doppelseite: linke, dann rechte "
                       "Seite; Spalten nacheinander), Wörter je Bereich von oben nach unten, laufende Kopfzeilen ausgenommen. "
                       "Maß: Ähnlichkeit der Wortfolge des Strukturbaums (SequenceMatcher, 0–1).", "small"))
        pages = t6b["pages_1based"]
        rows = [[r["run"], r["mean"]] + [r["pages"].get(str(p - 1), r["pages"].get(p - 1)) for p in pages] for r in t6b["runs"]]
        story.append(table(["Pipeline", "Mittel"] + [f"S. {p}" for p in pages], rows, [40, 18] + [18] * len(pages)))
        findings_block(story, "T6b", F)
    t7 = load("T7_alt_text.json")
    if t7:
        story.append(PageBreak())
        story.append(P("T7 Alternativtexte", "h2"))
        rows = []
        for r in t7:
            ar = r.get("alt_rules") or {}
            rows.append([r["config"], short(r["doc"]), f"{r.get('figures_with_alt')}/{r.get('figures')}",
                         (ar.get("PER-01-S1") or {}).get("score"), (ar.get("PER-02-S1") or {}).get("score"),
                         (ar.get("PER-03-S1") or {}).get("score"),
                         r.get("alt_score_mean") if (ar.get("PER-01-S1") or {}).get("score") is not None else None, r1(r.get("t_repair")),
                         r4(r.get("credits_header")), r4(r.get("eval_credits"))])
        story.append(table(["Konfiguration", "Dokument", "Bilder mit Alt", "PER-01", "PER-02", "PER-03", "Mittel",
                            "Zeit s", "Credits Rep.", "Credits Bew."], rows, [40, 20, 15, 13, 13, 13, 13, 13, 15, 15]))
        findings_block(story, "T7", F)
    t8 = load("T8_validation.json")
    if t8:
        story.append(P("T8 Validierung", "h2"))
        rt = t8.get("verapdf_runtime", {})
        rows = [[short(doc), prof, v["median_s"], v["result"]] for doc, d in rt.items() for prof, v in d.items()]
        story.append(table(["Dokument (Ausgabe A1)", "veraPDF-Profil", "Laufzeit s (Median)", "Ergebnis"], rows, [60, 30, 35, 30]))
        story.append(Spacer(1, 4))
        rows = [[r["config"], short(r["doc"]), ", ".join(r["verapdf_failed_rules"] or []) or "–",
                 ", ".join(r["pdfeval_det_fail_reqs"] or []) or "–"] for r in t8.get("runs", [])]
        story.append(table(["Konfiguration", "Dokument", "veraPDF ua1 verletzt", "pdfeval nicht erfüllt (deterministisch)"],
                           rows, [48, 22, 40, 65]))
        findings_block(story, "T8", F)
    t9 = load("T9_formula.json")
    if t9:
        story.append(PageBreak())
        story.append(P("T9 Mathematische Formeln (GPT.pdf, Seite 6)", "h2"))
        story.append(P("Fünf Formeln als Rasterbild; Referenz-LaTeX von Hand. 'Inhaltlich richtig' von Hand geprüft, "
                       "'exakt' = gleich nach automatischer Vereinheitlichung (Leerraum, Klammern, Stilbefehle).", "small"))
        rows = [[r["label"], "ja" if r["local"] else "nein (uniGPT)", f"{r['semantic_correct']}/5", f"{r['exact']}/5",
                 r["similarity"], r["s_per_formula"], r.get("note", "")[:70]] for r in t9["recognition"]]
        story.append(table(["Werkzeug", "lokal", "inhaltlich richtig", "exakt", "Ähnlichkeit", "s/Formel", "Befund"],
                           rows, [42, 18, 18, 12, 16, 14, 55]))
        story.append(Spacer(1, 4))
        story.append(table(["Formeln finden", "Ergebnis"], [[k, v] for k, v in t9["detection"].items()], [60, 115]))
        story.append(Spacer(1, 4))
        rows = [[r["pipeline"], r["PER-14"], r["S1"], r["T"], ", ".join(r["verapdf_ua1"])] for r in t9["pipelines"]]
        story.append(table(["Pipeline", "PER-14", "PER-14-S1", "T", "veraPDF ua1 verletzt"], rows, [40, 50, 18, 14, 53]))
        findings_block(story, "T9", F)
    ex = load("T7_alt_examples.json")
    if ex:
        story.append(P("Beispiele Alternativtexte (Erstsemester, gleiche Abbildungen)", "h2"))
        story.append(table(["Seite", "gemma-4-31B-it", "gemma-3-27b-it"],
                           [[e["page"], e["gemma-4-31B-it"] or "(als dekorativ eingestuft, kein Alt)", e["gemma-3-27b-it"]] for e in ex],
                           [12, 82, 82]))

    story.append(PageBreak())
    story.append(P("3 Während der Tests gefundene und behobene Fehler", "h1"))
    for b in F.get("defects", []):
        story.append(P("• " + b))
    story.append(P("4 Grenzen", "h1"))
    for b in F.get("limitations", []):
        story.append(P("• " + b))
    story.append(P("5 Umgebung und Versionen", "h1"))
    story.append(table(["Komponente", "Version / Einstellung"], [[k, v] for k, v in env.items()], [60, 115]))
    story.append(P("6 Dateien", "h1"))
    for b in F.get("files", []):
        story.append(P("• " + b))

    def on_page(c, doc):
        c.saveState()
        c.setFont("Body", 7.5)
        c.setFillColor(colors.grey)
        c.drawString(18 * mm, 10 * mm, "Technologietest pdfa11y · Testprotokoll")
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Seite {doc.page}")
        c.restoreState()

    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=17 * mm, rightMargin=17 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title="Technologietest pdfa11y: Testprotokoll", author="pdfa11y Technologietest",
                            subject="Vergleich der Technologien je Verarbeitungsschritt", lang="de-DE")
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    print("->", OUT)


if __name__ == "__main__":
    build()
