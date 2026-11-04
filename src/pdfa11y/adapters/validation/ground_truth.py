"""Ground-truth comparison for datasets that ship expected annotations.

Fixtures (fixtures/manifest.json) carry expected headings (in reading order),
language, number of lists/tables/figures.  Comparing the *output PDF's
structure tree* with them yields objective metrics (precision/recall of heading
texts, order agreement) that need no human reviewer and no LLM.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import pikepdf

from pdfa11y.adapters.validation.checks import CheckResult, CheckStatus
from pdfa11y.pdfutil import pdf_text


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s)).strip()


def extract_logical_structure(pdf_path: Path) -> dict[str, Any]:
    """Return headings (text, level), roles and language read back from the output PDF."""
    import pdfminer.high_level  # noqa: F401  (ensures pdfminer is importable)
    from pdfa11y.adapters.layout.grounded import iter_page_primitives

    # text per (page, mcid) from content streams (independent re-extraction)
    texts: dict[tuple[int, int], str] = {}
    for prims in iter_page_primitives(pdf_path):
        for g in prims.glyphs:
            if g.existing_mcid is not None and not g.in_artifact:
                key = (prims.index, g.existing_mcid)
                texts[key] = texts.get(key, "") + g.text
    out: dict[str, Any] = {"headings": [], "roles": {}, "lang": None, "sequence": []}
    with pikepdf.open(pdf_path) as pdf:
        out["lang"] = pdf_text(pdf.Root.get("/Lang")) or None
        page_index = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        root = pdf.Root.get("/StructTreeRoot")
        if root is None:
            return out

        def walk(node, pg, depth):
            if depth > 300 or not isinstance(node, pikepdf.Dictionary):
                return ""
            role = str(node.get("/S", "")).lstrip("/")
            out["roles"][role] = out["roles"].get(role, 0) + 1
            if "/Pg" in node:
                pg = page_index.get(node.Pg.objgen, pg)
            k = node.get("/K")
            kids = list(k) if isinstance(k, pikepdf.Array) else ([k] if k is not None else [])
            parts = []
            for kid in kids:
                if isinstance(kid, int) or (isinstance(kid, pikepdf.Object) and kid._type_code == pikepdf.ObjectType.integer):
                    parts.append(texts.get((pg, int(kid)), ""))
                elif isinstance(kid, pikepdf.Dictionary) and kid.get("/Type") == pikepdf.Name.MCR:
                    kpg = page_index.get(kid.Pg.objgen, pg) if "/Pg" in kid else pg
                    parts.append(texts.get((kpg, int(kid.MCID)), ""))
                elif isinstance(kid, pikepdf.Dictionary) and kid.get("/Type") != pikepdf.Name.OBJR:
                    parts.append(walk(kid, pg, depth + 1))
            text = " ".join(p for p in parts if p)
            if re.fullmatch(r"H[1-6]?", role):
                out["headings"].append({"text": text.strip(), "level": int(role[1]) if len(role) == 2 else None})
            if role in ("P", "H1", "H2", "H3", "H4", "H5", "H6", "LBody", "Caption", "TD", "TH"):
                out["sequence"].append(text.strip())
            return text

        k = root.get("/K")
        for kid in (list(k) if isinstance(k, pikepdf.Array) else [k] if k is not None else []):
            walk(kid, None, 0)
    return out


def _kendall_like(order: list[int]) -> float:
    """Fraction of concordant pairs in a list of ranks (1.0 = same order)."""
    n = len(order)
    if n < 2:
        return 1.0
    conc = sum(1 for i in range(n) for j in range(i + 1, n) if order[i] < order[j])
    return conc / (n * (n - 1) / 2)


def compare(pdf_path: Path, gt: dict[str, Any]) -> list[CheckResult]:
    s = extract_logical_structure(pdf_path)
    res: list[CheckResult] = []
    if "headings" in gt:
        exp = [_norm(h) for h in gt["headings"]]
        got = [_norm(h["text"]) for h in s["headings"]]
        matched_idx = []
        tp = 0
        used = set()
        for e in exp:
            best, bi = 0.0, None
            for i, g in enumerate(got):
                if i in used:
                    continue
                r = SequenceMatcher(None, e, g).ratio()
                if r > best:
                    best, bi = r, i
            if bi is not None and best >= 0.85:
                tp += 1
                used.add(bi)
                matched_idx.append(bi)
        prec = tp / len(got) if got else 0.0
        rec = tp / len(exp) if exp else 1.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        order = _kendall_like(matched_idx)
        st = CheckStatus.PASS if f1 >= 0.9 and order >= 0.95 else (CheckStatus.WARNING if f1 >= 0.6 else CheckStatus.FAIL)
        res.append(CheckResult(check_id="GT-headings", title="Headings match ground truth (text + order)",
                               requirement_ids=["PER-08", "OPE-06"], method="ground_truth:manifest", status=st,
                               severity="error" if st == CheckStatus.FAIL else "warning",
                               measured={"precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3),
                                         "order_concordance": round(order, 3), "expected": len(exp), "found": len(got)},
                               evidence=[f"found: {[h['text'][:40] for h in s['headings']][:8]}"]))
        res.append(CheckResult(check_id="GT-reading-order", title="Heading sequence order agrees with ground truth",
                               requirement_ids=["PER-09"], method="ground_truth:manifest",
                               status=CheckStatus.PASS if order >= 0.95 and rec >= 0.8 else CheckStatus.FAIL,
                               measured={"order_concordance": round(order, 3), "heading_recall": round(rec, 3)},
                               evidence=["proxy: order of ground-truth headings in the structure tree"]))
    if "lang" in gt:
        got = (s["lang"] or "").split("-")[0].lower()
        res.append(CheckResult(check_id="GT-lang", title="Document language matches ground truth", requirement_ids=["UND-01"],
                               method="ground_truth:manifest",
                               status=CheckStatus.PASS if got == gt["lang"] else CheckStatus.FAIL,
                               measured={"expected": gt["lang"], "found": s["lang"]}))
    for key, role, req in (("lists", "L", "PER-11"), ("tables", "Table", "PER-13"), ("figures", "Figure", "PER-01")):
        if key in gt:
            found = s["roles"].get(role, 0)
            exp = gt[key]
            st = CheckStatus.PASS if found == exp else CheckStatus.FAIL
            res.append(CheckResult(check_id=f"GT-{key}", title=f"Number of {role} elements matches ground truth",
                                   requirement_ids=[req], method="ground_truth:manifest", status=st,
                                   severity="error" if found < exp else "warning",
                                   measured={"expected": exp, "found": found}))
    return res
