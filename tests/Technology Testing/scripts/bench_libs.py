"""Technology test T1-T5 (library level): parsing, text extraction, OCR, language detection, rendering.

Run (isolated environment, project untouched): see run_all.sh. Writes results/T1..T5_*.json.
Test protocol: ../PROTOKOLL.md (test IDs, metrics, reference, decision rule).
"""

from __future__ import annotations

import io
import json
import os
import re
import statistics
import subprocess
import sys
import time
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parents[1] / "results"
DOCS = {"Erstsemester": ROOT / "Test Files" / "Informationen für Erstsemester.pdf",
        "gesamtmitdb2518": ROOT / "Test Files" / "gesamtmitdb2518.pdf"}
SAMPLE_PAGES = {"Erstsemester": [0, 7, 15, 23, 31], "gesamtmitdb2518": [0, 1, 2, 3]}
TESSDATA = os.environ.get("BENCH_TESSDATA")  # folder with deu + eng traineddata
WORD = re.compile(r"\w+", re.U)
REPEATS = 3


def words(t: str) -> list[str]:
    return [w.lower() for w in WORD.findall(t or "")]


def prf(pred: list[str], ref: list[str]) -> dict:
    p, r = Counter(pred), Counter(ref)
    inter = sum((p & r).values())
    prec = inter / max(1, sum(p.values()))
    rec = inter / max(1, sum(r.values()))
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4)}


def order_sim(pred: list[str], ref: list[str]) -> float:
    return round(SequenceMatcher(None, pred[:4000], ref[:4000], autojunk=False).ratio(), 4)


def timed(fn, repeats=REPEATS):
    ts, res = [], None
    for _ in range(repeats):
        t = time.perf_counter()
        res = fn()
        ts.append(time.perf_counter() - t)
    return res, round(statistics.median(ts), 4)


def save(name: str, data) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    print("->", OUT / name)


# ---------------------------------------------------------------------------
# T1 parsing
# ---------------------------------------------------------------------------


def t1_parsing():
    import pikepdf
    import pymupdf
    import pypdf

    def with_pikepdf(path):
        with pikepdf.open(path) as p:
            meta = p.open_metadata()
            fonts = {f.objgen for pg in p.pages for f in (pg.Resources.get("/Font") or {}).values() if f.is_indirect}
            return {"pages": len(p.pages), "version": str(p.pdf_version), "struct_tree": "/StructTreeRoot" in p.Root,
                    "lang": str(p.Root.get("/Lang", "")) or None, "title": meta.get("dc:title"), "fonts": len(fonts),
                    "access_struct_elems": True, "access_content_ops": True}

    def with_pypdf(path):
        r = pypdf.PdfReader(path)
        root = r.trailer["/Root"]
        fonts = set()
        for pg in r.pages:
            res = pg.get("/Resources") or {}
            for f in (res.get("/Font") or {}).values():
                fonts.add(getattr(f, "idnum", id(f)))
        return {"pages": len(r.pages), "version": r.pdf_header.replace("%PDF-", ""), "struct_tree": "/StructTreeRoot" in root,
                "lang": str(root.get("/Lang")) if root.get("/Lang") else None,
                "title": (r.metadata or {}).get("/Title"), "fonts": len(fonts),
                "access_struct_elems": True, "access_content_ops": True}

    def with_pymupdf(path):
        d = pymupdf.open(path)
        cat = d.pdf_catalog()
        st = d.xref_get_key(cat, "StructTreeRoot")[0] != "null"
        lang = d.xref_get_key(cat, "Lang")[1] or None
        fonts = {f[0] for i in range(len(d)) for f in d.get_page_fonts(i)}
        out = {"pages": len(d), "version": d.metadata.get("format", "").replace("PDF ", ""), "struct_tree": st,
               "lang": lang.strip("()") if lang else None, "title": d.metadata.get("title") or None, "fonts": len(fonts),
               "access_struct_elems": "low-level (xref only)", "access_content_ops": "no parser for operators"}
        d.close()
        return out

    res = {}
    for doc, path in DOCS.items():
        res[doc] = {}
        for name, fn in (("pikepdf", with_pikepdf), ("pypdf", with_pypdf), ("PyMuPDF", with_pymupdf)):
            try:
                out, t = timed(lambda: fn(str(path)))
                res[doc][name] = {"ok": True, "time_s": t, **out}
            except Exception as exc:
                res[doc][name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    save("T1_parsing.json", res)


# ---------------------------------------------------------------------------
# rendering helper + Apple Vision OCR (reference for T2)
# ---------------------------------------------------------------------------


def render(path, pi, dpi=200):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(path))
    img = doc[pi].render(scale=dpi / 72).to_pil().convert("RGB")
    doc.close()
    return img


def vision_ocr(img) -> str:
    from ocrmac import ocrmac
    res = ocrmac.OCR(img, recognition_level="accurate", language_preference=["de-DE", "en-US"]).recognize()
    # sort lines top-to-bottom, left-to-right (bbox: x, y, w, h normalized, origin bottom-left)
    res = sorted(res, key=lambda r: (-round(r[2][1] + r[2][3], 2), r[2][0]))
    return "\n".join(r[0] for r in res)


def tesseract_ocr(img, lang) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    env = dict(os.environ)
    if TESSDATA:
        env["TESSDATA_PREFIX"] = TESSDATA
    r = subprocess.run(["tesseract", "stdin", "stdout", "-l", lang, "--psm", "3"], input=buf.getvalue(),
                       capture_output=True, timeout=300, env=env)
    return r.stdout.decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# T2 text extraction
# ---------------------------------------------------------------------------


def extractors():
    import pdfplumber
    import pymupdf
    import pypdf
    import pypdfium2 as pdfium
    from pdfminer.high_level import extract_text

    def ex_pdfminer(path, pi):
        return extract_text(str(path), page_numbers=[pi])

    def ex_pdfplumber(path, pi):
        with pdfplumber.open(str(path)) as p:
            return p.pages[pi].extract_text() or ""

    def ex_pymupdf(path, pi):
        d = pymupdf.open(str(path))
        t = d[pi].get_text()
        d.close()
        return t

    def ex_pymupdf_sort(path, pi):
        d = pymupdf.open(str(path))
        t = d[pi].get_text(sort=True)
        d.close()
        return t

    def ex_pypdfium2(path, pi):
        d = pdfium.PdfDocument(str(path))
        tp = d[pi].get_textpage()
        t = tp.get_text_range()
        d.close()
        return t

    def ex_pypdf(path, pi):
        return pypdf.PdfReader(str(path)).pages[pi].extract_text() or ""

    return {"pdfminer.six (pdfa11y)": ex_pdfminer, "pdfplumber": ex_pdfplumber, "PyMuPDF": ex_pymupdf,
            "PyMuPDF sort=True": ex_pymupdf_sort, "pypdfium2": ex_pypdfium2, "pypdf": ex_pypdf}


def t2_text():
    res = {"reference": "Apple Vision OCR (ocrmac, accurate, de-DE/en-US) of the page rendered at 200 dpi", "docs": {}}
    refs = {}
    cached = OUT / "T2_reference_ocr.json"
    if cached.exists():  # the reference is computed once and kept with the results
        refs = {(k.split("#")[0], int(k.split("#")[1])): v for k, v in json.loads(cached.read_text(encoding="utf-8")).items()}
    for doc, path in DOCS.items():
        for pi in SAMPLE_PAGES[doc]:
            if (doc, pi) not in refs:
                refs[(doc, pi)] = vision_ocr(render(path, pi))
    (OUT / "T2_reference_ocr.json").write_text(json.dumps({f"{d}#{p}": t for (d, p), t in refs.items()}, ensure_ascii=False,
                                                          indent=1), encoding="utf-8")
    for doc, path in DOCS.items():
        res["docs"][doc] = {}
        for name, fn in extractors().items():
            rows = []
            for pi in SAMPLE_PAGES[doc]:
                try:
                    txt, t = timed(lambda: fn(path, pi))
                except Exception as exc:
                    rows.append({"page": pi + 1, "error": f"{type(exc).__name__}: {exc}"})
                    continue
                ref = words(refs[(doc, pi)])
                w = words(txt)
                if not w and not ref:
                    rows.append({"page": pi + 1, "empty": True, "time_s": t})
                    continue
                rows.append({"page": pi + 1, "time_s": t, "words": len(w), "ref_words": len(ref), **prf(w, ref),
                             "_w": w, "_ref": ref,
                             "order_similarity": order_sim(w, ref),
                             "unmapped": txt.count("(cid:") + txt.count("�"),
                             "pua": sum(1 for c in txt if 0xE000 <= ord(c) <= 0xF8FF)})
            ok = [r for r in rows if "error" not in r and not r.get("empty")]
            timed_rows = [r for r in rows if "error" not in r]
            # micro average over all words of the sampled pages (empty pages excluded)
            agg = prf([x for r in ok for x in r.pop("_w")], [x for r in ok for x in r.pop("_ref")]) if ok else {}
            agg["order_similarity"] = round(statistics.mean(r["order_similarity"] for r in ok), 4) if ok else None
            agg.update({"time_s_per_page": round(statistics.mean(r["time_s"] for r in timed_rows), 4) if timed_rows else None,
                        "empty_pages": sum(1 for r in rows if r.get("empty")),
                        "unmapped": sum(r["unmapped"] for r in ok), "pua": sum(r["pua"] for r in ok),
                        "errors": len(rows) - len(ok)})
            res["docs"][doc][name] = {"aggregate": agg, "pages": rows}
    save("T2_text_extraction.json", res)


# ---------------------------------------------------------------------------
# T3 OCR (ground truth: the PDF text layer of born-digital pages)
# ---------------------------------------------------------------------------


def t3_ocr():
    from pdfminer.high_level import extract_text
    engines = {"Tesseract 5.5 (eng)": lambda img: tesseract_ocr(img, "eng"),
               "Tesseract 5.5 (deu+eng)": lambda img: tesseract_ocr(img, "deu+eng"),
               "Apple Vision (ocrmac, accurate)": vision_ocr}
    res = {"ground_truth": "text layer of the born-digital page (pdfminer.six)", "dpi": 200, "docs": {}}
    for doc, path in DOCS.items():
        res["docs"][doc] = {}
        gts = {pi: words(extract_text(str(path), page_numbers=[pi])) for pi in SAMPLE_PAGES[doc]}
        imgs = {pi: render(path, pi) for pi in SAMPLE_PAGES[doc]}
        for name, fn in engines.items():
            rows = []
            for pi in SAMPLE_PAGES[doc]:
                if not gts[pi]:
                    continue
                txt, t = timed(lambda: fn(imgs[pi]), repeats=1)
                w = words(txt)
                rows.append({"page": pi + 1, "time_s": t, "words": len(w), "gt_words": len(gts[pi]), **prf(w, gts[pi]),
                             "umlaut_words_found": _umlauts(w, gts[pi])})
            agg = {k: round(statistics.mean(r[k] for r in rows), 4) for k in ("precision", "recall", "f1", "time_s")}
            agg["umlaut_recall"] = round(sum(r["umlaut_words_found"][0] for r in rows) /
                                         max(1, sum(r["umlaut_words_found"][1] for r in rows)), 4)
            res["docs"][doc][name] = {"aggregate": agg, "pages": rows}
    save("T3_ocr.json", res)


def _umlauts(pred, gt):
    g = Counter(w for w in gt if re.search(r"[äöüß]", w))
    p = Counter(pred)
    return [sum(min(c, p[w]) for w, c in g.items()), sum(g.values())]


# ---------------------------------------------------------------------------
# T4 language detection
# ---------------------------------------------------------------------------


def t4_segments():
    """Sample text segments for manual labelling (labels: results/T4_labels.json, written by hand)."""
    import pymupdf
    segs = []
    for doc, path in DOCS.items():
        d = pymupdf.open(str(path))
        blocks = []
        for pi in range(len(d)):
            for b in d[pi].get_text("blocks"):
                t = " ".join(b[4].split())
                if len(t.split()) >= 6:
                    blocks.append((pi + 1, t))
        d.close()
        step = max(1, len(blocks) // 30)
        for k, (pi, t) in enumerate(blocks[::step][:30]):
            segs.append({"id": f"{doc}-{k:02d}", "doc": doc, "page": pi, "text": t[:400]})
    save("T4_segments.json", segs)


def t4_candidates():
    """Second, targeted sample: every block (>= 4 words) that at least one detector does NOT classify as German.
    Labelled by hand like the random sample (T4_labels.json)."""
    import pymupdf
    from langdetect import DetectorFactory, detect
    from lingua import LanguageDetectorBuilder

    from pdfa11y.adapters.enrich.langdetect import detect_language
    DetectorFactory.seed = 0
    lin = LanguageDetectorBuilder.from_all_languages().build()
    segs = json.loads((OUT / "T4_segments.json").read_text(encoding="utf-8"))
    have = {s["text"][:400] for s in segs}
    extra = []
    for doc, path in DOCS.items():
        d = pymupdf.open(str(path))
        for pi in range(len(d)):
            for b in d[pi].get_text("blocks"):
                t = " ".join(b[4].split())[:400]
                if len(t.split()) < 4 or t in have:
                    continue
                preds = set()
                try:
                    preds.add(detect(t))
                except Exception:
                    pass
                r = lin.detect_language_of(t)
                preds.add(r.iso_code_639_1.name.lower() if r else None)
                preds.add(detect_language(t)[0])
                if preds - {"de"}:
                    extra.append({"id": f"{doc}-x{len(extra):02d}", "doc": doc, "page": pi + 1, "text": t, "sample": "targeted"})
                    have.add(t)
        d.close()
    for s in segs:
        s.setdefault("sample", "random")
    save("T4_segments.json", segs + extra[:40])


def t4_language():
    from langdetect import DetectorFactory, detect
    from lingua import Language, LanguageDetectorBuilder

    from pdfa11y.adapters.enrich.langdetect import detect_language
    DetectorFactory.seed = 0
    langs = [Language.GERMAN, Language.ENGLISH, Language.FRENCH, Language.SPANISH, Language.ITALIAN, Language.DUTCH,
             Language.TURKISH, Language.PORTUGUESE]
    lingua = LanguageDetectorBuilder.from_languages(*langs).build()
    lingua_all = LanguageDetectorBuilder.from_all_languages().build()
    iso = {Language.GERMAN: "de", Language.ENGLISH: "en"}

    def lingua_code(det, t):
        r = det.detect_language_of(t)
        return r.iso_code_639_1.name.lower() if r else None

    dets = {"pdfa11y stopwords": lambda t: detect_language(t)[0],
            "langdetect 1.0.9": lambda t: detect(t),
            "lingua 2.2 (8 languages)": lambda t: lingua_code(lingua, t),
            "lingua 2.2 (75 languages)": lambda t: lingua_code(lingua_all, t)}
    _ = iso
    segs = json.loads((OUT / "T4_segments.json").read_text(encoding="utf-8"))
    labels = json.loads((OUT / "T4_labels.json").read_text(encoding="utf-8"))
    res = {"segments": len(segs), "labels": "manual (T4_labels.json)", "detectors": {}}
    for name, fn in dets.items():
        rows, t0 = [], time.perf_counter()
        for s in segs:
            try:
                pred = fn(s["text"])
            except Exception:
                pred = None
            rows.append({"id": s["id"], "gold": labels[s["id"]], "pred": pred})
        dt = time.perf_counter() - t0
        scored = [r for r in rows if r["gold"] in ("de", "en")]
        acc = sum(r["pred"] == r["gold"] for r in scored) / max(1, len(scored))
        en = [r for r in scored if r["gold"] == "en"]
        res["detectors"][name] = {"accuracy": round(acc, 4), "n": len(scored),
                                  "english_recall": round(sum(r["pred"] == "en" for r in en) / max(1, len(en)), 4),
                                  "n_english": len(en), "no_answer": sum(r["pred"] is None for r in scored),
                                  "time_ms_per_segment": round(dt / max(1, len(segs)) * 1000, 3),
                                  "errors": [r for r in scored if r["pred"] != r["gold"]]}
    save("T4_language.json", res)


# ---------------------------------------------------------------------------
# T5 rendering
# ---------------------------------------------------------------------------


def t5_render():
    import numpy as np
    import pymupdf
    import pypdfium2 as pdfium
    res = {"dpi": 150, "docs": {}}
    for doc, path in DOCS.items():
        rows = []
        for pi in SAMPLE_PAGES[doc]:
            def r_pdfium():
                d = pdfium.PdfDocument(str(path))
                im = d[pi].render(scale=150 / 72).to_pil().convert("RGB")
                d.close()
                return im

            def r_mupdf():
                d = pymupdf.open(str(path))
                pm = d[pi].get_pixmap(dpi=150)
                from PIL import Image
                im = Image.frombytes("RGB", (pm.width, pm.height), pm.samples)
                d.close()
                return im
            a, ta = timed(r_pdfium)
            b, tb = timed(r_mupdf)
            if a.size != b.size:
                b = b.resize(a.size)
            x, y = np.asarray(a, dtype=np.int16), np.asarray(b, dtype=np.int16)
            diff = np.abs(x - y).max(axis=2)
            rows.append({"page": pi + 1, "pypdfium2_s": ta, "pymupdf_s": tb, "size": list(a.size),
                         "pixels_diff_gt24": round(float((diff > 24).mean()), 5), "mean_abs_diff": round(float(diff.mean()), 3)})
        res["docs"][doc] = {"pages": rows,
                            "pypdfium2_s_per_page": round(statistics.mean(r["pypdfium2_s"] for r in rows), 4),
                            "pymupdf_s_per_page": round(statistics.mean(r["pymupdf_s"] for r in rows), 4),
                            "pixels_diff_gt24_mean": round(statistics.mean(r["pixels_diff_gt24"] for r in rows), 5)}
    save("T5_rendering.json", res)


if __name__ == "__main__":
    steps = {"t1": t1_parsing, "t2": t2_text, "t3": t3_ocr, "t4seg": t4_segments, "t4cand": t4_candidates, "t4": t4_language, "t5": t5_render}
    for a in sys.argv[1:]:
        print("==", a)
        steps[a]()
