"""Navigationsprofil: Zählung, Schutzregeln (anderes Dokument, Bereiche), Linkziele korrekt/falsch."""

from __future__ import annotations

from pathlib import Path

import pikepdf

from pdfeval.catalog import load_scoring
from pdfeval.checks.base import CheckContext
from pdfeval.facts import extract
from pdfeval.navigation import _words, navigation_profile
from pdfeval.validation.builder import build

SPEC = {"content": [
    {"kind": "heading", "level": 1, "text": "1 Einleitung"},
    {"kind": "paragraph", "text": "Wie in Kapitel 2 beschrieben und in Abbildung 1 gezeigt, ist der Ablauf fest. "
                                  "Vgl. Kapitel 2 des Antrags. Siehe Kap.6 - 7 sowie https://www.uni-muenster.de/ ."},
    {"kind": "heading", "level": 1, "text": "2 Methodik"},
    {"kind": "figure", "caption": "Abbildung 1: Ablauf der Methodik."},
    {"kind": "paragraph", "text": "Zurück zu Kapitel 1."},
]}


def _profile(p: Path):
    f = extract(p)
    cfg = load_scoring()
    return navigation_profile(f, CheckContext(facts=f, thresholds=cfg.thresholds, sampling=cfg.sampling).role), f


def _add_link(src: Path, dst: Path, word: str, nth: int, target_page: int) -> Path:
    f = extract(src)
    ws = [w for p in f.pages for w in _words(p.glyphs, p.index) if w.text.startswith(word)]
    w = ws[nth]
    with pikepdf.open(src) as pdf:
        page = pdf.pages[w.page]
        mb = [float(x) for x in page.obj.MediaBox]
        r = [w.bbox[0] + mb[0], w.bbox[1] + mb[1], w.bbox[2] + mb[0], w.bbox[3] + mb[1]]
        a = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Rect=r,
                                                 Border=[0, 0, 0], A=pikepdf.Dictionary(
                                                     S=pikepdf.Name.GoTo, D=[pdf.pages[target_page].obj, pikepdf.Name.Fit])))
        if "/Annots" not in page.obj:
            page.obj.Annots = pdf.make_indirect(pikepdf.Array())
        page.obj.Annots.append(a)
        pdf.save(dst)
    return dst


def test_counts_and_guards(tmp_path):
    p = build(SPEC, tmp_path / "nav.pdf")
    n, _ = _profile(p)
    xr = n["cross_references"]
    # erkannt: Kapitel 2, Abbildung 1, Kapitel 2 des Antrags, Kap.6 - 7, Kapitel 1  (Caption „Abbildung 1:“ ist Ziel)
    assert xr["detected"] == 5, n
    assert xr["resolvable"] == 3 and xr["not_resolvable"] == 2 and xr["linked"] == 0
    assert n["urls"]["detected"] == 1 and n["urls"]["linked"] == 0
    assert any("Kapitel 2" in x for x in n["unlinked_examples"]) and n["informative"] is True


def test_linked_correct_and_wrong_target(tmp_path):
    p = build(SPEC, tmp_path / "nav.pdf")
    n0, f = _profile(p)
    pages = f.n_pages
    ok = _add_link(p, tmp_path / "ok.pdf", "Abbildung", 0, 0)          # Abbildung 1 steht auf derselben Seite
    n1, _ = _profile(ok)
    assert n1["cross_references"]["linked"] == 1 and n1["cross_references"]["correct_target"] == 1
    if pages > 1:
        bad = _add_link(p, tmp_path / "bad.pdf", "Abbildung", 0, pages - 1)
        n2, _ = _profile(bad)
        assert n2["cross_references"]["correct_target"] == 0 and n2["wrong_target_examples"]


def test_navigation_is_not_part_of_scores(tmp_path):
    from pdfeval.runner import evaluate
    p = build(SPEC, tmp_path / "nav.pdf")
    rep = evaluate(p, use_verapdf=False)
    assert rep.navigation["informative"] is True
    ids = {q.id for q in rep.requirements}
    assert len(ids) == 43  # Navigationsprofil fügt keine Anforderung hinzu


def test_same_url_normalisation():
    from pdfeval.navigation import _same_url
    assert _same_url("mailto:siz%40uni-muenster.de?subject=", "mailto:siz@uni-muenster.de")
    assert _same_url("http://www.uni-muenster.de/ZSB/", "www.uni-muenster.de/ZSB")
    assert not _same_url("http://ww.uni-muenster.de/ZLB", "www.uni-muenster.de/ZLB")
