"""Text-, Sprach-, Kontrast- und Farbprüfungen (PER-16 Orientierung, PER-17, PER-18, PER-19, UND-01, UND-03, UND-04)."""

from __future__ import annotations

import random
import re
import subprocess
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path

import numpy as np

from pdfeval import langid
from pdfeval.checks.base import CheckContext, Finding, check, overlap
from pdfeval.render import contrast_ratio, dominant_color, extreme_color

M = "structural:pikepdf+pdfminer"
M_R = "render:pypdfium2"
M_OCR = "ocr:tesseract"
M_L = "langid:stopwords"
PUA = re.compile(r"[-]")
# Backtick (U+0060) bewusst ausgenommen: häufig als Anführungszeichen in Code/Quelltext
SPACING_DIACRITIC = re.compile(r"[A-Za-zÀ-ÿ][¨´ˆ˜˙˚¸ˇ]|[¨´ˆ˜˙˚¸ˇ][A-Za-z]")
ABBR = re.compile(r"\b[A-ZÄÖÜ][A-ZÄÖÜ0-9]{1,5}s?\b")
ROMAN = re.compile(r"^(I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|XX|L|C|M|D)$")


def _sample_pages(ctx: CheckContext, candidates: list[int], k: int) -> list[int]:
    """Reproducible page sample (seeded), first candidate always included (WCAG-EM structured sample)."""
    if len(candidates) <= k:
        return candidates
    rnd = random.Random(f"{ctx.sampling['seed']}:{ctx.facts.sha256}")
    rest = candidates[1:]
    return sorted([candidates[0]] + rnd.sample(rest, k - 1))


@check("unicode_mapping")
def unicode_mapping(ctx: CheckContext, rule) -> list[Finding]:
    by_font: dict[str, list] = {}
    for p in ctx.facts.pages:
        for g in p.glyphs:
            if g.text.strip() or g.text.startswith("(cid:"):
                by_font.setdefault(g.font or "?", []).append(g)
    if not by_font:
        return [Finding("not_applicable", "Kein Text im Dokument", M)]
    out = []
    for font, gs in sorted(by_font.items()):
        unmapped = [g for g in gs if g.text.startswith("(cid:") or "�" in g.text]
        pua = [g for g in gs if PUA.search(g.text) and not any(
            ctx.facts.elems[i].actual_text for i in _ancestor_idx(ctx, g.page, g.mcid))]
        bad = len(unmapped) + len(pua)
        out.append(Finding("pass" if bad == 0 else "fail",
                           f"{len(gs)} Glyphen, {len(unmapped)} ohne Unicode, {len(pua)} PUA ohne ActualText", M,
                           page=(unmapped or pua or gs)[0].page, obj=f"Font {font}",
                           evidence="".join(g.text for g in (unmapped or pua)[:10]) or None))
    return out


def _ancestor_idx(ctx: CheckContext, page, mcid) -> list[int]:
    idx = ctx.elem_of_mcid(page, mcid)
    out = []
    while idx is not None and len(out) < 100:
        out.append(idx)
        idx = ctx.facts.elems[idx].parent
    return out


@check("text_layer_present")
def text_layer_present(ctx: CheckContext, rule) -> list[Finding]:
    thr = ctx.thresholds["scanned_image_coverage"]
    out = []
    for p in ctx.facts.pages:
        if p.image_coverage < thr:
            continue
        n = sum(1 for g in p.glyphs if g.text.strip())
        if n < 10 and _blank_page(ctx, p.index):
            # v1.1.0: a scanned empty page (back side, a few specks) has no text to recognise; no text layer is right
            out.append(Finding("not_applicable", f"Bildanteil {p.image_coverage:.0%}, leere Seite (kein sichtbarer "
                               "Inhalt): keine Textschicht nötig", M_R, page=p.index))
            continue
        out.append(Finding("pass" if n >= 10 else "fail", f"Bildanteil {p.image_coverage:.0%}, {n} Textzeichen "
                           f"({'davon unsichtbar ' + str(sum(1 for g in p.glyphs if g.render_mode in (3, 7))) if n else 'keine Textschicht'})",
                           M, page=p.index, hint=None if n >= 10 else "OCR-Textschicht ergänzen."))
    if not out:
        out.append(Finding("not_applicable", "Keine überwiegend bildbasierten Seiten", M))
    return out


BLANK_DARK_SHARE = 0.0005  # share of dark pixels (grey < 160) below which a rendered page counts as empty


def _blank_page(ctx: CheckContext, index: int) -> bool:
    """The rendered page is (nearly) empty: under 0.05 % dark pixels at 36 dpi. Mietvertrag.pdf: empty back sides
    0.000-0.003 %, the sparsest text page 2.8 %."""
    if getattr(ctx, "renderer", None) is None:
        return False
    try:
        a = ctx.renderer.page_array(index, 0.5)
    except Exception:
        return False
    grey = a[..., :3].mean(axis=2) if a.ndim == 3 else a
    return float((grey < 160).mean()) < BLANK_DARK_SHARE


def _norm_words(text: str) -> list[str]:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return [w for w in re.findall(r"[a-z]+", t) if len(w) >= 3]


@check("text_matches_image")
def text_matches_image(ctx: CheckContext, rule) -> list[Finding]:
    pages = [p.index for p in ctx.facts.pages if len(_norm_words(" ".join(l.text for l in p.lines))) >= 20]
    if not pages:
        return [Finding("not_applicable", "Keine Seiten mit ausreichend Text", M_OCR)]
    if not ctx.tesseract_bin:
        return [Finding("inconclusive", "Tesseract nicht installiert: OCR-Abgleich nicht ausführbar", M_OCR)]
    langs = _tess_langs(ctx.tesseract_bin)
    lang = "+".join(l for l in ("eng", "deu") if l in langs) or "eng"
    sample = _sample_pages(ctx, pages, ctx.thresholds["ocr_max_pages"])
    thr = ctx.thresholds["ocr_word_match"]
    out = []
    for pi in sample:
        # ADR-0023: Tesseract lässt durchgestrichene Zeilen aus; sie stehen sichtbar auf der Seite und werden nicht
        # verglichen (eigene Erkennung im Seitenbild, unabhängig von der Auszeichnung im PDF)
        struck = _struck_lines(ctx, pi)
        extracted = set(_norm_words(" ".join(l.text for i, l in enumerate(ctx.facts.pages[pi].lines)
                                             if i not in struck)))
        if struck and len(extracted) < 20:
            out.append(Finding("not_applicable", f"Seite überwiegend durchgestrichen ({len(struck)} Zeilen)", M_OCR,
                               page=pi))
            continue
        try:
            ocr = set(_norm_words(_ocr_page(ctx, pi, lang)))
        except Exception as exc:
            out.append(Finding("inconclusive", f"OCR fehlgeschlagen: {exc}", M_OCR, page=pi))
            continue
        share = len(extracted & ocr) / max(len(extracted), 1)
        missing = sorted(extracted - ocr)[:8]
        visible = [g for g in ctx.facts.pages[pi].glyphs if g.render_mode not in (3, 7) and g.text.strip()]
        rotated = sum(1 for g in visible if g.rotated or not g.upright) / max(len(visible), 1)
        msg = f"{share:.0%} der extrahierten Wörter im OCR-Ergebnis (Schwelle {thr:.0%}, Sprache {lang})" + (
            f"; {len(struck)} durchgestrichene Zeilen nicht verglichen" if struck else "")
        if share >= thr:
            status = "pass"
        elif rotated > ctx.thresholds.get("ocr_max_rotated_share", 0.3):
            # Tesseract liest rotierten/schrägen Text (z. B. Titelgrafiken) nicht zuverlässig: kein Beleg für Fehler
            status, msg = "inconclusive", msg + f"; {rotated:.0%} des Texts rotiert – OCR-Abgleich nicht aussagekräftig"
        else:
            status = "fail"
        out.append(Finding(status, msg, M_OCR, page=pi, evidence=f"nicht im Bild gefunden: {missing}" if missing else None))
    return out


STRIKE_SCALE = 150 / 72
STRIKE_MIN_RUN = 8.0  # längster Strich in einer Pixelzeile, in Zeilenhöhen
STRIKE_MIN_SHARE = 0.5  # ... und mindestens dieser Anteil der Zeilenbreite


def _ink_runs(row: np.ndarray, gap: int) -> list[tuple[int, int]]:
    """Dunkle Läufe (Start, Ende exklusiv) einer Pixelzeile; Lücken bis ``gap`` Pixel überbrückt."""
    idx = np.flatnonzero(row)
    if idx.size == 0:
        return []
    breaks = np.flatnonzero(np.diff(idx) > gap + 1)
    starts = np.concatenate(([0], breaks + 1))
    ends = np.concatenate((breaks, [idx.size - 1]))
    return [(int(idx[a]), int(idx[b]) + 1) for a, b in zip(starts, ends)]


def _struck_lines(ctx: CheckContext, pi: int) -> set[int]:
    """ADR-0023: Indizes der durchgestrichenen Zeilen einer Seite. Eine Zeile gilt als durchgestrichen, wenn eine
    Pixelzeile im mittleren Band (30-75 % der Zeilenhöhe von oben) einen dunklen Lauf von mindestens STRIKE_MIN_RUN
    Zeilenhöhen hat (Lücken bis 1/10 der Zeilenhöhe) und die Läufe ab 3 Zeilenhöhen in den Pixelzeilen nahe diesem
    Lauf (ein gescannter Strich ist leicht schräg) zusammen STRIKE_MIN_SHARE der Zeilenbreite abdecken. Buchstaben ohne
    Strich sind durch helle Lücken getrennt (Mietvertrag.pdf, 150 dpi: höchstens 6 Zeilenhöhen). Zeilen mit dunklem
    Rand oben/unten (weiße Schrift auf Balken) zählen nicht. Ein Lauf zählt nur, wenn er eine Wortlücke überbrückt
    (Glyphenabstand >= 1 pt): die Buchstaben eines langen fetten Worts können zu einem langen Lauf verschmelzen."""
    p = ctx.facts.pages[pi]
    if p.rotation % 360:
        return set()
    try:
        arr = ctx.renderer.page_array(pi, STRIKE_SCALE)
    except Exception:
        return set()
    grey = arr[..., :3].mean(axis=2) if arr.ndim == 3 else arr
    ink = grey < 140
    H, W = ink.shape
    out: set[int] = set()
    for i, ln in enumerate(p.lines):
        x0, y0, x1, y1 = ln.bbox
        px0, px1 = max(0, int(x0 * STRIKE_SCALE)), min(W, int(x1 * STRIKE_SCALE) + 1)
        py0, py1 = max(0, int((p.height - y1) * STRIKE_SCALE)), min(H, int((p.height - y0) * STRIKE_SCALE) + 1)
        h = py1 - py0
        if h < 5 or px1 - px0 < STRIKE_MIN_RUN * h or len(_norm_words(ln.text)) < 2:
            continue
        box = ink[py0:py1, px0:px1]
        e = max(1, int(0.15 * h))
        if np.concatenate((box[:e], box[-e:])).mean() > 0.2:
            continue
        gap = max(1, min(3, round(0.1 * h)))
        lo = int(0.3 * h)
        rows = [_ink_runs(row, gap) for row in box[lo: int(0.75 * h) + 1]]
        gl = sorted((g for g in p.glyphs if g.text.strip() and x0 - 1 <= (g.bbox[0] + g.bbox[2]) / 2 <= x1 + 1
                     and y0 - 1 <= (g.bbox[1] + g.bbox[3]) / 2 <= y1 + 1), key=lambda g: g.bbox[0])
        gaps = [(a.bbox[2] * STRIKE_SCALE - px0, b.bbox[0] * STRIKE_SCALE - px0) for a, b in zip(gl, gl[1:])
                if b.bbox[0] - a.bbox[2] >= 1.0]
        rows = [[(a, b) for a, b in runs if any(a <= g0 and b >= g1 for g0, g1 in gaps)] for runs in rows]
        best, best_r = 0, 0
        for r, runs in enumerate(rows):
            for a, b in runs:
                if b - a > best:
                    best, best_r = b - a, r
        if best < STRIKE_MIN_RUN * h:
            continue
        cover = np.zeros(px1 - px0, dtype=bool)
        near = max(2, round(0.1 * h))
        for r, runs in enumerate(rows):
            if abs(r - best_r) <= near:
                for a, b in runs:
                    if b - a >= 3 * h:
                        cover[a:b] = True
        if cover.mean() >= STRIKE_MIN_SHARE:
            out.add(i)
    return out


def _tess_langs(binary: str) -> set[str]:
    try:
        r = subprocess.run([binary, "--list-langs"], capture_output=True, text=True, timeout=30)
        return {l.strip() for l in r.stdout.splitlines()[1:]}
    except (OSError, subprocess.SubprocessError):
        return set()


def _ocr_page(ctx: CheckContext, pi: int, lang: str) -> str:
    import pypdfium2 as pdfium
    dpi = ctx.thresholds["ocr_dpi"]
    doc = pdfium.PdfDocument(str(ctx.facts.path))
    try:
        img = doc[pi].render(scale=dpi / 72).to_pil().convert("L")
    finally:
        doc.close()
    with tempfile.TemporaryDirectory(prefix="pdfeval-ocr-") as td:
        f = Path(td) / "p.png"
        img.save(f)
        r = subprocess.run([ctx.tesseract_bin, str(f), "stdout", "-l", lang, "--psm", "3"], capture_output=True, text=True,
                           timeout=300)
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-200:])
        return r.stdout


def _body_text(ctx: CheckContext) -> str:
    return " ".join(l.text for p in ctx.facts.pages for l in p.lines if l.artifact_ratio <= 0.5)


@check("document_lang")
def document_lang(ctx: CheckContext, rule) -> list[Finding]:
    lang = ctx.facts.lang
    if not lang or not lang.strip():
        return [Finding("fail", "Catalog /Lang fehlt oder ist leer", M, obj="Catalog /Lang", hint="Dokumentsprache setzen, z. B. /Lang (de-DE).")]
    ok = langid.valid_bcp47(lang)
    return [Finding("pass" if ok else "fail", f"/Lang = {lang!r} ({'gültig' if ok else 'kein gültiges BCP-47-Tag'})", M,
                    obj="Catalog /Lang")]


@check("lang_matches_text")
def lang_matches_text(ctx: CheckContext, rule) -> list[Finding]:
    lang = (ctx.facts.lang or "").strip()
    if not lang:
        return [Finding("not_applicable", "Kein /Lang (siehe UND-01-D1)", M_L)]
    best, conf, n = langid.detect(_body_text(ctx))
    if n < ctx.thresholds["lang_min_words"]:
        return [Finding("not_applicable", f"Zu wenig Text ({n} Wörter)", M_L)]
    if best is None or conf < ctx.thresholds["lang_min_confidence"]:
        return [Finding("inconclusive", f"Spracherkennung unsicher (erkannt {best}, Konfidenz {conf})", M_L)]
    ok = lang.split("-")[0].lower() == best
    return [Finding("pass" if ok else "fail", f"/Lang {lang} vs. erkannt '{best}' (Konfidenz {conf}, {n} Wörter)", M_L,
                    obj="Catalog /Lang")]


@check("passage_lang")
def passage_lang(ctx: CheckContext, rule) -> list[Finding]:
    if not ctx.facts.has_struct_tree:
        return [Finding("not_applicable", "Ohne Structure Tree können Passagen nicht ausgezeichnet werden (siehe PER-06)", M_L)]
    out = []
    doc_lang = (ctx.facts.lang or "").split("-")[0].lower() or None
    for e in ctx.facts.elems:
        if e.lang is not None and not langid.valid_bcp47(e.lang):
            out.append(Finding("fail", f"ungültiger /Lang-Wert {e.lang!r}", M_L, page=e.page, element=ctx.elem_label(e.idx)))
    for e in ctx.facts.elems:
        if ctx.role(e) not in ("P", "LBody", "TD", "TH", "Caption", "Quote", "BlockQuote", "Note", "FENote"):
            continue
        text = ctx.facts.elem_text(e.idx, 3000)
        best, conf, n = langid.detect(text)
        if n < ctx.thresholds["passage_min_words"] or best is None or conf < ctx.thresholds["passage_min_confidence"]:
            continue
        eff = None
        for i in _ancestors_inclusive(ctx, e.idx):
            if ctx.facts.elems[i].lang:
                eff = ctx.facts.elems[i].lang.split("-")[0].lower()
                break
        eff = eff or doc_lang
        ok = eff == best
        out.append(Finding("pass" if ok else "fail", f"wirksame Sprache {eff}, erkannt {best} (Konfidenz {conf})", M_L, page=e.page,
                           element=ctx.elem_label(e.idx), evidence=text[:80]))
    if not out:
        out.append(Finding("not_applicable", "Keine Passagen mit sicherer Spracherkennung", M_L))
    return out


def _ancestors_inclusive(ctx: CheckContext, idx):
    while idx is not None:
        yield idx
        idx = ctx.facts.elems[idx].parent


@check("diacritics_integrity")
def diacritics_integrity(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        t = "\n".join(l.text for l in p.lines)
        if not t.strip():
            continue
        bad = SPACING_DIACRITIC.findall(t)
        repl = t.count("�") + t.count("(cid:")
        nfd = unicodedata.normalize("NFC", t) != t
        if bad or repl:
            out.append(Finding("fail", f"{len(bad)} zerlegte Diakritika, {repl} Ersatzzeichen", M, page=p.index,
                               evidence=" ".join(bad[:8]) or None))
        else:
            out.append(Finding("pass", "keine zerlegten oder verlorenen Zeichen" + (" (Text nicht NFC-normalisiert)" if nfd else ""),
                               M, page=p.index))
    if not out:
        out.append(Finding("not_applicable", "Kein Text", M))
    return out


M_CR = "structural:content-order"
# inline structure types: no word boundary of their own (a reader continues the surrounding block)
INLINE = {"Span", "Link", "Em", "Strong", "Code", "Reference", "Quote", "Sub", "Annot", "BibEntry", "Ruby", "RB", "RT",
          "RP", "Warichu", "WT", "WP", "Lbl"}


def _block_owner(ctx: CheckContext, page: int, mcid) -> Optional[int]:
    idx = ctx.elem_of_mcid(page, mcid)
    while idx is not None and ctx.role(ctx.facts.elems[idx]) in INLINE and ctx.facts.elems[idx].parent is not None:
        idx = ctx.facts.elems[idx].parent
    return idx


def _replacement_owner(ctx: CheckContext, page: int, mcid) -> Optional[int]:
    """Nearest structure element above the MCID whose text replaces the glyphs for readers: an /ActualText that
    contains a space (ISO 32000-1 14.9.4), or the /Alt of a Formula or Figure (14.9.3)."""
    for i in _ancestor_idx(ctx, page, mcid):
        el = ctx.facts.elems[i]
        if el.actual_text and any(c.isspace() for c in el.actual_text):
            return i
        if el.alt and el.alt.strip() and ctx.role(el) in ("Formula", "Figure"):
            return i
    return None


@check("word_breaks_content_order")
def word_breaks_content_order(ctx: CheckContext, rule) -> list[Finding]:
    """Word gaps inside a line that exist only geometrically (no space character in the content).

    Readers that follow the characters (instead of inferring spaces from glyph positions) glue such words together.
    A gap counts as a word gap when two consecutive glyphs of the same block element sit on the same baseline at least
    0.25 em apart (pdfeval's own text extraction inserts a space from 0.15 em). Letter-spaced runs (wide gaps before
    and after) and line ends are not counted.

    Since rule version 1.1.0 (ADR-0016) a gap is not counted as missing when both glyphs lie under the same structure
    element whose /ActualText contains spaces, or under the same Formula/Figure with /Alt: readers get that text
    instead of the glyphs."""
    total = missing = covered = 0
    examples: list[str] = []
    for p in ctx.facts.pages:
        gl = [g for g in p.glyphs if not g.artifact and g.render_mode != 7 and not g.in_form]
        vis = [(i, g) for i, g in enumerate(gl) if g.text.strip()]
        # gap[k] between vis[k-1] and vis[k]: (word_gap?, real_space_between?, width)
        gaps: list[tuple[bool, bool, float]] = [(False, False, 0.0)]
        for k in range(1, len(vis)):
            (ia, a), (ib, b) = vis[k - 1], vis[k]
            size = max(a.size, 1.0)
            space = any(not gl[j].text.strip() for j in range(ia + 1, ib)) or a.text.endswith(" ") or b.text.startswith(" ")
            same_base = abs(a.bbox[1] - b.bbox[1]) <= 0.3 * size and a.upright and b.upright
            w = b.bbox[0] - a.bbox[2]
            gaps.append((same_base and 0.25 * size <= w <= 3 * size, space, w))
        for k in range(1, len(vis)):
            word_gap, space, w = gaps[k]
            a, b = vis[k - 1][1], vis[k][1]
            if not word_gap and not (space and gaps[k][2] >= 0):
                continue
            if a.mcid is None or b.mcid is None:
                continue
            total += 1
            if space or not word_gap:
                continue
            prev_w = gaps[k - 1][2] if k > 1 and gaps[k - 1][0] else None
            next_w = gaps[k + 1][2] if k + 1 < len(gaps) and gaps[k + 1][0] else None
            if prev_w is not None and next_w is not None:
                continue  # letter-spaced text: every glyph is set apart
            if a.mcid != b.mcid and _block_owner(ctx, p.index, a.mcid) != _block_owner(ctx, p.index, b.mcid):
                continue  # different blocks: a reader separates them anyway
            owner = _replacement_owner(ctx, p.index, a.mcid)
            if owner is not None and owner == _replacement_owner(ctx, p.index, b.mcid):
                covered += 1
                continue  # both glyphs under one ActualText with spaces, or one Formula/Figure with /Alt
            missing += 1
            if len(examples) < 8:
                ia, ib = vis[k - 1][0], vis[k][0]
                left = "".join(g.text for g in gl[max(0, ia - 15):ia + 1]).split()[-1:]
                right = "".join(g.text for g in gl[ib:ib + 15]).split()[:1]
                examples.append(f"„{''.join(left)}|{''.join(right)}“ (S. {p.index + 1})")
    if total < 20:
        return [Finding("not_applicable", "Zu wenig getaggter Text", M_CR)]
    max_share = ctx.thresholds.get("word_break_max_glued_share", 0.01)
    share = missing / total
    ok = share <= max_share
    return [Finding("pass" if ok else "fail",
                    f"{missing} von {total} Wortabständen innerhalb von Zeilen sind nur geometrisch kodiert, ohne "
                    f"Leerzeichen ({share:.1%}, Schwelle {max_share:.0%})"
                    + (f"; {covered} weitere durch ActualText mit Leerzeichen oder Alt einer Formel/Abbildung abgedeckt"
                       if covered else ""), M_CR,
                    evidence=", ".join(examples) or None,
                    hint=None if ok else "Wortabstände sind nur als Verschiebung kodiert; echte Leerzeichen einfügen "
                                         "oder ActualText mit Leerzeichen setzen (ISO 32000-1 14.8.2.5)")]


@check("abbreviations_expanded")
def abbreviations_expanded(ctx: CheckContext, rule) -> list[Finding]:
    lines = [l.text for p in ctx.facts.pages for l in p.lines if l.artifact_ratio <= 0.5 and not l.invisible]
    text = "\n".join(lines)
    counts: Counter = Counter()
    for l in lines:
        letters = [c for c in l if c.isalpha()]
        if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8:
            continue  # all-caps line (heading style), not abbreviation usage
        for m in ABBR.findall(l):
            core = m.rstrip("s") if m.endswith("s") and m[:-1].isupper() else m
            if not ROMAN.match(core) and not core.isdigit():
                counts[core] += 1
    if not counts:
        return [Finding("not_applicable", "Keine Abkürzungen erkannt", M)]
    expansions = {e.raw_role: e for e in ctx.facts.elems if e.expansion}
    e_texts = {ctx.facts.elem_text(e.idx, 40) for e in ctx.facts.elems if e.expansion}
    out = []
    for abbr, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:150]:
        a = re.escape(abbr)
        expanded = bool(re.search(rf"\(\s*{a}s?\s*\)", text) or re.search(rf"\b{a}\s*\(([^)]{{4,80}})\)", text) or
                        re.search(rf"^\s*{a}\s*[:\t–-]\s+\w+\s+\w+", text, re.M) or any(abbr in t for t in e_texts))
        out.append(Finding("pass" if expanded else "fail", f"'{abbr}' ({n}×) {'mit' if expanded else 'ohne'} erkennbare Langform",
                           "heuristic:text", evidence=abbr))
    _ = expansions
    return out


def _runs(page) -> list[list]:
    runs: list[list] = []
    for g in page.glyphs:
        if not g.text.strip():
            continue
        if runs:
            r = runs[-1][-1]
            if (g.font == r.font and abs(g.size - r.size) < 0.1 and g.color == r.color and g.render_mode == r.render_mode
                    and abs(g.bbox[1] - r.bbox[1]) < 0.5 * max(r.size, 1) and -r.size < g.bbox[0] - r.bbox[2] < 2 * r.size):
                runs[-1].append(g)
                continue
        runs.append([g])
    return runs


@check("text_contrast")
def text_contrast(ctx: CheckContext, rule) -> list[Finding]:
    th = ctx.thresholds
    scale = th["render_scale"]
    out = []
    for p in ctx.facts.pages:
        runs = [r for r in _runs(p) if r[0].size >= 4]
        if not runs:
            if p.image_coverage >= th["scanned_image_coverage"]:
                out.append(Finding("inconclusive", "Bildseite ohne Textschicht: Kontrast nicht messbar", M_R, page=p.index))
            continue
        arr = ctx.renderer.page_array(p.index, scale)
        fails = 0
        for r in runs:
            bb = (min(g.bbox[0] for g in r), min(g.bbox[1] for g in r), max(g.bbox[2] for g in r), max(g.bbox[3] for g in r))
            reg = arr[ctx.renderer.region(arr, bb, p.height, scale)]
            if reg.size == 0:
                continue
            bg = dominant_color(reg)
            invisible = r[0].render_mode in (3, 7)
            fg = r[0].color if (r[0].color is not None and not invisible) else extreme_color(reg, bg)
            ratio = contrast_ratio(fg, bg)
            size = r[0].size
            bold = bool(re.search(r"bold|black|heavy", r[0].font, re.I))
            large = size >= th["large_text_pt"] or (bold and size >= th["large_bold_text_pt"])
            need = th["contrast_large"] if large else th["contrast_normal"]
            text = "".join(g.text for g in r)
            if ratio + 1e-9 >= need:
                out.append(Finding("pass", f"{ratio:.2f}:1 ≥ {need}:1", M_R, page=p.index, evidence=text[:40]))
            else:
                fails += 1
                out.append(Finding("fail", f"Kontrast {ratio:.2f}:1 < {need}:1 ({'großer' if large else 'normaler'} Text, {size:.1f} pt)",
                                   M_R, page=p.index, evidence=f"{text[:60]!r} fg={_hex(fg)} bg={_hex(bg)}",
                                   hint="Text- oder Hintergrundfarbe anpassen."))
    if not out:
        out.append(Finding("not_applicable", "Kein sichtbarer Text", M_R))
    return out


def _hex(c) -> str:
    return "#" + "".join(f"{int(round(max(0, min(1, x)) * 255)):02x}" for x in c)


@check("nontext_contrast")
def nontext_contrast(ctx: CheckContext, rule) -> list[Finding]:
    th = ctx.thresholds
    scale = th["render_scale"]
    out = []
    for p in ctx.facts.pages:
        paths = [x for x in p.paints if x.kind == "path" and x.mcid is not None and
                 "Figure" in ctx.ancestors_roles(ctx.elem_of_mcid(p.index, x.mcid))]
        if not paths:
            continue
        arr = ctx.renderer.page_array(p.index, scale)
        for x in paths[:300]:
            color = x.stroke_color if x.stroke and x.stroke_color else x.fill_color
            if color is None:
                continue
            outer = arr[ctx.renderer.region(arr, x.bbox, p.height, scale, pad=4)]
            inner = ctx.renderer.region(arr, x.bbox, p.height, scale, pad=0)
            mask = np.ones(outer.shape[:2], dtype=bool)
            oy0 = max(0, int((p.height - x.bbox[3] - 4) * scale)); ox0 = max(0, int((x.bbox[0] - 4) * scale))
            mask[max(0, inner[0].start - oy0):max(0, inner[0].stop - oy0), max(0, inner[1].start - ox0):max(0, inner[1].stop - ox0)] = False
            ring = outer[mask] if mask.any() else outer.reshape(-1, 3)
            if ring.size == 0:
                continue
            bg = dominant_color(ring.reshape(-1, 1, 3))
            ratio = contrast_ratio(color, bg)
            ok = ratio + 1e-9 >= th["contrast_nontext"]
            # WCAG 1.4.11 gilt nur für Grafikteile, die zum Verständnis nötig sind – das ist nicht deterministisch entscheidbar
            out.append(Finding("pass" if ok else "inconclusive",
                               f"Grafikkontrast {ratio:.2f}:1 (Schwelle {th['contrast_nontext']}:1)" +
                               ("" if ok else "; ob dieser Grafikteil zum Verständnis nötig ist, ist manuell zu prüfen"), M_R,
                               page=p.index, evidence=f"Farbe {_hex(color)} vs. {_hex(bg)}"))
    if not out:
        out.append(Finding("not_applicable", "Keine Vektorgrafiken in Figure-Elementen", M_R))
    return out


BG_SCALE = 1.0


def _page_background(ctx: CheckContext, pi: int):
    try:
        arr = ctx.renderer.page_array(pi, BG_SCALE)
    except Exception:  # noqa: BLE001
        return None
    return dominant_color(arr[..., :3])


def _own_background(ctx: CheckContext, p, bb, page_bg) -> bool:
    """Die Fläche direkt um den Textlauf (2 pt Rand, ohne die Glyphen selbst gemittelt über die dominante Farbe)
    weicht deutlich (> 0,15 je Kanal) vom Seitenhintergrund ab."""
    try:
        arr = ctx.renderer.page_array(p.index, BG_SCALE)
    except Exception:  # noqa: BLE001
        return False
    reg = arr[ctx.renderer.region(arr, bb, p.height, BG_SCALE, pad=2)][..., :3]
    if reg.size == 0:
        return False
    bg = dominant_color(reg)
    return max(abs(a - b) for a, b in zip(bg, page_bg)) > 0.15


@check("color_only_candidates")
def color_only_candidates(ctx: CheckContext, rule) -> list[Finding]:
    glyphs = [g for p in ctx.facts.pages for g in p.glyphs if g.text.strip() and g.render_mode not in (3, 7) and not g.artifact]
    if not glyphs:
        return [Finding("not_applicable", "Kein Text", M)]
    body_color = Counter(g.color for g in glyphs).most_common(1)[0][0]
    body = ctx.body_size()
    out = []
    for p in ctx.facts.pages:
        page_bg = None  # v1.1.0 (ADR-0026): Hintergrund der Seite, nur bei Bedarf gerendert
        links = [a.rect for a in p.annots if a.subtype == "Link"]
        underlines = [x.bbox for x in p.paints if x.kind == "path" and (x.bbox[3] - x.bbox[1]) < 1.5]
        # v1.1.0 (ADR-0026): die häufigste Schriftfarbe der Seite ist deren Grundfarbe (weiße Schrift auf einer
        # farbigen Titelseite), keine Hervorhebung
        pc = Counter(g.color for g in p.glyphs if g.text.strip() and g.render_mode not in (3, 7) and not g.artifact)
        page_color = pc.most_common(1)[0][0] if pc else None
        for r in _runs(p):
            g0 = r[0]
            if g0.artifact or g0.render_mode in (3, 7) or g0.color is None or body_color is None:
                continue
            if max(abs(a - b) for a, b in zip(g0.color, body_color)) < 0.15 or sum(ch.isalpha() for ch in "".join(g.text for g in r)) < 2:
                continue
            bb = (min(g.bbox[0] for g in r), min(g.bbox[1] for g in r), max(g.bbox[2] for g in r), max(g.bbox[3] for g in r))
            cues = []
            if page_color is not None and g0.color == page_color and sum(pc.values()) >= 30:
                cues.append("Grundfarbe der Seite")
            if abs(g0.size - body) > 0.1 * body:
                cues.append("Schriftgröße")
            if re.search(r"bold|black|heavy|italic|oblique", g0.font, re.I):
                cues.append("Schriftschnitt")
            if any(overlap(bb, l) > 0 for l in links):
                cues.append("Link-Annotation")
            if any(u[1] <= bb[1] + 2 and u[1] >= bb[1] - 3 and u[0] < bb[2] and u[2] > bb[0] for u in underlines):
                cues.append("Unterstreichung")
            if not cues:
                # v1.1.0 (ADR-0026): Text auf eigener farbiger Fläche (Kasten, Balken, Bild) ist durch die Fläche
                # abgesetzt, nicht nur durch die Schriftfarbe (weiße Schrift auf Kästen, Erstsemester-Broschüre)
                if page_bg is None:
                    page_bg = _page_background(ctx, p.index)
                if page_bg is not None and _own_background(ctx, p, bb, page_bg):
                    cues.append("eigene Hintergrundfläche")
            text = "".join(g.text for g in r)
            if cues:
                out.append(Finding("pass", f"farbig, zusätzlich {', '.join(cues)}", M, page=p.index, evidence=text[:60]))
            else:
                out.append(Finding("inconclusive", "nur durch Farbe vom Fließtext abgesetzt: Bedeutung manuell/semantisch prüfen", M,
                                   page=p.index, evidence=f"{text[:60]!r} Farbe {_hex(g0.color)}"))
    if not out:
        out.append(Finding("not_applicable", "Kein farblich abgesetzter Text", M))
    return out


@check("orientation_not_forced")
def orientation_not_forced(ctx: CheckContext, rule) -> list[Finding]:
    out = []
    for p in ctx.facts.pages:
        vis = [g for g in p.glyphs if g.text.strip() and g.render_mode not in (3, 7)]
        if not vis:
            continue
        share = sum(1 for g in vis if g.upright) / len(vis)
        if share >= 0.5:
            out.append(Finding("pass", f"{share:.0%} des Texts in Anzeige aufrecht (/Rotate {p.rotation})", M, page=p.index))
        else:
            out.append(Finding("inconclusive", f"Text überwiegend gedreht dargestellt (/Rotate {p.rotation}); ob die Ausrichtung "
                               "inhaltlich nötig ist, ist manuell zu prüfen", M, page=p.index))
    if not out:
        out.append(Finding("not_applicable", "Kein Text", M))
    return out


# --- ADR-0017: /ActualText of a text block must reproduce its glyphs ------------------------------------------------
TEXT_BLOCK_ROLES = {"P", "H", "H1", "H2", "H3", "H4", "H5", "H6", "LBody", "Lbl", "Caption", "TD", "TH", "TOCI",
                    "BlockQuote"}


def _bare(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return "".join(ch for ch in s if not ch.isspace() and ch not in "-­‐‑")


@check("actual_text_matches_content")
def actual_text_matches_content(ctx: CheckContext, rule) -> list[Finding]:
    """An /ActualText on a text block replaces its glyphs for readers. It may add spaces, join hyphenated words or
    resolve ligatures, but it must not drop, add or reorder characters (e.g. letters of a neighbouring column or a
    rotated margin label pulled into the block)."""
    out = []
    for e in ctx.facts.elems:
        if not e.actual_text or ctx.role(e) not in TEXT_BLOCK_ROLES:
            continue
        glyphs = ctx.facts.elem_text(e.idx, 20000)
        if len(_bare(glyphs)) < 10:
            continue
        a, g = _bare(e.actual_text), _bare(glyphs)
        if a == g:
            out.append(Finding("pass", "ActualText entspricht dem Glyphentext (bis auf Leerraum, Trennstriche)", M,
                               element=ctx.path_of(e.idx)))
            continue
        i = next((k for k, (x, y) in enumerate(zip(a, g)) if x != y), min(len(a), len(g)))
        out.append(Finding("fail", f"ActualText weicht vom Glyphentext ab ({len(a)} gegen {len(g)} Zeichen ohne "
                                   f"Leerraum, erste Abweichung an Stelle {i})", M, element=ctx.path_of(e.idx),
                           evidence=f"ActualText „…{e.actual_text[max(0, i - 20):i + 30]}…“ / Glyphen „…{g[max(0, i - 15):i + 25]}…“"))
    if not out:
        return [Finding("not_applicable", "Keine Textblöcke mit ActualText", M)]
    return out
