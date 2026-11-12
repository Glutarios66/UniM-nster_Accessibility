"""Deterministic generator for pilot (development) and held-out evaluation PDFs.

All documents are synthetic and generated reproducibly with reportlab (BSD) and
Pillow.  Fonts are the Bitstream Vera fonts shipped with reportlab, embedded as
TrueType subsets (so fixtures can, in principle, reach PDF/UA conformance);
one fixture intentionally uses the non-embedded standard-14 Helvetica.

Pilot set (``fixtures/pilot``) is used while developing heuristics.  The
evaluation set (``fixtures/eval``) uses different texts/layout parameters and
must not be used for tuning (see docs/experiments.md).
"""

from __future__ import annotations

import io
import json
import random
from pathlib import Path

import pikepdf
from PIL import Image, ImageDraw

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    from reportlab.platypus import (
        BaseDocTemplate, Frame, Image as RLImage, ListFlowable, ListItem, PageTemplate, Paragraph,
        SimpleDocTemplate, Spacer, Table, TableStyle,
    )
    from reportlab.lib.fonts import addMapping
except ImportError as exc:  # pragma: no cover
    raise SystemExit("reportlab is required for fixture generation: uv sync --group dev") from exc

LOREM = (
    "Accessible documents allow people who use assistive technologies to perceive, navigate and understand "
    "content. Screen readers rely on the logical structure of a tagged PDF rather than on its visual layout. "
    "When headings, paragraphs, lists and tables are marked up correctly, users can move through a document "
    "efficiently and understand relationships between its parts. "
)
LOREM_DE = (
    "Barrierefreie Dokumente ermöglichen Menschen, die assistive Technologien verwenden, Inhalte "
    "wahrzunehmen und zu verstehen. Bildschirmleser verwenden die logische Struktur eines getaggten PDF "
    "und nicht das visuelle Layout. Überschriften, Absätze und Tabellen müssen korrekt ausgezeichnet sein. "
)


def _fonts() -> None:
    if "Vera" in pdfmetrics.getRegisteredFontNames():
        return
    pdfmetrics.registerFont(TTFont("Vera", "Vera.ttf"))
    pdfmetrics.registerFont(TTFont("VeraBd", "VeraBd.ttf"))
    pdfmetrics.registerFont(TTFont("VeraIt", "VeraIt.ttf"))
    pdfmetrics.registerFont(TTFont("VeraBI", "VeraBI.ttf"))
    addMapping("Vera", 0, 0, "Vera"); addMapping("Vera", 1, 0, "VeraBd")
    addMapping("Vera", 0, 1, "VeraIt"); addMapping("Vera", 1, 1, "VeraBI")


def _styles(base: str = "Vera", size: float = 10.5):
    bold = "VeraBd" if base == "Vera" else "Helvetica-Bold"
    return {
        "title": ParagraphStyle("title", fontName=bold, fontSize=20, leading=24, spaceAfter=14),
        "h2": ParagraphStyle("h2", fontName=bold, fontSize=14.5, leading=18, spaceBefore=10, spaceAfter=6),
        "h3": ParagraphStyle("h3", fontName=bold, fontSize=12, leading=15, spaceBefore=8, spaceAfter=4),
        "body": ParagraphStyle("body", fontName=base, fontSize=size, leading=size * 1.35, spaceAfter=6),
        "caption": ParagraphStyle("caption", fontName="VeraIt" if base == "Vera" else "Helvetica-Oblique",
                                  fontSize=9, leading=11, spaceBefore=3, spaceAfter=10),
        "cell": ParagraphStyle("cell", fontName=base, fontSize=9.5, leading=12),
        "cellh": ParagraphStyle("cellh", fontName=bold, fontSize=9.5, leading=12),
    }


def chart_png(seed: int = 1, kind: str = "bar", size=(520, 300)) -> bytes:
    rnd = random.Random(seed)
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    w, h = size
    d.line([(40, h - 30), (w - 10, h - 30)], fill="black", width=2)
    d.line([(40, 10), (40, h - 30)], fill="black", width=2)
    if kind == "bar":
        n = 5
        for i in range(n):
            v = rnd.randint(40, h - 60)
            x = 60 + i * (w - 80) // n
            d.rectangle([x, h - 30 - v, x + (w - 80) // n - 20, h - 31], fill=(40 + 40 * i, 90, 200 - 30 * i))
    else:
        pts = [(40 + i * (w - 50) / 9, h - 30 - rnd.randint(20, h - 60)) for i in range(10)]
        d.line(pts, fill=(200, 30, 30), width=3)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def logo_png() -> bytes:
    img = Image.new("RGB", (60, 60), (20, 60, 140))
    d = ImageDraw.Draw(img)
    d.ellipse([10, 10, 50, 50], fill=(240, 200, 40))
    buf = io.BytesIO(); img.save(buf, "PNG")
    return buf.getvalue()


def _header_footer(title: str, logo: bool = False):
    logo_bytes = logo_png() if logo else None

    def draw(c, doc):
        c.saveState()
        c.setFont("Vera", 8)
        c.drawString(2 * cm, A4[1] - 1.2 * cm, title)
        c.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
        c.setLineWidth(0.5)
        c.line(2 * cm, A4[1] - 1.4 * cm, A4[0] - 2 * cm, A4[1] - 1.4 * cm)
        if logo_bytes:
            from reportlab.lib.utils import ImageReader
            c.drawImage(ImageReader(io.BytesIO(logo_bytes)), A4[0] - 3 * cm, A4[1] - 1.35 * cm, 0.9 * cm, 0.9 * cm)
        c.restoreState()
    return draw


def _img(png: bytes, width: float) -> RLImage:
    im = Image.open(io.BytesIO(png))
    ratio = im.height / im.width
    return RLImage(io.BytesIO(png), width=width, height=width * ratio)


# ---------------------------------------------------------------------------
# Pilot documents
# ---------------------------------------------------------------------------


def report_with_figure(path: Path, seed: int = 1, title: str = "Accessible Reporting Guidelines",
                       base_font: str = "Vera", logo: bool = True) -> dict:
    _fonts()
    st = _styles(base_font)
    doc = SimpleDocTemplate(str(path), pagesize=A4, title="", author="Fixture Generator",
                            leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2.2 * cm, bottomMargin=2 * cm)
    story = [Paragraph(title, st["title"]),
             Paragraph("1 Introduction", st["h2"]),
             Paragraph(LOREM * 2, st["body"]),
             Paragraph("This report also links to the <a href=\"https://www.w3.org/WAI/\" color=\"blue\">"
                       "W3C Web Accessibility Initiative</a> for further reading.", st["body"]),
             Paragraph("1.1 Scope", st["h3"]),
             Paragraph(LOREM, st["body"]),
             Paragraph("The main contributions are:", st["body"]),
             ListFlowable([ListItem(Paragraph(t, st["body"])) for t in (
                 "a modular remediation pipeline for existing PDF files,",
                 "a shared intermediate representation with provenance,",
                 "automatic validation with external validators.")],
                 bulletType="bullet", start="•", leftIndent=18, bulletFontName=base_font),
             Paragraph("2 Results", st["h2"]),
             Paragraph(LOREM, st["body"]),
             _img(chart_png(seed), 11 * cm),
             Paragraph("Figure 1: Number of remediated documents per quarter, grouped by document type.", st["caption"]),
             Paragraph(LOREM * 2, st["body"]),
             Paragraph("2.1 Procedure", st["h3"]),
             ListFlowable([ListItem(Paragraph(t, st["body"])) for t in (
                 "Parse the PDF and extract layout.", "Infer the logical structure.",
                 "Write tags and validate the result.")], bulletType="1", leftIndent=18,
                 bulletFontName=base_font),
             Paragraph(LOREM * 3, st["body"]),
             Paragraph("3 Conclusion", st["h2"]),
             Paragraph(LOREM * 2, st["body"])]
    hf = _header_footer(title, logo=logo)
    doc.build(story, onFirstPage=hf, onLaterPages=hf)
    return {"headings": [title, "1 Introduction", "1.1 Scope", "2 Results", "2.1 Procedure", "3 Conclusion"],
            "figures": 1, "lists": 2, "links": 1, "lang": "en"}


def two_column(path: Path, seed: int = 2, title: str = "A Two-Column Study of Reading Order") -> dict:
    _fonts()
    st = _styles("Vera", 9.5)
    doc = BaseDocTemplate(str(path), pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm,
                          topMargin=2 * cm, bottomMargin=2 * cm)
    W, H = A4
    gutter = 0.8 * cm
    colw = (W - 3.6 * cm - gutter) / 2
    title_h = 3 * cm
    first = [Frame(1.8 * cm, H - 2 * cm - title_h, W - 3.6 * cm, title_h, id="title"),
             Frame(1.8 * cm, 2 * cm, colw, H - 4 * cm - title_h, id="c1"),
             Frame(1.8 * cm + colw + gutter, 2 * cm, colw, H - 4 * cm - title_h, id="c2")]
    later = [Frame(1.8 * cm, 2 * cm, colw, H - 4 * cm, id="c1b"),
             Frame(1.8 * cm + colw + gutter, 2 * cm, colw, H - 4 * cm, id="c2b")]

    def footer(c, d):
        c.saveState(); c.setFont("Vera", 8); c.drawCentredString(W / 2, 1.2 * cm, str(d.page)); c.restoreState()

    doc.addPageTemplates([PageTemplate("first", first, onPage=footer, autoNextPageTemplate="later"),
                          PageTemplate("later", later, onPage=footer)])
    rnd = random.Random(seed)
    story = [Paragraph(title, st["title"]), Paragraph("Anonymous Author, Example University", st["body"])]
    from reportlab.platypus import FrameBreak
    story.append(FrameBreak())
    heads = ["Abstract", "1 Background", "2 Method", "3 Evaluation", "4 Discussion", "5 Conclusion"]
    for h in heads:
        story.append(Paragraph(h, st["h2"] if h != "Abstract" else st["h3"]))
        for _ in range(rnd.randint(2, 3)):
            story.append(Paragraph(LOREM * rnd.randint(1, 2), st["body"]))
    doc.build(story)
    return {"headings": [title] + heads, "columns": 2, "lang": "en"}


def table_doc(path: Path, seed: int = 3, title: str = "Quarterly Accessibility Audit") -> dict:
    _fonts()
    st = _styles()
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm)
    rnd = random.Random(seed)
    header = ["Document type", "Checked", "Passed", "Failed"]
    rows = [[Paragraph(h, st["cellh"]) for h in header]]
    for t in ["Annual report", "Course syllabus", "Research paper", "Invoice template", "Brochure"]:
        c = rnd.randint(20, 90); p = rnd.randint(5, c)
        rows.append([Paragraph(t, st["cell"]), Paragraph(str(c), st["cell"]), Paragraph(str(p), st["cell"]),
                     Paragraph(str(c - p), st["cell"])])
    tbl = Table(rows, colWidths=[6 * cm, 3 * cm, 3 * cm, 3 * cm])
    tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.black),
                             ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDDDDD")),
                             ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story = [Paragraph(title, st["title"]), Paragraph("Summary", st["h2"]), Paragraph(LOREM, st["body"]),
             Paragraph("Table 1: Audit results by document type.", st["caption"]), tbl, Spacer(1, 12),
             Paragraph(LOREM, st["body"])]
    doc.build(story)
    return {"tables": 1, "table_shape": [6, 4], "headings": [title, "Summary"], "lang": "en"}


def german_doc(path: Path) -> dict:
    _fonts()
    st = _styles()
    doc = SimpleDocTemplate(str(path), pagesize=A4)
    doc.build([Paragraph("Leitfaden für barrierefreie Dokumente", st["title"]),
               Paragraph("Einleitung", st["h2"]), Paragraph(LOREM_DE * 3, st["body"]),
               Paragraph("Zusammenfassung", st["h2"]), Paragraph(LOREM_DE * 2, st["body"])])
    return {"lang": "de", "headings": ["Leitfaden für barrierefreie Dokumente", "Einleitung", "Zusammenfassung"]}


def nonembedded_fonts(path: Path) -> dict:
    meta = report_with_figure(path, seed=7, title="Report with Standard Fonts", base_font="Helvetica", logo=False)
    meta["problem"] = "non-embedded standard-14 fonts (PDF/UA 7.21.4.1; repaired with the Liberation substitutes, D30)"
    return meta


def rotated_and_form(path: Path) -> dict:
    """Two pages: page 1 rotated 90°, page 2 draws text inside a Form XObject."""
    _fonts()
    c = canvas.Canvas(str(path), pagesize=LETTER)
    c.setFont("VeraBd", 18); c.drawString(72, 700, "Rotated Page Heading")
    c.setFont("Vera", 11)
    y = 670
    for line in ["This page is displayed rotated by ninety degrees.", "The text is still horizontal in user space."]:
        c.drawString(72, y, line); y -= 16
    c.showPage()
    c.beginForm("boxed")
    c.setFont("Vera", 11); c.drawString(80, 600, "This sentence lives inside a Form XObject.")
    c.rect(72, 590, 300, 30)
    c.endForm()
    c.setFont("VeraBd", 16); c.drawString(72, 700, "Form XObject Page")
    c.setFont("Vera", 11); c.drawString(72, 670, "A paragraph drawn directly in the page content stream.")
    c.doForm("boxed")
    c.showPage(); c.save()
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[0].obj.Rotate = 90
        pdf.save(path)
    return {"rotation": 90, "form_xobject": True}


def scanned_from(src: Path, path: Path, dpi: int = 200, pages: int = 1) -> dict:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(src))
    imgs = []
    for i in range(min(pages, len(pdf))):
        imgs.append(pdf[i].render(scale=dpi / 72).to_pil().convert("L"))
    imgs[0].save(str(path), "PDF", resolution=dpi, save_all=True, append_images=imgs[1:])
    return {"scanned": True, "source": src.name, "dpi": dpi}


def tagged_partial(src: Path, path: Path, broken: bool = False) -> dict:
    """Hand-build a (partially) tagged PDF independent of the remediation writer.

    Each text-showing operator becomes a /P element; images become /Figure
    WITHOUT /Alt; everything else is left untagged.  No /Lang, no title.
    With ``broken=True`` the ParentTree is omitted and one MCID is dangling.
    """
    with pikepdf.open(src) as pdf:
        root_k = pikepdf.Array()
        stroot = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructTreeRoot))
        doc_el = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=pikepdf.Name.Document, P=stroot))
        stroot.K = doc_el
        kids = pikepdf.Array()
        nums = pikepdf.Array()
        for pi, page in enumerate(pdf.pages):
            ops = pikepdf.parse_content_stream(page)
            out = []
            mcid = 0
            parents = pikepdf.Array()
            for op in ops:
                name = str(op.operator) if hasattr(op, "operator") else ""
                if name in ("Tj", "TJ", "Do"):
                    role = pikepdf.Name.P if name != "Do" else pikepdf.Name.Figure
                    out.append(pikepdf.ContentStreamInstruction(
                        [role, pikepdf.Dictionary(MCID=mcid)], pikepdf.Operator("BDC")))
                    out.append(op)
                    out.append(pikepdf.ContentStreamInstruction([], pikepdf.Operator("EMC")))
                    el = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=role, P=doc_el,
                                                              Pg=page.obj, K=mcid))
                    kids.append(el); parents.append(el)
                    mcid += 1
                else:
                    out.append(op)
            page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(out))
            page.obj.StructParents = pi
            nums.append(pi); nums.append(pdf.make_indirect(parents))
        if broken and len(kids):
            kids[0].K = 999  # dangling MCID
        doc_el.K = kids
        if not broken:
            stroot.ParentTree = pdf.make_indirect(pikepdf.Dictionary(Nums=nums))
            stroot.ParentTreeNextKey = len(pdf.pages)
        pdf.Root.StructTreeRoot = stroot
        pdf.Root.MarkInfo = pikepdf.Dictionary(Marked=True)
        pdf.save(path)
    return {"tagged": True, "broken": broken, "source": src.name}


# ---------------------------------------------------------------------------
# Held-out evaluation documents (different texts and layout parameters)
# ---------------------------------------------------------------------------

EVAL_TEXT = (
    "Public institutions publish large numbers of documents every year. Many of these files are created "
    "from office software and lose their semantic information during export. Retrofitting accessibility "
    "after publication is costly when it relies on manual work in proprietary editors. "
)


def eval_memo(path: Path) -> dict:
    _fonts()
    st = _styles("Vera", 11)
    doc = SimpleDocTemplate(str(path), pagesize=LETTER, leftMargin=2.5 * cm, rightMargin=2.5 * cm)
    doc.build([Paragraph("Internal Memo on Document Publishing", st["title"]),
               Paragraph("Background", st["h2"]), Paragraph(EVAL_TEXT * 2, st["body"]),
               Paragraph("Required actions", st["h2"]),
               ListFlowable([ListItem(Paragraph(t, st["body"])) for t in (
                   "Review the templates used by each department.", "Train authors in structured writing.",
                   "Validate every published PDF automatically.")], bulletType="bullet", start="•", leftIndent=16,
                   bulletFontName="Vera"),
               Paragraph("Timeline", st["h2"]), Paragraph(EVAL_TEXT, st["body"])])
    return {"headings": ["Internal Memo on Document Publishing", "Background", "Required actions", "Timeline"],
            "lists": 1, "lang": "en"}


def eval_paper(path: Path) -> dict:
    _fonts()
    st = _styles("Vera", 9)
    W, H = LETTER
    doc = BaseDocTemplate(str(path), pagesize=LETTER)
    colw = (W - 2 * 54 - 18) / 2
    first = [Frame(54, H - 54 - 70, W - 108, 70, id="t"), Frame(54, 54, colw, H - 108 - 70, id="a"),
             Frame(54 + colw + 18, 54, colw, H - 108 - 70, id="b")]
    later = [Frame(54, 54, colw, H - 108, id="a2"), Frame(54 + colw + 18, 54, colw, H - 108, id="b2")]
    doc.addPageTemplates([PageTemplate("f", first, autoNextPageTemplate="l"), PageTemplate("l", later)])
    from reportlab.platypus import FrameBreak
    rows = [[Paragraph("Method", st["cellh"]), Paragraph("Accuracy", st["cellh"])],
            [Paragraph("Rules", st["cell"]), Paragraph("0.71", st["cell"])],
            [Paragraph("Hybrid", st["cell"]), Paragraph("0.83", st["cell"])]]
    tbl = Table(rows, colWidths=[colw * 0.6, colw * 0.35])
    tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    story = [Paragraph("Evaluating Structure Recovery in Scholarly PDFs", st["title"]), FrameBreak(),
             Paragraph("1 Introduction", st["h2"]), Paragraph(EVAL_TEXT * 2, st["body"]),
             Paragraph("2 Data", st["h2"]), Paragraph(EVAL_TEXT, st["body"]),
             _img(chart_png(11, "line", (400, 260)), colw * 0.95),
             Paragraph("Fig. 2: Accuracy over training iterations.", st["caption"]),
             Paragraph("3 Results", st["h2"]), Paragraph(EVAL_TEXT, st["body"]),
             Paragraph("Table 2: Accuracy per method.", st["caption"]), tbl,
             Paragraph(EVAL_TEXT * 2, st["body"]), Paragraph("4 Conclusion", st["h2"]),
             Paragraph(EVAL_TEXT * 2, st["body"])]
    doc.build(story)
    return {"headings": ["Evaluating Structure Recovery in Scholarly PDFs", "1 Introduction", "2 Data",
                         "3 Results", "4 Conclusion"], "columns": 2, "figures": 1, "tables": 1, "lang": "en"}


def generate_all(out_root: Path) -> dict[str, dict]:
    pilot = out_root / "pilot"
    ev = out_root / "eval"
    pilot.mkdir(parents=True, exist_ok=True)
    ev.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict] = {}

    def add(split: str, name: str, meta: dict) -> None:
        meta = dict(meta)
        meta["split"] = split
        manifest[f"{split}/{name}"] = meta

    add("pilot", "report_figure.pdf", report_with_figure(pilot / "report_figure.pdf"))
    add("pilot", "two_column.pdf", two_column(pilot / "two_column.pdf"))
    add("pilot", "table.pdf", table_doc(pilot / "table.pdf"))
    add("pilot", "german.pdf", german_doc(pilot / "german.pdf"))
    add("pilot", "nonembedded_fonts.pdf", nonembedded_fonts(pilot / "nonembedded_fonts.pdf"))
    add("pilot", "rotated_form.pdf", rotated_and_form(pilot / "rotated_form.pdf"))
    add("pilot", "scanned.pdf", scanned_from(pilot / "table.pdf", pilot / "scanned.pdf"))
    add("pilot", "tagged_partial.pdf", tagged_partial(pilot / "report_figure.pdf", pilot / "tagged_partial.pdf"))
    add("pilot", "tagged_broken.pdf", tagged_partial(pilot / "two_column.pdf", pilot / "tagged_broken.pdf", broken=True))
    add("eval", "memo.pdf", eval_memo(ev / "memo.pdf"))
    add("eval", "paper.pdf", eval_paper(ev / "paper.pdf"))
    add("eval", "scanned_memo.pdf", scanned_from(ev / "memo.pdf", ev / "scanned_memo.pdf", dpi=300))
    add("eval", "tagged_memo.pdf", tagged_partial(ev / "memo.pdf", ev / "tagged_memo.pdf"))
    (out_root / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return manifest


if __name__ == "__main__":  # pragma: no cover
    import sys
    print(json.dumps(generate_all(Path(sys.argv[1] if len(sys.argv) > 1 else "fixtures")), indent=2))
