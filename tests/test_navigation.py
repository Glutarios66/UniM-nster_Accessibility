"""Navigation enhancement: plain-text cross-references, TOC entries and URLs become invisible, tagged links.

Checks precision (only unique targets, no self-links, unresolved references reported), correct targets,
PDF/UA-relevant tagging (Link + OBJR, TOCI > Reference > Link) and that the rendered pages are unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path

import pikepdf
import pytest


def _make(path: Path) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("Navigationstest")
    W, H = A4

    def head(txt, y, size=16):
        c.setFont("Helvetica-Bold", size)
        c.drawString(72, y, txt)

    def para(lines, y):
        c.setFont("Helvetica", 11)
        for k, l in enumerate(lines):
            c.drawString(72, y - k * 15, l)

    # page 1: table of contents with dot leaders
    head("Inhaltsverzeichnis", H - 90)
    c.setFont("Helvetica", 11)
    for k, (t, pg) in enumerate([("1 Einleitung", "2"), ("2 Methodik", "2"), ("2.1 Daten", "3")]):
        y = H - 130 - k * 18
        c.drawString(72, y, t)
        c.drawString(250, y, "." * 40)
        c.drawRightString(W - 72, y, pg)
    c.showPage()
    # page 2
    head("1 Einleitung", H - 90)
    para(["Wie in Kapitel 2 beschrieben und in Abbildung 1 gezeigt, folgt der Aufbau einem",
          "festen Schema. Weitere Informationen unter https://www.uni-muenster.de/ oder per",
          "Mail an kontakt@example.org. Ein Verweis auf Kapitel 9 hat kein Ziel."], H - 120)
    head("2 Methodik", H - 200)
    para(["Die Methodik wird im Folgenden beschrieben und in mehreren Schritten umgesetzt."], H - 225)
    c.setFillColorRGB(0.2, 0.4, 0.8)
    c.rect(72, H - 420, 200, 150, fill=1, stroke=0)
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Oblique", 10)
    c.drawString(72, H - 440, "Abbildung 1: Ablauf der Methodik in drei Schritten.")
    c.showPage()
    # page 3
    head("2.1 Daten", H - 90, 13)
    para(["Die verwendeten Werte stehen in Tabelle 1 und werden in Abschnitt 2.1 erläutert.",
          "Zurück zur Einleitung in Kapitel 1."], H - 115)
    c.setFont("Helvetica-Oblique", 10)
    c.drawString(72, H - 170, "Tabelle 1: Übersicht der Werte.")
    c.setFont("Helvetica", 11)
    for r, row in enumerate([("Merkmal", "Wert"), ("A", "1"), ("B", "2")]):
        for col, v in enumerate(row):
            c.drawString(72 + col * 120, H - 190 - r * 16, v)
    c.save()
    return path


def _render(pdf: Path) -> list:
    import pypdfium2 as pdfium
    d = pdfium.PdfDocument(str(pdf))
    try:
        return [d[i].render(scale=1.0).to_pil().convert("RGB") for i in range(len(d))]
    finally:
        d.close()


@pytest.fixture(scope="module")
def nav_run(tmp_path_factory):
    from pdfa11y.adapters.writer import std_fonts
    from pdfa11y.application.services import Service
    src = _make(tmp_path_factory.mktemp("nav") / "nav.pdf")
    svc = Service()
    # the fixture uses non-embedded Helvetica; its Liberation substitute (D30) changes glyph shapes, which would hide
    # whether the links change the rendering
    font_dir, std_fonts.FONT_DIR = std_fonts.FONT_DIR, tmp_path_factory.mktemp("no-fonts")
    try:
        rs = svc.process_file(src, "baseline", {"no_cache": True})
    finally:
        std_fonts.FONT_DIR = font_dir
    return src, rs


def _links(pdf_path: Path) -> list[dict]:
    out = []
    with pikepdf.open(pdf_path) as pdf:
        idx = {p.objgen: i for i, p in enumerate(pdf.pages)}
        for pi, page in enumerate(pdf.pages):
            for a in page.obj.get("/Annots") or []:
                if a.get("/Subtype") != pikepdf.Name.Link:
                    continue
                act = a.get("/A")
                d = {"page": pi, "contents": str(a.get("/Contents", "")), "struct_parent": "/StructParent" in a,
                     "border": [int(x) for x in a.get("/Border", [])], "ap": "/AP" in a}
                if act is not None and act.get("/S") == pikepdf.Name.URI:
                    d["uri"] = str(act.URI)
                elif act is not None:
                    d["target_page"] = idx.get(act.D[0].objgen)
                    d["sd"] = "/SD" in act
                out.append(d)
    return out


def test_links_created_with_correct_targets(nav_run):
    src, rs = nav_run
    assert rs.status in ("succeeded", "partial"), rs.status
    links = _links(rs.output_pdf)
    by = lambda needle: [l for l in links if needle in l["contents"]]
    # TOC (page 1) -> headings
    toc = [l for l in links if l["page"] == 0]
    assert sorted(l.get("target_page") for l in toc) == [1, 1, 2], toc
    # cross-references on page 2/3
    assert any(l["page"] == 1 and l.get("target_page") == 1 and "Methodik" in l["contents"] for l in links)  # Kapitel 2
    assert any(l["page"] == 1 and "Abbildung 1" in l["contents"] for l in links)
    assert any(l["page"] == 2 and "Tabelle 1" in l["contents"] for l in links)
    assert any(l["page"] == 2 and l.get("target_page") == 1 and "Einleitung" in l["contents"] for l in links)  # Kapitel 1
    # URL / e-mail
    assert any(l.get("uri") == "https://www.uni-muenster.de/" for l in links)
    assert any(l.get("uri") == "mailto:kontakt@example.org" for l in links)
    # "Kapitel 9" has no target -> no link, reported
    assert not by("Kapitel 9")
    run_ir = json.loads((rs.run_dir / "ir.json").read_text())
    assert any(i["code"] == "enrich.nav_unresolved_reference" and "9" in i["message"] for i in run_ir["issues"])
    # invisible, tagged, structure destination
    for l in links:
        assert l["border"] == [0, 0, 0] and not l["ap"] and l["struct_parent"], l
        if "target_page" in l:
            assert l["sd"], l


def test_self_reference_not_linked(nav_run):
    """Headings and captions are never link sources: '2.1 Daten' and 'Tabelle 1:' themselves stay unlinked."""
    _, rs = nav_run
    with pikepdf.open(rs.output_pdf) as pdf:
        for a in pdf.pages[2].obj.get("/Annots") or []:
            r = [float(x) for x in a.Rect]
            assert not (r[1] > 740), "heading line itself was linked"


def test_tagging_link_objr_and_toci_reference(nav_run):
    _, rs = nav_run
    with pikepdf.open(rs.output_pdf) as pdf:
        links, parents = 0, set()
        stack = [pdf.Root.StructTreeRoot.K]
        while stack:
            k = stack.pop()
            if isinstance(k, pikepdf.Array):
                stack.extend(k)
                continue
            if not isinstance(k, pikepdf.Dictionary) or "/S" not in k:
                continue
            if k.S == pikepdf.Name.Link:
                links += 1
                kids = k.K if isinstance(k.K, pikepdf.Array) else [k.K]
                assert any(isinstance(x, pikepdf.Dictionary) and x.get("/Type") == pikepdf.Name.OBJR for x in kids)
                assert any(isinstance(x, int) or (isinstance(x, pikepdf.Dictionary) and "/MCID" in x) for x in kids), \
                    "link text (MCID) must be inside the Link element"
                parents.add(str(k.P.S))
            stack.append(k.get("/K"))
        assert links >= 8
        assert "/TOCI" not in parents  # TOCI > Reference > Link


def test_pages_visually_unchanged(nav_run):
    from PIL import ImageChops
    src, rs = nav_run
    a, b = _render(src), _render(rs.output_pdf)
    assert len(a) == len(b)
    for x, y in zip(a, b):
        assert x.size == y.size
        diff = ImageChops.difference(x, y).getextrema()
        assert max(hi for _, hi in diff) <= 24, diff


def _toks(words, gaps=None, size=11.0):
    from pdfa11y.ir.models import BBox, TextSpan
    out, x = [], 72.0
    for k, w in enumerate(words):
        wdt = 6.0 * len(w)
        out.append(TextSpan(id=f"t{k}", page=0, op_index=k, char_start=0, char_end=len(w), text=w,
                            bbox=BBox(x0=x, y0=700, x1=x + wdt, y1=711), font_size=size))
        x += wdt + (gaps[k] if gaps and k < len(gaps) else 3.0)
    return out


@pytest.mark.parametrize("words,gaps,expect", [
    (["Kap.9", "beschrieben"], None, ("heading", "9", 1)),                # glued abbreviation + number
    (["Abb.1", "erreicht"], None, ("figure", "1", 1)),
    (["Kap.1", "0.", "30"], [0.0, 3.0], ("heading", "10", 2)),             # letter-spaced "10"
    (["Kapitel", "3.2", "zeigt"], None, ("heading", "3.2", 2)),
    (["siehe", "Tabelle", "4,"], None, None),                              # parse starts at index 0 -> not a ref
])
def test_parse_reference_variants(words, gaps, expect):
    from pdfa11y.adapters.enrich.navigation import _parse_reference
    r = _parse_reference(_toks(words, gaps), 0)
    if expect is None:
        assert r is None
    else:
        assert (r[0], r[1], len(r[2])) == expect


def test_external_and_enumeration_guards():
    from pdfa11y.adapters.enrich.navigation import _enumerated_numbers, _external_context, _parse_reference
    t = _toks(["Kap.7", "des", "Antrags"])
    assert _external_context(t, _parse_reference(t, 0)[3])
    t = _toks(["Kap.7", "und", "12", "verglichen"])
    assert _enumerated_numbers(t, _parse_reference(t, 0)[3]) == ["12"]
    t = _toks(["Kapitel", "7", "zeigt"])
    r = _parse_reference(t, 0)
    assert not _external_context(t, r[3]) and _enumerated_numbers(t, r[3]) == []


def test_range_reference_not_linked():
    from pdfa11y.adapters.enrich.navigation import _parse_reference, _range_context
    for words in (["Kap.6", "-", "7"], ["Kapitel", "6", "bis", "8"], ["Kap.6", "–7"]):
        t = _toks(words)
        assert _range_context(t, _parse_reference(t, 0)[3]), words
    t = _toks(["Kapitel", "6", "zeigt"])
    assert not _range_context(t, _parse_reference(t, 0)[3])


def _toks_lines(lines):
    """[[word, ...], [word, ...]] -> spans on consecutive lines."""
    from pdfa11y.ir.models import BBox, TextSpan
    out, k = [], 0
    for li, words in enumerate(lines):
        x = 72.0
        for w in words:
            out.append(TextSpan(id=f"t{k}", page=0, op_index=k, char_start=0, char_end=len(w), text=w,
                                bbox=BBox(x0=x, y0=700 - 15 * li, x1=x + 6 * len(w), y1=711 - 15 * li), font_size=11.0))
            x += 6 * len(w) + 3
            k += 1
    return out


@pytest.mark.parametrize("lines,expect", [
    # slug path (2026-11-10): hyphen-joined words before and after the break -> the hyphen belongs to the URL
    ([["https://www.asta.ms/referat-fuer-behinderte-und-"], ["chronisch-kranke-studierende/", "Die"]],
     "https://www.asta.ms/referat-fuer-behinderte-und-chronisch-kranke-studierende/"),
    # typographic hyphenation of a word stays ambiguous (not linked)
    ([["https://www.uni-muenster.de/meldeangelegen-"], ["heiten", "Die"]], "AMBIGUOUS"),
    ([["https://www.uni.de/studium/bewerbung-"], ["und-zulassung", "Die"]], "AMBIGUOUS"),
    ([["https://www.uni-muenster.de/ZSB/"], ["einfuehrungen", "Die"]], "https://www.uni-muenster.de/ZSB/einfuehrungen"),
    ([["https://www.uni-muenster.de/ZSB/"], ["und", "weitere"]], "https://www.uni-muenster.de/ZSB/"),
    ([["https://indico.uni-muenster.de/event/4505/"], ["11", "Uhr"]], "https://indico.uni-muenster.de/event/4505/"),
    ([["https://indico.uni-muenster."], ["de/event/4505/", "weiter"]], "https://indico.uni-muenster.de/event/4505/"),
    ([["https://www.uni-muenster.de/IT/"], ["Universitäts-", "bibliothek"]], "https://www.uni-muenster.de/IT/"),  # complete
    ([["siehe", "https://www.asta.ms."], ["Externe", "Angebote"]], None),  # sentence end, next line is prose
])
def test_wrapped_urls(lines, expect):
    from pdfa11y.adapters.enrich.navigation import _join_wrapped_url
    t = _toks_lines(lines)
    i = next(k for k, s in enumerate(t) if s.text.startswith("http"))
    _, full, _, amb = _join_wrapped_url(t, i)
    if expect == "AMBIGUOUS":
        assert amb
    else:
        assert not amb and full == (expect or "https://www.asta.ms"), full


# --- existing TOC links with wrong destinations (PAC 2024: "TOCI" elements are correctly linked to headings) -------

def _make_toc_with_links(path: Path) -> Path:
    """Page 1: TOC whose entries already carry links; 'Einleitung' is correct, 'Methodik' points to the wrong page,
    'Daten' to the whole page (/Fit). Leaders are spaced dots as LaTeX writes them."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("TOC-Linktest")
    W, H = A4
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, H - 90, "Inhaltsverzeichnis")
    c.setFont("Helvetica", 11)
    for k, (t, pg, key) in enumerate([("1 Einleitung", "2", "d_einl"), ("2 Methodik", "2", "d_meth"), ("3 Daten", "3", "d_dat")]):
        y = H - 130 - k * 18
        c.drawString(72, y, t)
        c.drawString(250, y, ". " * 20)
        c.drawRightString(W - 72, y, pg)
        c.linkRect("", key, (70, y - 3, W - 70, y + 11), relative=0, thickness=0)
    c.showPage()
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, H - 90, "1 Einleitung")
    c.bookmarkPage("d_einl", fit="XYZ", left=72, top=H - 70)          # 20 pt above the heading: correct
    c.setFont("Helvetica", 11)
    c.drawString(72, H - 120, "Der Bericht beginnt mit einer kurzen Einleitung in das Thema.")
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, H - 300, "2 Methodik")
    c.setFont("Helvetica", 11)
    c.drawString(72, H - 330, "Die Methodik wird in mehreren Schritten beschrieben.")
    c.showPage()
    c.bookmarkPage("d_meth", fit="XYZ", left=72, top=H - 40)          # wrong: page 3 instead of page 2
    c.bookmarkPage("d_dat", fit="Fit")                                 # whole page instead of the heading
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, H - 400, "3 Daten")
    c.setFont("Helvetica", 11)
    c.drawString(72, H - 430, "Die Daten stammen aus einer Befragung im Jahr 2025.")
    c.save()
    return path


def test_existing_toc_links_are_retargeted_to_their_headings(tmp_path):
    from pdfa11y.application.services import Service
    src = _make_toc_with_links(tmp_path / "toc_links.pdf")
    rs = Service().process_file(src, "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    run = Service().get_run(rs.run_id)
    nav = next(s for s in run["stages"] if s["adapter"] == "navigation_links")
    assert "existing_toc_links_checked=3" in nav["summary"]
    fixed = [d for d in run["decisions"] if d["rule"] == "writer.toc_link.retarget"]
    assert sorted(d["features"]["new_page"] for d in fixed) == [2, 3]  # Methodik and Daten; Einleitung untouched
    H = 841.89
    with pikepdf.open(rs.output_pdf) as pdf:
        idx = {p.objgen: i for i, p in enumerate(pdf.pages)}
        dests = {}
        for a in pdf.pages[0].obj.Annots:
            if a.get("/Subtype") != pikepdf.Name.Link:
                continue
            act = a.get("/A")
            d = act.D if act is not None else a.get("/Dest")
            dests[round(float(a.Rect[3]))] = d
        meth = next(d for y, d in dests.items() if abs(y - (H - 130 - 18 + 11)) < 2)
        dat = next(d for y, d in dests.items() if abs(y - (H - 130 - 36 + 11)) < 2)
        assert idx[meth[0].objgen] == 1 and str(meth[1]) == "/XYZ" and H - 300 <= float(meth[3]) <= H - 300 + 36
        assert idx[dat[0].objgen] == 2 and str(dat[1]) == "/XYZ" and H - 400 <= float(dat[3]) <= H - 400 + 36


def _make_brochure_toc(path: Path) -> Path:
    """Brochure TOC (InDesign style): page number first, no leaders, every entry linked to its page."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle("Broschüre")
    W, H = A4
    c.setFont("Helvetica-Bold", 20)
    c.drawString(72, H - 90, "Inhalt")
    c.setFont("Helvetica", 11)
    entries = [("2", "Grußworte", "b1"), ("3", "Studienstart", "b2"), ("4", "Beratung und Hilfe", "b3")]
    for k, (pg, t, key) in enumerate(entries):
        y = H - 130 - k * 16
        c.drawString(72, y, f"{pg} {t}")
        c.linkRect("", key, (70, y - 3, 300, y + 11), relative=0, thickness=0)
    c.showPage()
    for pg, t, key in entries:
        c.setFont("Helvetica-Bold", 18)
        c.drawString(72, H - 90, t)
        c.bookmarkPage(key, fit="XYZ", left=72, top=H - 70)
        c.setFont("Helvetica", 11)
        c.drawString(72, H - 120, f"Auf dieser Seite steht der Abschnitt {t} mit einigen erklärenden Sätzen.")
        c.showPage()
    c.save()
    return path


def test_brochure_toc_with_leading_page_numbers(tmp_path):
    """Regression (Erstsemester p. 3): a TOC with the page number first and linked entries becomes TOC > TOCI."""
    from pdfa11y.application.services import Service
    rs = Service().process_file(_make_brochure_toc(tmp_path / "toc_brochure.pdf"), "baseline", {"no_cache": True})
    assert rs.output_pdf is not None, rs.error
    from pdfa11y.devtools.inspect import structure_tree
    tree = json.dumps(structure_tree(rs.output_pdf))
    assert '"TOC"' in tree and tree.count('"TOCI"') == 3
    nav = next(s for s in Service().get_run(rs.run_id)["stages"] if s["adapter"] == "navigation_links")
    assert "existing_toc_links_checked=3" in nav["summary"]


def test_url_split_into_touching_runs_on_one_line():
    """2026-11-20 (01030000000030.pdf): the source draws "http://dx.doi.org/10." and "5772/intechopen.90696" with two
    text operators on one line, without a space; the link must cover both. A full stop or comma that touches the URL
    stays outside, and a run after a real gap is not joined."""
    from pdfa11y.adapters.enrich.navigation import _join_wrapped_url
    from pdfa11y.ir.models import BBox, TextSpan

    def sp(i, text, x0, x1, **kw):
        return TextSpan(id=f"u{i}", page=0, op_index=i, char_start=0, char_end=len(text), text=text,
                        bbox=BBox(x0=x0, y0=100, x1=x1, y1=109), font_size=9, **kw)
    doi = [sp(0, "http://dx.doi.org/10.", 95.9, 168.6), sp(1, "5772/intechopen.90696", 167.7, 249.6)]
    assert _join_wrapped_url(doi, 0)[1] == "http://dx.doi.org/10.5772/intechopen.90696"
    assert _join_wrapped_url(doi, 0, same_line=False)[1] == "http://dx.doi.org/10"          # previous rule
    dot = [sp(0, "(https://service.uni-muenster.de/go)", 0, 150), sp(1, ".", 150.2, 152)]
    used, full, _, _ = _join_wrapped_url(dot, 0)
    assert len(used) == 1 and full == "https://service.uni-muenster.de/go"                   # punctuation stays outside
    gap = [sp(0, "https://www.uni.de/", 0, 80), sp(1, "info", 84, 100)]                      # 0.44 em: a word gap
    assert len(_join_wrapped_url(gap, 0)[0]) == 1
