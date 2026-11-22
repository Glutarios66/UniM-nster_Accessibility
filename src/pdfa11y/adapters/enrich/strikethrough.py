"""D74: struck-out text is marked as such (WCAG 1.3.1: information conveyed by presentation).

Forms and contracts strike clauses that do not apply (Mietvertrag.pdf pp. 4, 12, 16-19, 29). The text is still on the
page, so OCR and text extraction keep it, and a screen reader would read a struck clause like a valid one. This stage
finds strike lines in the rendered page and wraps every run of struck words of a text block in a ``Span`` with

* the standard layout attribute ``/TextDecorationType /LineThrough`` (ISO 32000-1 14.8.5.4.3), and
* an ``/ActualText`` that names the strike ("Gestrichen: ... (Ende gestrichen)", language of the document), because
  the attribute alone is not known to be announced by screen readers (not evaluated). ``announce: false`` keeps
  only the attribute.

Detection (deterministic, the page as rendered, works for scans and born-digital pages alike): in the middle band of a
text line (30-75 % of its height from the top: the x-height, below ascenders and above underlines) one pixel row has a
dark run (pixel < ``dark_level``, gaps up to ``max_gap_pt``) at least ``min_run_lines`` line heights long. Letters of
unstruck text are separated by light gaps, so their runs stay short (measured on Mietvertrag.pdf at 150 dpi: unstruck
lines up to 6 line heights, struck lines 10 and more). Rows within a tenth of the line height of that row then give the
struck segments (runs of at least ``min_segment_lines`` line heights); a word counts as struck if segments cover
``min_word_cover`` of its width, so a line struck only up to a sentence end keeps its other words. A segment must
bridge the gap between two words (the letters of one long bold word can join into a long run; a single struck word is
therefore not detected). A line whose top or bottom edge is dark (white text on a coloured bar) is not checked.
"""

from __future__ import annotations

import bisect
import re
from collections import defaultdict
from typing import Optional

from pdfa11y.adapters.enrich.word_spaces import _subtree_seqs, spaced_text
from pdfa11y.ir.models import BBox, DocumentIR, Element, Provenance, Role, TextSpan
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

TEXT_BLOCKS = {Role.P, Role.H1, Role.H2, Role.H3, Role.H4, Role.H5, Role.H6, Role.LBL, Role.LBODY, Role.CAPTION,
               Role.TD, Role.TH, Role.QUOTE, Role.TOCI, Role.NOTE, Role.LI}
ANNOUNCE = {"de": ("Gestrichen: ", " (Ende gestrichen)"), "en": ("Struck out: ", " (end of struck-out text)")}


class StrikethroughParams(AdapterParams):
    dpi: float = 150.0
    dark_level: int = 140            # grey value below which a pixel is ink
    max_gap_pt: float = 1.5          # breaks in a strike line (scan noise) that still count as one run
    band: tuple[float, float] = (0.3, 0.75)  # rows checked, as share of the line height from the top
    min_run_lines: float = 8.0       # longest run in one row, in line heights, for a line to be struck
    min_segment_lines: float = 3.0   # runs near the strike row that count as struck segments
    min_word_cover: float = 0.6
    min_word_gap_pt: float = 1.0     # a struck segment must bridge a gap of at least this width between two words
    max_edge_dark: float = 0.2       # dark share of the top/bottom 15 % rows above which the line is on a filled bar
    min_line_px: int = 5
    announce: bool = True


_RUN_CACHE: dict[int, re.Pattern] = {}


def _run_re(gap_px: int) -> re.Pattern:
    if gap_px not in _RUN_CACHE:
        _RUN_CACHE[gap_px] = re.compile(rb"1(?:0{0,%d}1)*" % gap_px)
    return _RUN_CACHE[gap_px]


_INK: dict[int, bytes] = {}


def ink_table(level: int) -> bytes:
    if level not in _INK:
        _INK[level] = bytes(ord("1") if v < level else ord("0") for v in range(256))
    return _INK[level]


def strike_segments(data: bytes, width: int, height: int, box: tuple[int, int, int, int],
                    params: StrikethroughParams, scale: float) -> list[tuple[int, int]]:
    """Struck x-ranges (pixels) of one text line. ``data`` is the page as b'0'/b'1' per pixel (1 = ink), row-major."""
    x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(width, box[2]), min(height, box[3])
    h = y1 - y0
    if h < params.min_line_px or x1 - x0 < params.min_run_lines * h:
        return []
    edge = max(1, int(0.15 * h))
    edge_rows = list(range(y0, y0 + edge)) + list(range(y1 - edge, y1))
    dark = sum(data[r * width + x0: r * width + x1].count(49) for r in edge_rows)
    if dark > params.max_edge_dark * len(edge_rows) * (x1 - x0):
        return []
    # gaps of at most a tenth of the line height: in small text (4 pt) the word spaces are narrower than 1.5 pt
    run = _run_re(max(1, min(round(params.max_gap_pt * scale), round(0.1 * h))))
    rows: dict[int, list[tuple[int, int]]] = {}
    best, best_r = 0, -1
    for r in range(y0 + int(params.band[0] * h), y0 + int(params.band[1] * h) + 1):
        runs = [(m.start(), m.end()) for m in run.finditer(data[r * width + x0: r * width + x1])]
        rows[r] = runs
        for a, b in runs:
            if b - a > best:
                best, best_r = b - a, r
    if best < params.min_run_lines * h:
        return []
    near = max(2, round(0.1 * h))
    segs = sorted((x0 + a, x0 + b) for r, runs in rows.items() if abs(r - best_r) <= near
                  for a, b in runs if b - a >= params.min_segment_lines * h)
    merged: list[list[int]] = []
    for a, b in segs:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def covered(seg: list[tuple[int, int]], a: float, b: float) -> float:
    if b <= a:
        return 0.0
    return sum(max(0.0, min(e, b) - max(s, a)) for s, e in seg) / (b - a)


class Strikethrough(StageAdapter):
    name = "strikethrough"
    stage = Stage.ENRICH
    version = "1.0"
    description = ("Struck-out text (strike lines in the rendered page) is wrapped in a Span with "
                   "TextDecorationType LineThrough and an ActualText that names the strike (D74).")
    deterministic = True
    Params = StrikethroughParams

    def struck_spans(self, ir: DocumentIR, ctx, params: StrikethroughParams, counts: dict) -> set[str]:
        import pypdfium2 as pdfium
        struck: set[str] = set()
        scale = params.dpi / 72.0
        ink = ink_table(params.dark_level)
        doc = pdfium.PdfDocument(str(ctx.working_pdf))
        try:
            for page in ir.pages:
                if not page.lines or page.layout_rotation:
                    continue  # rotated layouts: line boxes are not in the rendered orientation (not handled)
                spans = {s.id: s for s in page.spans}
                img = doc[page.index].render(scale=scale).to_pil().convert("L")
                data = img.tobytes().translate(ink)
                sx, sy = img.width / page.width, img.height / page.height
                found = 0
                for ln in page.lines:
                    b = ln.bbox
                    box = (int(b.x0 * sx), int((page.height - b.y1) * sy), int(b.x1 * sx) + 1,
                           int((page.height - b.y0) * sy) + 1)
                    seg = strike_segments(data, img.width, img.height, box, params, scale)
                    # a strike line runs through the space between two words; the letters of one long (bold) word
                    # can also join into a long run, so a segment counts only if it bridges a word gap
                    words = sorted((s for s in (spans.get(i) for i in ln.span_ids) if s is not None and s.text.strip()),
                                   key=lambda s: s.bbox.x0)
                    gaps = [(a.bbox.x1 * sx, b.bbox.x0 * sx) for a, b in zip(words, words[1:])
                            if b.bbox.x0 - a.bbox.x1 >= params.min_word_gap_pt]
                    seg = [(a, b) for a, b in seg if any(a <= g0 and b >= g1 for g0, g1 in gaps)]
                    if not seg:
                        continue
                    counts["lines_with_strike"] += 1
                    for sid in ln.span_ids:
                        s = spans.get(sid)
                        if s is not None and s.text.strip() and \
                                covered(seg, s.bbox.x0 * sx, s.bbox.x1 * sx) >= params.min_word_cover:
                            struck.add(sid)
                            found += 1
                if found:
                    counts["pages_with_strike"] += 1
                    counts["struck_words"] += found
        finally:
            doc.close()
        return struck

    def run(self, ir: Optional[DocumentIR], ctx, params: StrikethroughParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        counts: dict[str, int] = defaultdict(int)
        struck = self.struck_spans(ir, ctx, params, counts)
        if not struck:
            return StageResult(ir=ir, status=StageStatus.SKIPPED, counts=dict(counts), summary="no struck-out text")
        spans = ir.span_index()
        lang = (ir.metadata.lang or "en").split("-")[0].lower()
        start, end = ANNOUNCE.get(lang, ANNOUNCE["en"])
        prov = Provenance(stage="enrich", adapter=self.name, adapter_version=self.version,
                          method="raster:strike-line-in-x-height-band")
        n = 0
        for e in list(ir.elements.values()):
            if e.role not in TEXT_BLOCKS:
                continue
            refs = sorted((r for r in e.content if r.kind == "span" and r.ref_id in spans), key=lambda r: r.seq)
            if not any(r.ref_id in struck for r in refs):
                continue
            kid_seqs = _subtree_seqs(ir, e)
            runs: list[list] = []
            for r in refs:
                if r.ref_id not in struck:
                    runs.append([])
                    continue
                if runs and runs[-1] and bisect.bisect_left(kid_seqs, r.seq) == \
                        bisect.bisect_left(kid_seqs, runs[-1][-1].seq):
                    runs[-1].append(r)
                else:
                    runs.append([r])
            made = 0
            for run in (r for r in runs if r):
                own: list[TextSpan] = [spans[r.ref_id] for r in run]
                text = spaced_text(own).strip()
                if not text:
                    continue
                sp = Element(id=f"strike{n}", role=Role.SPAN, parent_id=e.id, content=list(run),
                             pages=sorted({s.page for s in own}), bbox=BBox.union_all([s.bbox for s in own]),
                             text=text, source_adapter=self.name, provenance=[prov],
                             attributes={"TextDecorationType": "LineThrough"})
                # a label ("3.") is read with its item; the item body carries the announcement
                if params.announce and e.role != Role.LBL:
                    sp.actual_text = f"{start}{text}{end}"
                ir.elements[sp.id] = sp
                ids = {r.ref_id for r in run}
                e.content = [r for r in e.content if not (r.kind == "span" and r.ref_id in ids)]
                e.children.append(sp.id)
                n += 1
                made += 1
            if made:
                def first(cid: str) -> float:
                    c = ir.elements.get(cid)
                    if c is None:
                        return float("inf")
                    seqs = [r.seq for r in c.content] + _subtree_seqs(ir, c)
                    return min(seqs) if seqs else float("inf")
                e.children.sort(key=first)
                counts["blocks"] += 1
        counts["spans"] = n
        ir.add_decision(stage="enrich", rule="strikethrough.marked", outcome="set",
                        reason=f"{counts['struck_words']} struck words on {counts['pages_with_strike']} pages: {n} Span "
                               f"with TextDecorationType LineThrough" + (" and ActualText" if params.announce else ""),
                        features={"pages": sorted({p for e in ir.elements.values()
                                                   if e.source_adapter == self.name for p in e.pages})[:50]})
        c = dict(counts)
        return StageResult(ir=ir, status=StageStatus.OK, counts=c,
                           summary=", ".join(f"{k}={v}" for k, v in sorted(c.items())))
