"""D65: LLM title only where the file name would be the title, accepted only if grounded in the page text."""

from __future__ import annotations

from types import SimpleNamespace

from pdfa11y.adapters.ai import title as T
from pdfa11y.ir.models import BBox, DocumentIR, Line, PageIR, SourceInfo

PAGE = ("74 Baird\nmedical and literary culture of the eighteenth century. Arabian incense is made of\n"
        "resin mixed with myrrh and oud, and Arabian remedies were sold in London apothecaries.")


def _ir(source: str = "filename") -> DocumentIR:
    ir = DocumentIR(ir_id="t", source=SourceInfo(filename="0103.pdf", sha256="0" * 64, size_bytes=1, pdf_version="1.7",
                                                 page_count=1))
    page = PageIR(index=0, width=612, height=792, mediabox=(0, 0, 612, 792))
    for k, t in enumerate(PAGE.split("\n")):
        page.lines.append(Line(id=f"l{k}", page=0, span_ids=[], text=t, font_size=10.0,
                               bbox=BBox(x0=50, y0=700 - 12 * k, x1=500, y1=710 - 12 * k)))
    ir.pages.append(page)
    ir.metadata.title, ir.metadata.title_source = "0103", source
    return ir


class _GW:
    def __init__(self, title, conf=0.9):
        self.ledger, self.out = [], T.TitleOut(title=title, confidence=conf)

    def call(self, role, req, cls, stage):
        self.ledger.append({"status": "ok", "provider": "fake", "model": "m", "usage": {}})
        return self.out, SimpleNamespace(provider="fake", model="m")


def _run(ir, gw):
    return T.GenAITitle().run(ir, SimpleNamespace(ai=gw, settings=SimpleNamespace(allow_external_ai=True)),
                              T.TitleParams())


def test_grounding_counts_page_words_and_stems():
    assert T.grounding("Arabian Remedies and Incense in London", PAGE) == 1.0
    assert T.grounding("Ottoman Coffee Trade in Venice", PAGE) == 0.0


def test_grounded_title_replaces_the_file_name():
    ir = _ir()
    res = _run(ir, _GW("Arabian Incense and Remedies in Eighteenth-Century London"))
    assert ir.metadata.title.startswith("Arabian Incense") and ir.metadata.title_source == "genai:llm"
    assert res.counts["set"] == 1


def test_invented_title_is_rejected_and_other_sources_are_left_alone():
    ir = _ir()
    _run(ir, _GW("Ottoman Coffee Trade in Venice"))
    assert ir.metadata.title == "0103" and ir.metadata.title_source == "filename"
    ir = _ir(source="heading:e3")
    res = _run(ir, _GW("Arabian Incense"))
    assert ir.metadata.title == "0103" and res.counts["requested"] == 0
