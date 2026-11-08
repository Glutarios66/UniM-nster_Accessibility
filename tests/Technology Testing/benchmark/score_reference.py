"""Struktur gegen fremd getaggte Referenz: Rollen-Makro-F1, Überschriften-F1, Lesereihenfolge.

Beide PDFs werden mit pdfeval.facts gelesen: Wörter in der Reihenfolge des Strukturbaums (Tiefensuche), je Wort die
Rolle des nächsten Blockelements. Rollen werden zu Klassen zusammengefasst. Ausgerichtet wird über die längsten
gemeinsamen Wortfolgen, deshalb zählen nur Wörter, die in beiden Bäumen vorkommen; Wörter, die nur in einem Baum
stehen, senken die Reihenfolge-Ähnlichkeit.

cd pdfeval && uv run python "../tests/Technology Testing/benchmark/score_reference.py" OUTPUT.pdf REFERENCE.pdf
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from pdfeval.facts import extract

WORD = re.compile(r"\w+", re.U)
CLASS = {"H": "heading", "H1": "heading", "H2": "heading", "H3": "heading", "H4": "heading", "H5": "heading", "H6": "heading",
         "Title": "heading", "P": "paragraph", "L": "list", "LI": "list", "Lbl": "list", "LBody": "list",
         "Table": "table", "TR": "table", "TH": "table", "TD": "table", "THead": "table", "TBody": "table", "TFoot": "table",
         "Figure": "figure", "Formula": "formula", "Caption": "caption", "Note": "note", "FENote": "note", "TOC": "toc", "TOCI": "toc",
         "BlockQuote": "paragraph"}
INLINE = {"Span", "Link", "Reference", "Quote", "Code", "Em", "Strong", "Sub", "Annot", "Ruby", "Warichu", "BibEntry", "Lbl"}


def tree_words(pdf: Path) -> list[tuple[str, str, str]]:
    """(wort, klasse, rolle) in Baumreihenfolge."""
    f = extract(pdf)
    if not f.has_struct_tree or not f.elems:
        return []
    texts = {p.index: p.mcid_text() for p in f.pages}
    out: list[tuple[str, str, str]] = []

    def rec(i: int, cls: str, role: str, depth: int) -> None:
        if depth > 300:
            return
        e = f.elems[i]
        r = e.role or e.raw_role
        if r == "Artifact":
            return
        if r in CLASS and (r not in INLINE or cls == "other"):
            cls, role = CLASS[r], r
        for k in e.kids:
            if k[0] == "mcid":
                for w in WORD.findall(texts.get(k[1], {}).get(k[2], "")):
                    out.append((w.lower(), cls, role))
            elif k[0] == "elem":
                rec(k[1], cls, role, depth + 1)
    for r in f.root_kids:
        rec(r, "other", "", 0)
    return out


def score(out_pdf: Path, ref_pdf: Path) -> dict:
    a, b = tree_words(out_pdf), tree_words(ref_pdf)
    if not a or not b:
        return {"words_output": len(a), "words_reference": len(b), "order": 0.0, "role_macro_f1": 0.0, "heading_f1": 0.0, "combined": 0.0}
    wa, wb = [x[0] for x in a], [x[0] for x in b]
    sm = SequenceMatcher(None, wa, wb, autojunk=False)
    order = sm.ratio()
    pairs = [(a[m.a + k], b[m.b + k]) for m in sm.get_matching_blocks() for k in range(m.size)]
    classes = sorted({x[1] for x in b} - {"other"})
    tp, fp, fn = defaultdict(int), defaultdict(int), defaultdict(int)
    for x, y in pairs:
        if x[1] == y[1]:
            tp[x[1]] += 1
        else:
            fp[x[1]] += 1
            fn[y[1]] += 1
    per = {}
    for c in classes:
        p = tp[c] / max(1, tp[c] + fp[c])
        r = tp[c] / max(1, tp[c] + fn[c])
        per[c] = round(2 * p * r / (p + r), 4) if p + r else 0.0
    # Überschriften über alle Wörter, auch ungepaarte: fehlende Überschrift zählt
    n_ha = sum(1 for x in a if x[1] == "heading")
    n_hb = sum(1 for x in b if x[1] == "heading")
    hit = sum(1 for x, y in pairs if x[1] == "heading" and y[1] == "heading")
    level = sum(1 for x, y in pairs if x[1] == "heading" and y[1] == "heading" and x[2] == y[2])
    h_p, h_r = hit / max(1, n_ha), hit / max(1, n_hb)
    macro = sum(per.values()) / max(1, len(per))
    return {"words_output": len(a), "words_reference": len(b), "aligned": len(pairs), "order": round(order, 4),
            "role_macro_f1": round(macro, 4), "role_f1": per, "heading_precision": round(h_p, 4), "heading_recall": round(h_r, 4),
            "heading_f1": round(2 * h_p * h_r / (h_p + h_r), 4) if h_p + h_r else 0.0,
            "heading_level_accuracy": round(level / hit, 4) if hit else None, "combined": round((order + macro) / 2, 4)}


if __name__ == "__main__":
    print(json.dumps(score(Path(sys.argv[1]), Path(sys.argv[2])), ensure_ascii=False))
