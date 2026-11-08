"""Fachmetriken: OCR gegen den Text der Digitalfassung, Formeln gegen die T9-Referenz.

uv run python score_special.py  ->  results/ocr.json, results/formula.json
"""
from __future__ import annotations

import collections, json, re, sys
from pathlib import Path

import pypdfium2 as pdfium
import yaml

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
RUNS = ROOT / "var/bench/runs"
DOCS = {d["id"]: d for d in yaml.safe_load((HERE / "corpus.yaml").read_text(encoding="utf-8"))["documents"]}
WORD = re.compile(r"\w+", re.U)
UML = re.compile("[äöüÄÖÜß]")


def words(pdf: Path) -> list[str]:
    out = []
    doc = pdfium.PdfDocument(str(pdf))
    for i in range(len(doc)):
        out += [w.lower() for w in WORD.findall(doc[i].get_textpage().get_text_bounded())]
    return out


def ocr() -> list[dict]:
    rows = []
    for rd in sorted(RUNS.glob("*/scan_*")):
        pdf = rd / "remediated.pdf"
        doc = re.sub(r"_r\d+$", "", rd.name)
        if not pdf.exists() or doc not in DOCS:
            rows.append({"config": rd.parent.name, "doc": rd.name, "error": "no output"})
            continue
        ref = collections.Counter(words(ROOT / "Test Files" / DOCS[doc]["text_from"]))
        got = collections.Counter(words(pdf))
        tp = sum((ref & got).values())
        p, r = tp / max(1, sum(got.values())), tp / max(1, sum(ref.values()))
        ru = collections.Counter({k: v for k, v in ref.items() if UML.search(k)})
        rows.append({"config": rd.parent.name, "doc": rd.name, "type": DOCS[doc]["type"], "words_ref": sum(ref.values()), "precision": round(p, 4), "recall": round(r, 4),
                     "f1": round(2 * p * r / (p + r), 4) if p + r else 0, "umlaut_recall": round(sum((ru & got).values()) / max(1, sum(ru.values())), 4)})
    (HERE / "results/ocr.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return rows


def formula() -> list[dict]:
    sys.path.insert(0, str(HERE.parent / "scripts"))
    import bench_formula as bf
    gt = json.loads(bf.GT.read_text(encoding="utf-8"))
    refs = {bf.norm(v) for v in gt.values()}
    rows = []
    for rd in sorted(list(RUNS.glob("*/gpt")) + list(RUNS.glob("*/gpt_r*")) + list(RUNS.glob("*/gpt_pdf20"))):
        p = rd / "ir.json"
        if not p.exists() or rd.parent.name == "c_original":
            continue
        ir = json.loads(p.read_text(encoding="utf-8"))
        els = ir["elements"].values() if isinstance(ir["elements"], dict) else ir["elements"]
        fs = [e for e in els if e.get("role") == "Formula"]
        lat = [bf.norm((e.get("attributes") or {}).get("latex") or "") for e in fs]
        rows.append({"config": rd.parent.name, "doc": rd.name, "formula_elements": len(fs), "with_latex": sum(1 for x in lat if x),
                     "with_alt": sum(1 for e in fs if e.get("alt")), "inline": sum(1 for e in fs if (e.get("attributes") or {}).get("inline_formula")),
                     "exact_vs_t9": sum(1 for x in refs if x in lat), "t9_n": len(refs),
                     "disagreements": sum(1 for e in fs if ((e.get("attributes") or {}).get("formula_check") or {}).get("agree") is False)})
    (HERE / "results/formula.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return rows


if __name__ == "__main__":
    for r in ocr():
        print(r)
    for r in formula():
        print(r)
