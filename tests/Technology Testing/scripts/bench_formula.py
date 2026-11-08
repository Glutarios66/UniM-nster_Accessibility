"""T9 formula recognition: formula image -> LaTeX, compared with hand-written ground truth.

Input: crops of the five equation images on page 6 of "Test Files/GPT.pdf" (300 dpi page render, Figure boxes of
the pdfa11y baseline) and results/T9_formula_ground_truth.json.

python bench_formula.py crops OUT_DIR                     (project env: renders the crops)
python bench_formula.py run TOOL CROPS_DIR OUT.json       (inside the tool's isolated env; TOOL = pix2tex | paddle | docling)
python bench_formula.py vlm CROPS_DIR OUT.json MODEL      (project env, uniGPT via the pdfa11y AI gateway)
python bench_formula.py score OUT.json [...]              (stdlib + latex2mathml if available)
"""

from __future__ import annotations

import json
import re
import sys
import time
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE.parent / "results"
GT = RES / "T9_formula_ground_truth.json"
# Figure boxes (PDF points, origin bottom-left) of the equation images on page 6 (index 5)
BOXES = {"f1": (64, 598, 193, 644), "f2": (64, 527, 213, 573), "f3": (64, 456, 154, 502),
         "f4": (64, 385, 254, 431), "f5": (64, 299, 384, 360)}


def crops(out_dir: str) -> None:
    import pypdfium2 as pdfium
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    page = pdfium.PdfDocument(str(HERE.parents[2] / "Test Files" / "GPT.pdf"))[5]
    _, h = page.get_size()
    sc = 300 / 72
    img = page.render(scale=sc).to_pil().convert("RGB")
    for k, (x0, y0, x1, y1) in BOXES.items():
        img.crop(((x0 - 4) * sc, (h - y1 - 4) * sc, (x1 + 4) * sc, (h - y0 + 4) * sc)).save(out / f"{k}.png")


def _images(d: str) -> list[Path]:
    return sorted(Path(d).glob("f*.png"))


def run(tool: str, d: str, out: str) -> None:
    from importlib.metadata import version
    from PIL import Image
    res: dict = {"tool": tool, "items": {}}
    t0 = time.perf_counter()
    if tool == "pix2tex":
        from pix2tex.cli import LatexOCR
        model = LatexOCR()
        res["version"] = version("pix2tex")
        t_load = time.perf_counter() - t0
        for p in _images(d):
            t = time.perf_counter()
            res["items"][p.stem] = {"latex": model(Image.open(p)), "s": round(time.perf_counter() - t, 2)}
    elif tool == "paddle":
        from paddleocr import FormulaRecognition
        model = FormulaRecognition(model_name="PP-FormulaNet_plus-M")
        res["version"] = f"paddleocr {version('paddleocr')} PP-FormulaNet_plus-M"
        t_load = time.perf_counter() - t0
        for p in _images(d):
            t = time.perf_counter()
            r = list(model.predict(str(p), batch_size=1))[0]
            res["items"][p.stem] = {"latex": r["rec_formula"], "s": round(time.perf_counter() - t, 2)}
    elif tool == "docling":
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, ImageFormatOption, PdfFormatOption
        opts = PdfPipelineOptions(do_ocr=False, do_table_structure=False, do_formula_enrichment=True)
        conv = DocumentConverter(format_options={InputFormat.IMAGE: ImageFormatOption(pipeline_options=opts),
                                                 InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
        res["version"] = f"docling {version('docling')} (CodeFormula enrichment)"
        t_load = time.perf_counter() - t0
        for p in _images(d):
            t = time.perf_counter()
            doc = conv.convert(str(p)).document
            formulas = [it.text for it in doc.texts if str(getattr(it, "label", "")).endswith("formula")]
            others = [f"{getattr(it, 'label', '?')}: {it.text}" for it in doc.texts if it.text and it.text not in formulas]
            res["items"][p.stem] = {"latex": " ".join(formulas), "s": round(time.perf_counter() - t, 2),
                                    "note": "; ".join(others)[:200] if not formulas else None}
    else:
        raise SystemExit(f"unknown tool {tool}")
    res["load_s"] = round(t_load, 2)
    Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


VLM_SYSTEM = ("You transcribe images of mathematical formulas. Return the formula exactly as shown, as LaTeX "
              "(no surrounding $ signs, no \\[ \\]), and a short spoken English description a screen reader could read. "
              "Do not solve or simplify the formula. Use only ASCII LaTeX commands (\\int, \\pi, \\sin, \\frac, \\det, "
              "\\mid), never Unicode math symbols, and keep the variable names exactly as printed. In the JSON string every "
              "backslash must be escaped (\\\\frac).")


def fix_json_escapes(s: str) -> str:
    """Repair LaTeX that lost its backslash to JSON escapes (\\f -> form feed in "\\frac", \\t in "\\text")."""
    return (s.replace("\x0c", "\\f").replace("\t", "\\t").replace("\x08", "\\b").replace("\r", "\\r"))


VLM_SCHEMA = {"type": "object", "properties": {"latex": {"type": "string"}, "spoken": {"type": "string"}},
              "required": ["latex", "spoken"]}


def vlm(d: str, out: str, model: str) -> None:
    import os
    from pydantic import BaseModel
    os.environ["PDFA11Y_VLM_MODEL"] = model
    from pdfa11y.infrastructure.settings import get_settings
    get_settings()  # loads the git-ignored .env (UNIGPT_API_KEY)
    from pdfa11y.adapters.ai.base import AIImage, AIRequest
    from pdfa11y.adapters.ai.gateway import AIGateway

    class Out(BaseModel):
        latex: str
        spoken: str
    gw = AIGateway(allow_external=True)
    res: dict = {"tool": f"vlm:{model}", "version": model, "items": {}}
    for p in _images(d):
        req = AIRequest(purpose="formula_latex", system=VLM_SYSTEM, user_text="Transcribe this formula.",
                        schema=VLM_SCHEMA, images=[AIImage(p.read_bytes())], max_tokens=800, prompt_version="2")
        t = time.perf_counter()
        o, resp = gw.call("vlm", req, Out, stage="bench")
        res["items"][p.stem] = {"latex": fix_json_escapes(o.latex), "spoken": o.spoken,
                                "s": round(time.perf_counter() - t, 2)}
    res["spent"] = gw.spent()
    res["load_s"] = 0.0
    Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


def norm(s: str) -> str:
    s = s.strip().strip("$").strip()
    s = re.sub(r"\\[,;:!]", "", s)  # spacing commands
    s = re.sub(r"\\(displaystyle|textstyle|limits|left|right|quad|qquad)(?![a-zA-Z])", "", s)
    s = re.sub(r"\\begin\{array\}\{[a-z]*\}(.*)\\end\{array\}", r"\1", s)  # one-cell array wrapper
    s = re.sub(r"\\(mathrm|mathit|operatorname|text|mathbf)\s*\{([^{}]*)\}", lambda m: (
        "\\" + m.group(2) if m.group(2) in ("det", "sin", "cos", "log", "exp", "lim") else m.group(2)), s)
    s = re.sub(r"\\[dt]frac", r"\\frac", s)
    s = re.sub(r"\\(mid|vert)(?![a-zA-Z])|\\lvert|\\rvert", "|", s)
    s = s.replace("~", "")
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"[{}]", "", s)  # braces: grouping only (structure is still visible through \frac, ^, _)
    return s


def score(files: list[str]) -> list[dict]:
    gt = json.loads(GT.read_text(encoding="utf-8"))
    try:
        import latex2mathml.converter as l2m
    except ImportError:
        l2m = None
    rows = []
    for f in files:
        r = json.loads(Path(f).read_text(encoding="utf-8"))
        items = []
        for k, ref in gt.items():
            got = (r["items"].get(k) or {}).get("latex", "")
            ok_mathml = None
            if l2m is not None and got:
                try:
                    l2m.convert(got)
                    ok_mathml = True
                except Exception:
                    ok_mathml = False
            items.append({"id": k, "latex": got, "exact": norm(got) == norm(ref),
                          "similarity": round(SequenceMatcher(None, norm(got), norm(ref)).ratio(), 3),
                          "mathml_ok": ok_mathml, "s": (r["items"].get(k) or {}).get("s")})
        row = {"tool": r["tool"], "version": r.get("version"), "load_s": r.get("load_s"), "spent": r.get("spent"),
               "exact": sum(i["exact"] for i in items), "n": len(items),
               "similarity": round(sum(i["similarity"] for i in items) / len(items), 3),
               "s_per_formula": round(sum(i["s"] or 0 for i in items) / len(items), 2), "items": items}
        rows.append(row)
        print(f"{row['tool']:32s} exact {row['exact']}/{row['n']}  sim {row['similarity']:.3f}  {row['s_per_formula']} s/formula")
        for i in items:
            print(f"    {i['id']} {'OK ' if i['exact'] else '   '} {i['similarity']:.2f}  {i['latex']}")
    return rows


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "crops":
        crops(a[1])
    elif a[0] == "run":
        run(a[1], a[2], a[3])
    elif a[0] == "vlm":
        vlm(a[1], a[2], a[3])
    elif a[0] == "score":
        rows = score(a[1:])
        (RES / "T9_formula.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
