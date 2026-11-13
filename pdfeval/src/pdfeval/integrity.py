"""Integritätsprüfung Original vs. geprüftes PDF (kein Teil der 43 Anforderungen)."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from pdfeval.facts import DocumentFacts
from pdfeval.render import Renderer


def _unmapped(g) -> bool:
    return g.text.startswith("(cid:") or "\ufffd" in g.text


def _pos(g) -> tuple:
    return (g.page, round(g.bbox[0]), round(g.bbox[1]))


def _words(facts: DocumentFacts, visible_only: bool, skip: frozenset = frozenset()) -> Counter:
    """Words of the text layer; glyphs at ``skip`` positions (unmapped in the original) are left out."""
    c: Counter = Counter()
    for p in facts.pages:
        text = "".join(" " if _pos(g) in skip else g.text
                       for g in p.glyphs if not visible_only or g.render_mode not in (3, 7))
        text = unicodedata.normalize("NFKC", text)
        for w in re.findall(r"\w+", text.lower()):
            c[w] += 1
    return c


def ink_mask(img: np.ndarray, tol: int, block: int = 16) -> np.ndarray:
    """Pixels that differ from the dominant colour (16 levels per channel) of their block by more than ``tol``."""
    h, w = img.shape[:2]
    bg = np.zeros_like(img, dtype=np.int16)
    for y in range(0, h, block):
        for x in range(0, w, block):
            reg = img[y:y + block, x:x + block].reshape(-1, 3)
            q = (reg // 16).astype(np.int32)
            codes = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
            vals, counts = np.unique(codes, return_counts=True)
            bg[y:y + block, x:x + block] = reg[codes == vals[counts.argmax()]].mean(axis=0).astype(np.int16)
    return np.abs(img.astype(np.int16) - bg).max(axis=2) > tol


def _dilate(mask: np.ndarray, r: int = 1) -> np.ndarray:
    out = mask.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(mask, dy, axis=0), dx, axis=1)
    return out


def colour_only_split(a: np.ndarray, b: np.ndarray, diff: np.ndarray, tol: int) -> tuple[float, float]:
    """(ratio of changed pixels that are a colour change of ink in place, ratio of the other changed pixels).

    Ink is a pixel that differs from the dominant colour of its 16-px block. A changed pixel is a colour change in
    place if it is ink in one rendering and the other rendering has ink within 1 px (anti-aliased glyph edges of pale
    text are not ink). Moved, added or removed content and changed backgrounds stay changes."""
    ink_a, ink_b = ink_mask(a, tol), ink_mask(b, tol)
    in_place = (ink_a & _dilate(ink_b)) | (ink_b & _dilate(ink_a))
    n = diff.size
    col = diff & in_place
    return float(col.sum()) / n, float((diff & ~in_place).sum()) / n


def check_integrity(original: DocumentFacts, evaluated: DocumentFacts, cfg: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"performed": True, "original_sha256": original.sha256, "pages": []}
    problems = []
    if original.n_pages != evaluated.n_pages:
        problems.append(f"Seitenzahl {original.n_pages} → {evaluated.n_pages}")
    ro, re_ = Renderer(original.path), Renderer(evaluated.path)
    scale = float(cfg.get("render_scale", 1.0))
    tol = int(cfg.get("pixel_channel_tolerance", 24))
    max_ratio = float(cfg.get("max_changed_pixel_ratio", 0.002))
    colour_only = bool(cfg.get("ignore_colour_only_changes", True))
    for i in range(min(original.n_pages, evaluated.n_pages)):
        a, b = ro.page_array(i, scale), re_.page_array(i, scale)
        if a.shape != b.shape:
            out["pages"].append({"page": i + 1, "status": "size_changed", "shape": [list(a.shape), list(b.shape)]})
            problems.append(f"Seite {i + 1}: Größe geändert")
            continue
        diff = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2) > tol
        ratio = float(diff.mean())
        entry: dict[str, Any] = {"page": i + 1, "changed_pixel_ratio": round(ratio, 6)}
        ok = ratio <= max_ratio
        if not ok and colour_only:
            # ADR-0012: ink that only changed its colour (e.g. contrast repair) is no change of content
            col, other = colour_only_split(a, b, diff, tol)
            entry.update({"colour_only_ratio": round(col, 6), "shape_change_ratio": round(other, 6)})
            ok = other <= max_ratio
        entry["status"] = "ok" if ok else "changed"
        out["pages"].append(entry)
        if not ok:
            problems.append(f"Seite {i + 1}: {entry.get('shape_change_ratio', ratio):.2%} Pixel verändert")
    # Glyphs without a Unicode mapping in the original carry no readable text. If the evaluated file maps
    # them (ToUnicode repair), that is a recovery, not invented text: those positions are compared separately.
    skip = frozenset(_pos(g) for p in original.pages for g in p.glyphs if _unmapped(g))
    recovered = sum(1 for p in evaluated.pages for g in p.glyphs if _pos(g) in skip and not _unmapped(g) and g.text.strip())
    wo, we = _words(original, True, skip), _words(evaluated, True, skip)
    missing = wo - we
    extra = we - wo
    dup = {w: we[w] - wo[w] for w in wo if we[w] > wo[w]}
    inv_added = sum((_words(evaluated, False) - _words(evaluated, True)).values()) - sum((_words(original, False) - _words(original, True)).values())
    ttol = int(cfg.get("text_tolerance_words", 0))
    out["text"] = {"visible_words_original": sum(wo.values()), "visible_words_evaluated": sum(we.values()),
                   "missing": sum(missing.values()), "extra": sum(extra.values()), "duplicated": sum(dup.values()),
                   "missing_examples": sorted(missing)[:15], "extra_examples": sorted(extra)[:15],
                   "invisible_words_added": max(0, inv_added),
                   "unmapped_glyphs_original": len(skip), "unmapped_glyphs_recovered": recovered,
                   "note": "Unsichtbarer Text (z. B. OCR-Schicht) wird separat gezählt und nicht als erfunden gewertet. "
                           "Glyphen ohne Unicode-Zuordnung im Original werden nicht verglichen; erhalten sie im "
                           "geprüften PDF eine Zuordnung, zählen sie als 'unmapped_glyphs_recovered'."}
    if sum(missing.values()) > ttol:
        problems.append(f"{sum(missing.values())} sichtbare Wörter fehlen")
    if sum(extra.values()) > ttol:
        problems.append(f"{sum(extra.values())} sichtbare Wörter hinzugekommen/doppelt")
    out["status"] = "integrity_failed" if problems else "passed"
    out["problems"] = problems
    out["tolerances"] = {"pixel_channel_tolerance": tol, "max_changed_pixel_ratio": max_ratio, "text_tolerance_words": ttol,
                         "ignore_colour_only_changes": colour_only}
    _ = Path
    return out
