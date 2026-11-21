"""D57: a running header or footer gives the title when nothing better exists (before the file-name fallback)."""

from __future__ import annotations

from pdfa11y.adapters.enrich.rule_semantics import running_title
from pdfa11y.ir.models import ArtifactInfo, BBox, ContentRef, DocumentIR, Element, PageIR, Role, SourceInfo, TextSpan


def _ir(lines_per_page: list[list[str]], subtype: str = "Footer") -> DocumentIR:
    """Each page gets one Pagination artifact per string; words are separate runs with a word gap."""
    src = SourceInfo(filename="0103.pdf", sha256="0" * 64, size_bytes=1, pdf_version="1.5", page_count=len(lines_per_page))
    ir = DocumentIR(ir_id="t", source=src)
    n = 0
    for p, lines in enumerate(lines_per_page):
        page = PageIR(index=p, width=612, height=792, mediabox=(0, 0, 612, 792))
        ir.pages.append(page)
        for li, line in enumerate(lines):
            refs, x = [], 20.0
            for k, word in enumerate(line.split()):
                w = 5.0 * len(word)
                s = TextSpan(id=f"s{n}", page=p, op_index=10 * li + k, char_start=0, char_end=len(word), text=word,
                             bbox=BBox(x0=x, y0=30, x1=x + w, y1=40), font_size=10)
                page.spans.append(s)
                refs.append(ContentRef(kind="span", ref_id=s.id, page=p))
                x += w + 3.0
                n += 1
            eid = f"a{p}_{li}"
            ir.elements[eid] = Element(id=eid, role=Role.ARTIFACT, content=refs,
                                       artifact=ArtifactInfo(type="Pagination", subtype=subtype))
    return ir


def test_footer_text_without_page_number_becomes_title():
    ir = _ir([["18 Study on Plastics Use and Waste Management in the Food Service Industry"]])
    assert running_title(ir) == "Study on Plastics Use and Waste Management in the Food Service Industry"


def test_needs_half_of_the_pages_and_ignores_varying_numbers():
    title = "Annual Report on Regional Water Quality"
    assert running_title(_ir([[f"{title} {i}"] for i in range(1, 5)])) == title
    assert running_title(_ir([[title], [], [], []])) is None  # one page of four


def test_rejects_short_noise_and_labels():
    for text in ("Seite 3 von 10", "Universität Münster", "© 2024 Example Corporation All rights reserved",
                 "www.example.org/reports/annual-report", "Chapter 3 Methods and Materials", "12 / 2024 / 34 / 56"):
        assert running_title(_ir([[text]])) is None, text


def test_only_pagination_artifacts_count():
    ir = _ir([["A Study of Reading Order in Tagged Documents"]])
    next(iter(ir.elements.values())).artifact = ArtifactInfo(type="Layout")
    assert running_title(ir) is None
