"""Bookmark titles from the spans of a heading (D39).

The writer used the heading's text as the bookmark title. In graphic layouts that text can be garbled although every
glyph is right:

* tilted or tightly set multi-line titles: the lines overlap vertically, the spans are sorted by x and the lines
  interleave ("Neue auf alte Antworten Fragen" for "Neue Antworten / auf alte Fragen");
* text printed twice on the same spot as a visual effect ("FACH FACH BE BE ...");
* smaller text that was grouped into the heading (a subtitle or a body line next to a pull quote);
* letter-spaced capitals split into one span per letter ("K U R Z N A C H R I C H T E N"), drop caps ("W" + "as"),
  and words hyphenated at the line end ("Über-" / "setzung?").

``bookmark_title`` repairs the title from the spans only; the structure tree is not changed. Every step is
conservative: the content-stream order replaces the given order only when the given order interleaves text runs that
the stream keeps apart, duplicates must match in text and position, and only text clearly smaller than the heading's
dominant size is dropped.
"""

from __future__ import annotations

from statistics import median
from typing import Sequence

from pdfa11y.ir.models import TextSpan

DUP_TOL_PT = 0.6  # duplicate: same text, every bbox edge within this distance
DOMINANT_SHARE = 0.25  # the dominant size is the largest size carrying at least this share of the characters
SMALL_RATIO = 0.75  # spans below this share of the dominant size are not part of the title
DROP_CAP_RATIO = 1.8  # a one-letter span this much larger than the next span is a drop cap
LETTER_SPACED_MIN_SPANS = 4
LETTER_SPACED_SHORT_SHARE = 0.6  # share of spans with 1-2 letters for a letter-spaced line
WORD_GAP_FACTOR = 1.6  # in a letter-spaced line, a gap this much above the median gap separates words
OPENING_QUOTES = set("„“‚‘«»\"'")  # a token consisting only of one of these is joined to the next token
MAX_TITLE = 200


def _same_spot(a: TextSpan, b: TextSpan) -> bool:
    return (a.text == b.text and abs(a.bbox.x0 - b.bbox.x0) <= DUP_TOL_PT and abs(a.bbox.x1 - b.bbox.x1) <= DUP_TOL_PT
            and abs(a.bbox.y0 - b.bbox.y0) <= DUP_TOL_PT and abs(a.bbox.y1 - b.bbox.y1) <= DUP_TOL_PT)


def _dedupe(spans: Sequence[TextSpan]) -> list[TextSpan]:
    out: list[TextSpan] = []
    for s in spans:
        if not any(_same_spot(s, o) for o in out):
            out.append(s)
    return out


def _drop_small(spans: list[TextSpan]) -> list[TextSpan]:
    chars: dict[float, int] = {}
    for s in spans:
        chars[round(s.font_size or 0, 0)] = chars.get(round(s.font_size or 0, 0), 0) + len(s.text.strip())
    total = sum(chars.values())
    if not total or len(chars) < 2:
        return spans
    dominant = next((sz for sz in sorted(chars, reverse=True) if chars[sz] / total >= DOMINANT_SHARE), None)
    if not dominant:
        return spans
    kept = [s for s in spans if (s.font_size or 0) >= SMALL_RATIO * dominant]
    return kept or spans


def _stream_key(s: TextSpan) -> tuple:
    return (s.op_index if s.op_index is not None else 10 ** 9, s.char_start)


def _interleaved(spans: list[TextSpan]) -> bool:
    """True if the given order visits a text-showing operator, leaves it and comes back to it later."""
    seen: set = set()
    last = object()
    for s in spans:
        if s.op_index != last:
            if s.op_index in seen:
                return True
            seen.add(s.op_index)
            last = s.op_index
    return False


def _lines(spans: list[TextSpan]) -> list[list[TextSpan]]:
    """Consecutive spans on one baseline (in the chosen order) form a visual line."""
    out: list[list[TextSpan]] = []
    for s in spans:
        if out:
            p = out[-1][-1]
            tol = 0.35 * max(min(s.font_size or 1, p.font_size or 1), 1)
            same_baseline = abs(s.bbox.y0 - p.bbox.y0) <= tol and s.bbox.x0 >= p.bbox.x0 - 0.5
            size = max(min(s.font_size or 1, p.font_size or 1), 1)
            # text on a curve or a tilted baseline: the next span starts right after the previous one
            continues = (s.bbox.x0 >= p.bbox.x0 + 0.3 * (p.bbox.x1 - p.bbox.x0) and s.bbox.x0 - p.bbox.x1 <= 0.6 * size
                         and abs(s.bbox.y0 - p.bbox.y0) <= 1.0 * size)
            drop_cap = (len(p.text.strip()) == 1 and p.text.strip().isalpha() and len(out[-1]) == 1
                        and (p.font_size or 0) >= DROP_CAP_RATIO * (s.font_size or 1)
                        and -1.0 <= s.bbox.x0 - p.bbox.x1 <= 0.5 * (p.font_size or 1))
            if same_baseline or continues or drop_cap:
                out[-1].append(s)
                continue
        out.append([s])
    return out


def _join_line(line: list[TextSpan]) -> list[tuple[str, bool]]:
    """Tokens of a line with a flag 'space before'."""
    texts = [s.text.strip() for s in line]
    letter_spaced = (len(line) >= LETTER_SPACED_MIN_SPANS
                     and sum(1 for t in texts if len(t) <= 2 and t.isalpha()) / len(line) >= LETTER_SPACED_SHORT_SHARE)
    gaps = [max(0.0, b.bbox.x0 - a.bbox.x1) for a, b in zip(line, line[1:])]
    med = median(gaps) if gaps else 0.0
    toks: list[tuple[str, bool]] = []
    for i, (s, t) in enumerate(zip(line, texts)):
        if not t:
            continue
        if i == 0:
            toks.append((t, True))
            continue
        prev = line[i - 1]
        space = True
        if letter_spaced:
            space = gaps[i - 1] > WORD_GAP_FACTOR * max(med, 0.5)
        elif (len(prev.text.strip()) == 1 and prev.text.strip().isalpha() and t[:1].islower()
              and (prev.font_size or 0) >= DROP_CAP_RATIO * (s.font_size or 1)):
            space = False  # drop cap
        elif not prev.space_after and gaps[i - 1] < 0.12 * max(s.font_size or 1, 1):
            space = False  # pieces of one word (kerning, font change inside a word)
        toks.append((t, space))
    return toks


def _assemble(lines: list[list[TextSpan]]) -> str:
    out = ""
    prev_tok = ""
    for li, line in enumerate(lines):
        for j, (t, space) in enumerate(_join_line(line)):
            if not out:
                out = prev_tok = t
                continue
            if j == 0 and li > 0:  # first token of a new line
                if out.endswith("-") and len(out) > 1 and out[-2].isalpha() and t[:1].islower():
                    out = out[:-1] + t  # hyphenation at the line end
                    prev_tok = t
                    continue
                space = True
            if t == "-" and not space:
                out += t
                prev_tok = t
                continue
            if prev_tok in OPENING_QUOTES:
                space = False
            out += (" " if space else "") + t
            prev_tok = t
    return " ".join(out.split())


def bookmark_title(spans: Sequence[TextSpan], fallback: str) -> str:
    """Bookmark title of a heading from its spans in the heading's content order; ``fallback`` (the heading text) if
    the spans give nothing usable."""
    sp = [s for s in spans if s.text.strip() and not s.invisible]
    if not sp:
        return fallback.strip()[:MAX_TITLE]
    sp = _drop_small(_dedupe(sp))
    if _interleaved(sp):
        sp = sorted(sp, key=_stream_key)
    title = _assemble(_lines(sp))
    return (title or fallback.strip())[:MAX_TITLE]


def heading_spans(element, span_index: dict[str, TextSpan]) -> list[TextSpan]:
    return [span_index[r.ref_id] for r in element.content if r.kind == "span" and r.ref_id in span_index]

