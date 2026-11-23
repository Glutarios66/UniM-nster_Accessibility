"""Word spaces as ActualText (deterministic, no AI; D52, limitation L-SEM-10).

Many PDFs set word gaps only by moving the text position (``[(With) -261.5 (this)] TJ``), without a space character.
Viewers that infer spaces from the geometry show "With this"; readers and checkers that follow the characters (PAC,
some screen readers) read "Withthis". The writer does not change glyphs (grounding, D2), so the words stay joined in
the tagged text.

This step gives such a text element an ``/ActualText`` that is *exactly* its glyph text in content order with spaces
added at the word gaps, and nothing else. It sets none when that cannot be guaranteed. An element qualifies only if
- it is a text block (paragraph, heading, list label/body, caption, table cell, ...) with glyph content of its own,
- it has no structure children (Link, Formula, Span with /Lang, Note ...), whose own /Alt or /ActualText an
  ActualText on the parent would hide,
- it has no ActualText or /Alt yet (the author's or another step's are kept),
- its glyph runs read as plain lines in content order: no run starts left of the previous run on the same line
  (``order``; also a "line change" that goes less than 0.8 em down without moving into a column to the right), no
  gap inside a line is wider than ``max_gap_em`` (``wide_gap``: table columns, marginal labels drawn
  into the block), and no single characters are stacked vertically (``vertical``: rotated labels),
- and at least one gap between two runs on the same line is wider than ``min_gap_em`` with no whitespace character on
  either side (``TextSpan.space_char_after`` / ``space_char_before``). Line ends are not counted: readers treat a line
  change as a word break. Letter-spaced runs ("S P E R R") stay one word.
It is also skipped when the reading sequence does not follow the content stream (the writer keeps stream order inside
a marked-content sequence), for glyphs without Unicode ("(cid:n)"), text with private-use characters (icons),
overprinted text (the same run drawn twice) and an
LBody whose list item holds a nested list (the writer moves that list into the LBody, PDF/UA 7.2-20; as a safety net
the writer then drops the ActualText). The runs are taken in the writer's order (``ContentRef.seq``). A final check
compares the ActualText without whitespace with the glyph text without whitespace.
"""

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
    min_gap_em: float = 0.12        # same threshold as rule_based._join and the layout stage's word split
    max_gap_em: float = 3.0         # wider gaps inside a line are not word gaps (pdfeval UND-03-D2 uses 0.25-3 em)
    max_chars: int = 5000           # very long blocks keep their glyph text (ActualText is one string)
    segments: bool = True           # D69: blocks with children get Spans with ActualText for their own runs


def _size(s: TextSpan) -> float:
    return max(s.font_size, 1.0)


def _same_line(s: TextSpan, t: TextSpan) -> bool:
    return s.page == t.page and abs(t.bbox.cy - s.bbox.cy) <= 0.5 * _size(s)


def _gap_width(s: TextSpan, t: TextSpan) -> float:
    return t.bbox.x0 - s.bbox.x1


def _real_space(s: TextSpan, t: TextSpan) -> bool:
    """A whitespace character lies between the two runs. ``space_char_*`` (D52) record the character itself;
    ``space_after`` is also true for a gap that split one operator's glyphs, so it is only the fallback for an IR from
    before D52."""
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
            # a line change goes at least 0.8 em down, or up into a column to the right; anything else is a run drawn
            # out of reading order (e.g. an operator glyph whose box is shifted) that the ActualText would misplace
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
    """The reading sequence follows the content stream. Inside one marked-content sequence the writer keeps the
    stream order, so only then is the ActualText guaranteed to read in the same order as the glyphs it replaces."""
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
    version = "1.6"  # 1.6: blocks out of stream order split into runs (D75); 1.5: Spans with ActualText for runs between children (D69); 1.4: Note with its Lbl (D63); 1.1: content order only, no wide gaps or vertical text, glyph-identity check; 1.2: writer
    # order (ContentRef.seq), no private-use characters, no overprinted text, no LBody with a nested list; 1.3: reading
    # sequence must follow the content stream, no glyphs without Unicode
    description = ("ActualText with word spaces for text blocks whose word gaps exist only as positioning "
                   "(no space character in the content); only when it is the glyph text plus spaces.")
    Params = WordSpaceParams

    def _wrap_segments(self, ir: DocumentIR, e, refs, spans, params: WordSpaceParams, counts: dict) -> int:
        """D69: split the element's own runs (writer order) at its children and give every run with a word gap that has
        no space character a Span child with the spaced glyph text as ActualText, under the same checks as a whole
        block. The element's children are then ordered by their first glyph, so the writer keeps the reading order."""
        import bisect
        from pdfa11y.ir.models import BBox, Element
        if e.role == Role.LBODY:
            parent = ir.elements.get(e.parent_id) if e.parent_id else None
            if parent is None or any(ir.elements[c].role not in (Role.LBL, Role.LBODY)
                                     for c in parent.children if c in ir.elements):
                return 0  # a nested list is moved into the LBody by the writer (D75: only then)
        kid_seqs = _subtree_seqs(ir, e)
        segs: list[list] = []
        hi = None          # furthest content-stream position of the main flow so far
        behind = False     # the current run holds glyphs drawn before the main flow
        for r in refs:
            # a run ends at a child element (D69) and where the content stream goes back (D75: a math symbol that
            # TeX draws before the surrounding words, 01030000000029.pdf). Glyphs behind the main flow form runs of
            # their own; the words after them continue the main flow in a new run. Each run in stream order can take
            # an exact ActualText, the glyphs drawn out of order stay outside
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
            # D63: a footnote (Note with its number as Lbl, D55) is one text block; its ActualText replaces the content
            # of the whole element including the Lbl (ISO 32000-1 14.9.4), so the number is part of the text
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
                # D69: a block with structure children (Link, Formula, Span with /Lang) cannot take one ActualText;
                # each run of its own glyphs between two children gets a Span with the ActualText instead
                done = self._wrap_segments(ir, e, refs, spans, params, counts) if params.segments else 0
                if not done:
                    counts["skipped_children"] += 1
                continue
            parent = ir.elements.get(e.parent_id) if e.parent_id else None
            if e.role == Role.LBODY and parent is not None and any(
                    ir.elements[c].role not in (Role.LBL, Role.LBODY) for c in parent.children if c in ir.elements):
                counts["skipped_nested"] += 1  # the writer moves the LI's other children (a nested list) into this LBody
                continue
            why = ("pua" if _pua(own) else "unmapped" if _unmapped(own) else "overprint" if _overprinted(own)
                   else "order" if not _stream_order(own) else None) or unsuitable(own, params.max_gap_em)
            if why == "order" and params.segments and not note_with_label:
                # D75: the reading sequence goes back in the content stream (inline math drawn before its words);
                # instead of leaving the whole block without spaces, each run in stream order gets its own Span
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
