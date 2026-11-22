"""D65/D66: LLM title only where no usable title exists (file name, section label, short series name), accepted only
if grounded in the page text."""

from __future__ import annotations

from types import SimpleNamespace

from pdfa11y.adapters.ai import title as T
from pdfa11y.ir.models import BBox, DocumentIR, Line, PageIR, SourceInfo

PAGE = ("74 Baird\nmedical and literary culture of the eighteenth century. Arabian incense is made of\n"
        "resin mixed with myrrh and oud, and Arabian remedies were sold in London apothecaries.")


def _ir(source: str = "filename", title: str = "0103") -> DocumentIR:
    ir = DocumentIR(ir_id="t", source=SourceInfo(filename="0103.pdf", sha256="0" * 64, size_bytes=1, pdf_version="1.7",
                                                 page_count=1))
    page = PageIR(index=0, width=612, height=792, mediabox=(0, 0, 612, 792))
    for k, t in enumerate(PAGE.split("\n")):
        page.lines.append(Line(id=f"l{k}", page=0, span_ids=[], text=t, font_size=10.0,
                               bbox=BBox(x0=50, y0=700 - 12 * k, x1=500, y1=710 - 12 * k)))
    ir.pages.append(page)
    ir.metadata.title, ir.metadata.title_source = title, source
    return ir


class _GW:
    def __init__(self, title, conf=0.9, keep=False):
        self.ledger, self.title, self.conf, self.keep, self.reqs = [], title, conf, keep, []

    def call(self, role, req, cls, stage):
        self.ledger.append({"status": "ok", "provider": "fake", "model": "m", "usage": {}})
        self.reqs.append(req)
        out = (T.RefineOut(title=self.title, confidence=self.conf, keep=self.keep) if cls is T.RefineOut
               else T.TitleOut(title=self.title, confidence=self.conf))
        return out, SimpleNamespace(provider="fake", model="m")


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
    ir = _ir(source="heading:e3", title="Arabian Medicine in London")
    res = _run(ir, _GW("Arabian Incense"))
    assert ir.metadata.title == "Arabian Medicine in London" and res.counts["requested"] == 0
    ir = _ir(source="docinfo", title="Contents")  # the author's metadata title is never replaced
    res = _run(ir, _GW("Arabian Incense"))
    assert ir.metadata.title == "Contents" and res.counts["requested"] == 0


def test_section_label_is_replaced_like_a_file_name():
    """D66: "12 Conclusion" or "Contents" names no topic."""
    ir = _ir(source="heading:e6", title="12 Conclusion")
    gw = _GW("Arabian Incense and Remedies in London")
    res = _run(ir, gw)
    assert ir.metadata.title == "Arabian Incense and Remedies in London" and res.counts["set"] == 1
    assert gw.reqs[0].prompt_version == T.GENERIC_VERSION and "12 Conclusion" in gw.reqs[0].user_text


def test_short_series_name_is_refined_or_kept():
    """D66: a short display-type title may be only a series name; the model keeps it or adds the subject."""
    ir = _ir(source="layout:cover-display-text", title="Arabian Remedies")
    gw = _GW("Arabian Remedies", keep=True)
    res = _run(ir, gw)
    assert ir.metadata.title == "Arabian Remedies" and res.counts["kept"] == 1
    assert gw.reqs[0].prompt_version == T.REFINE_VERSION and "Arabian Remedies" in gw.reqs[0].user_text
    ir = _ir(source="layout:cover-display-text", title="Baird")
    res = _run(ir, _GW("Baird: Arabian Incense and Remedies in London"))
    assert ir.metadata.title.startswith("Baird: Arabian") and ir.metadata.title_source == "genai:llm"
    ir = _ir(source="layout:cover-display-text", title="Medical and literary culture of the century")
    res = _run(ir, _GW("Something else"))  # longer display titles are not sent
    assert res.counts["requested"] == 0


def test_generic_title_and_clean_title():
    from pdfa11y.adapters.enrich.rule_semantics import clean_title, generic_title
    for t in ("T", "Contents", "Tableofcontents", "12 Conclusion", "Chapter 2", "Part IV", "Inhalt", "Notes 137"):
        assert generic_title(t), t
    for t in ("The Lost Homeland", "4. Entropy", "AMTLICHE BEKANNTMACHUNGEN", "7 Variants of sj Observer Models"):
        assert not generic_title(t), t
    assert clean_title("From Cradle to Grave �") == "From Cradle to Grave"


def test_device_identifiers_are_placeholder_titles():
    """D71: a copier/scanner writes an identifier as the title (Mietvertrag.pdf: "S25C-0i25052715100")."""
    from pdfa11y.adapters.enrich.rule_semantics import DEVICE_TITLE
    for t in ("S25C-0i25052715100", "SCAN_20250527_1015", "IMG_4711", "DOC000123"):
        assert DEVICE_TITLE.match(t), t
    for t in ("Mietvertrag", "ISO 9001:2015", "Bericht 2025", "DIN EN ISO 14289-1", "AMTLICHE BEKANNTMACHUNGEN"):
        assert not DEVICE_TITLE.match(t), t
