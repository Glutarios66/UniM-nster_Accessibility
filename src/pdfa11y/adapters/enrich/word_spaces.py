from __future__ import annotations

import unicodedata
from typing import Optional

from pdfa11y.ir.models import DocumentIR, Provenance, Role, TextSpan
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

TEXT_BLOCKS = {Role.P, Role.H1, Role.H2, Role.H3, Role.H4, Role.H5, Role.H6, Role.LBL, Role.LBODY, Role.CAPTION,
               Role.TD, Role.TH, Role.QUOTE, Role.TOCI, Role.NOTE}
NBSP = chr(0xA0)
SPACES = (" ", NBSP)


class WordSpaceParams(AdapterParams):
    min_gap_em: float = 0.12
    max_gap_em: float = 3.0
    max_chars: int = 5000
    segments: bool = True


def _size(s: TextSpan) -> float:
    return max(s.font_size, 1.0)


def _same_line(s: TextSpan, t: TextSpan) -> bool:
    return s.page == t.page and abs(t.bbox.cy - s.bbox.cy) <= 0.5 * _size(s)


def _gap_width(s: TextSpan, t: TextSpan) -> float:
    return t.bbox.x0 - s.bbox.x1


def _real_space(s: TextSpan, t: TextSpan) -> bool:
    if s.space_char_after is None and t.space_char_before is None:
        char = s.space_after
    else:
        char = bool(s.space_char_after) or bool(t.space_char_before)
    return char or s.text.endswith(SPACES) or t.text.startswith(SPACES)


def letter_spaced(spans: list[TextSpan], min_gap_em: float = 0.12) -> set[int]:
    """Indices i whose gap to i+1 is letter spacing: inside a run of at least three single characters on one line,
    each set apart ("S P E R R")."""
    out: set[int] = set()
    i = 0
    while i < len(spans):
        j = i
        while (j + 1 < len(spans) and len(spans[j].text.strip()) == 1 and len(spans[j + 1].text.strip()) == 1
               and _same_line(spans[j], spans[j + 1]) and _gap_width(spans[j], spans[j + 1]) > min_gap_em * _size(spans[j])):
            j += 1
        if j - i >= 2:
            out.update(range(i, j))
        i = j + 1
    return out


def unsuitable(spans: list[TextSpan], max_gap_em: float = 3.0) -> Optional[str]:
    """Why the runs (content order) cannot get a spaced ActualText, or None."""
    for s, t in zip(spans, spans[1:]):
        one_char = len(s.text.strip()) == 1 and len(t.text.strip()) == 1
        x_overlap = min(s.bbox.x1, t.bbox.x1) - max(s.bbox.x0, t.bbox.x0)
        if (one_char and s.page == t.page and not _same_line(s, t)
                and x_overlap >= 0.5 * min(s.bbox.x1 - s.bbox.x0, t.bbox.x1 - t.bbox.x0)
                and abs(t.bbox.cy - s.bbox.cy) <= 1.5 * max(_size(s), _size(t))):
            return "vertical"
        if _same_line(s, t):
            if t.bbox.x0 < s.bbox.x0:
                return "order"
            if _gap_width(s, t) > max_gap_em * _size(s):
                return "wide_gap"
        elif s.page == t.page:
            # a line change goes >= 0.8 em down or up into a column to the right; anything else is out of order
            drop = s.bbox.cy - t.bbox.cy
            if drop < 0.8 * _size(s) and not t.bbox.x0 > s.bbox.x1 + _size(s):
                return "order"
    return None


def _pua(spans: list[TextSpan]) -> bool:
    return any(unicodedata.category(ch) == "Co" for s in spans for ch in s.text)


def _unmapped(spans: list[TextSpan]) -> bool:
    """Glyphs without a Unicode value ("(cid:41)" placeholders): their text is not known."""
    return any(not s.unicode_ok or "(cid:" in s.text for s in spans)


def _stream_order(spans: list[TextSpan]) -> bool:
    """The reading sequence follows the content stream (only then does the ActualText read like the glyphs)."""
    keys = [(s.page, s.op_index, s.char_start) for s in spans]
    return keys == sorted(keys)


def _overprinted(spans: list[TextSpan]) -> bool:
    """The same text drawn twice at (nearly) the same place (an outline or shadow effect)."""
    for i, s in enumerate(spans):
        for t in spans[i + 1:i + 40]:
            if s.text == t.text and s.page == t.page and s.bbox.intersection_area(t.bbox) >= 0.8 * max(s.bbox.area, 1e-6):
                return True
    return False


def missing_space_gaps(spans: list[TextSpan], min_gap_em: float = 0.12) -> int:
    """Gaps between consecutive runs of one line that are wider than ``min_gap_em`` with no whitespace character
    (letter spacing and line ends are not counted)."""
    ls = letter_spaced(spans, min_gap_em)
    return sum(1 for i, (s, t) in enumerate(zip(spans, spans[1:]))
               if i not in ls and not _real_space(s, t) and _same_line(s, t)
               and _gap_width(s, t) > min_gap_em * _size(s))


def spaced_text(spans: list[TextSpan], min_gap_em: float = 0.12) -> str:
    """Glyph text in content order with a space at a real space, a line or page change, or a gap wider than
    ``min_gap_em`` (not inside letter-spaced runs)."""
    ls = letter_spaced(spans, min_gap_em)
    out: list[str] = []
    for i, s in enumerate(spans):
        out.append(s.text)
        if i + 1 >= len(spans) or i in ls:
            continue
        t = spans[i + 1]
        if (_real_space(s, t) or not _same_line(s, t) or _gap_width(s, t) > min_gap_em * _size(s)) \
                and not s.text.endswith(SPACES) and not t.text.startswith(SPACES):
            out.append(" ")
    return "".join(out)


def _subtree_seqs(ir: DocumentIR, e) -> list[int]:
    out: list[int] = []
    stack = list(e.children)
    while stack:
        c = ir.elements.get(stack.pop())
        if c is None:
            continue
        out.extend(r.seq for r in c.content)
        stack.extend(c.children)
    return sorted(out)


def _bare(text: str) -> str:
    return "".join(ch for ch in text if not ch.isspace())


class WordSpaces(StageAdapter):
    name = "word_spaces"
    stage = Stage.ENRICH
    version = "1.6"
    description = ("ActualText with word spaces for text blocks whose word gaps exist only as positioning "
                   "(no space character in the content); only when it is the glyph text plus spaces.")
    Params = WordSpaceParams

    def _wrap_segments(self, ir: DocumentIR, e, refs, spans, params: WordSpaceParams, counts: dict) -> int:
        import bisect
        from pdfa11y.ir.models import BBox, Element
        if e.role == Role.LBODY:
            parent = ir.elements.get(e.parent_id) if e.parent_id else None
            if parent is None or any(ir.elements[c].role not in (Role.LBL, Role.LBODY)
                                     for c in parent.children if c in ir.elements):
                return 0
        kid_seqs = _subtree_seqs(ir, e)
        segs: list[list] = []
        hi = None
        behind = False
        for r in refs:
            cur = spans[r.ref_id]
            key = (cur.page, cur.op_index, cur.char_start)
            is_behind = hi is not None and key < hi
            same_kid = bool(segs) and bisect.bisect_left(kid_seqs, r.seq) == bisect.bisect_left(kid_seqs,
                                                                                                segs[-1][-1].seq)
            prev = spans[segs[-1][-1].ref_id] if segs else None
            forward = prev is not None and key > (prev.page, prev.op_index, prev.char_start)
            if segs and same_kid and forward and is_behind == behind:
                segs[-1].append(r)
            else:
                segs.append([r])
                behind = is_behind
            if not is_behind:
                hi = key
        made = 0
        for seg in segs:
            own = [spans[r.ref_id] for r in seg if not spans[r.ref_id].invisible]
            if len(own) < 2 or len(own) != len(seg):
                continue
            gaps = missing_space_gaps(own, params.min_gap_em)
            if not gaps:
                continue
            if (_pua(own) or _unmapped(own) or _overprinted(own) or not _stream_order(own)
                    or unsuitable(own, params.max_gap_em)):
                continue
            text = spaced_text(own, params.min_gap_em)
            if len(text) > params.max_chars or _bare(text) != _bare("".join(x.text for x in own)):
                continue
            n = sum(1 for k in ir.elements if k.startswith("ws"))
            sp = Element(id=f"ws{n}", role=Role.SPAN, parent_id=e.id, content=list(seg),
                         pages=sorted({x.page for x in own}), bbox=BBox.union_all([x.bbox for x in own]), text=text,
                         actual_text=text, source_adapter=self.name,
                         provenance=[Provenance(stage="enrich", adapter=self.name, adapter_version=self.version,
                                                method="rule:word-gap-actualtext-segment")])
            ir.elements[sp.id] = sp
            ids = {r.ref_id for r in seg}
            e.content = [r for r in e.content if not (r.kind == "span" and r.ref_id in ids)]
            e.children.append(sp.id)
            made += 1
            counts["segment_spans"] += 1
            counts["gaps_repaired"] += gaps
        if made:
            def first(cid: str) -> float:
                c = ir.elements.get(cid)
                if c is None:
                    return float("inf")
                seqs = [r.seq for r in c.content] + _subtree_seqs(ir, c)
                return min(seqs) if seqs else float("inf")
            e.children.sort(key=first)
        return made

    def run(self, ir: Optional[DocumentIR], ctx, params: WordSpaceParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        spans = ir.span_index()
        counts = {"elements_checked": 0, "actual_text_set": 0, "gaps_repaired": 0, "skipped_children": 0,
                  "skipped_long": 0, "skipped_order": 0, "skipped_wide_gap": 0, "skipped_vertical": 0,
                  "skipped_mismatch": 0, "skipped_nested": 0, "skipped_pua": 0, "skipped_overprint": 0,
                  "skipped_unmapped": 0, "segment_spans": 0, "order_split_blocks": 0}
        for e in list(ir.elements.values()):
            if e.role not in TEXT_BLOCKS or e.actual_text or e.alt:
                continue
            # the order in which the writer emits the element's marked content (reading sequence)
            refs = sorted((r for r in e.content if r.kind == "span" and r.ref_id in spans), key=lambda r: r.seq)
            kids = [ir.elements[c] for c in e.children if c in ir.elements]
            note_with_label = (e.role == Role.NOTE and kids and all(k.role == Role.LBL and not k.children for k in kids))
            if note_with_label:
                refs = sorted(refs + [r for k in kids for r in k.content if r.kind == "span" and r.ref_id in spans],
                              key=lambda r: r.seq)
            own = [spans[r.ref_id] for r in refs if not spans[r.ref_id].invisible]
            if len(own) < 2:
                continue
            counts["elements_checked"] += 1
            gaps = missing_space_gaps(own, params.min_gap_em)
            if not gaps:
                continue
            if e.children and not note_with_label:
                done = self._wrap_segments(ir, e, refs, spans, params, counts) if params.segments else 0
                if not done:
                    counts["skipped_children"] += 1
                continue
            parent = ir.elements.get(e.parent_id) if e.parent_id else None
            if e.role == Role.LBODY and parent is not None and any(
                    ir.elements[c].role not in (Role.LBL, Role.LBODY) for c in parent.children if c in ir.elements):
                counts["skipped_nested"] += 1
                continue
            why = ("pua" if _pua(own) else "unmapped" if _unmapped(own) else "overprint" if _overprinted(own)
                   else "order" if not _stream_order(own) else None) or unsuitable(own, params.max_gap_em)
            if why == "order" and params.segments and not note_with_label:
                if self._wrap_segments(ir, e, refs, spans, params, counts):
                    counts["order_split_blocks"] += 1
                    continue
            if why:
                counts[f"skipped_{why}"] += 1
                continue
            text = spaced_text(own, params.min_gap_em)
            if len(text) > params.max_chars:
                counts["skipped_long"] += 1
                continue
            if _bare(text) != _bare("".join(s.text for s in own)):
                counts["skipped_mismatch"] += 1
                continue
            e.actual_text = text
            e.provenance.append(Provenance(stage="enrich", adapter=self.name, adapter_version=self.version,
                                           method="rule:word-gap-actualtext"))
            counts["actual_text_set"] += 1
            counts["gaps_repaired"] += gaps
        if counts["segment_spans"]:
            ir.add_decision(stage="enrich", rule="word_spaces.segment_spans", outcome="set",
                            reason=f"{counts['segment_spans']} runs of glyphs between child elements (links, formulas) "
                                   "got a Span with an ActualText (glyph text plus spaces), D69")
        if counts["actual_text_set"]:
            ir.add_decision(stage="enrich", rule="word_spaces.actual_text", outcome="set",
                            reason=f"{counts['actual_text_set']} text blocks with {counts['gaps_repaired']} word gaps "
                                   "that have no space character got an ActualText (glyph text plus spaces)")
        return StageResult(ir=ir, status=StageStatus.OK, counts=counts,
                           summary=", ".join(f"{k}={v}" for k, v in counts.items() if v) or "no word gap without space")
