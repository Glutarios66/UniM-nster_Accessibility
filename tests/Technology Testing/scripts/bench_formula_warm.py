from __future__ import annotations

import json
import platform
import resource
import sys
import time
from importlib.metadata import version
from pathlib import Path


def _rss_mb() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(r / 2**20 if platform.system() == "Darwin" else r / 1024, 1)


def docling(formula: str, device: str, pdf: str, page: int, out: str) -> None:
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    t0 = time.perf_counter()
    opts = PdfPipelineOptions(do_ocr=False, do_table_structure=False, do_formula_enrichment=(formula == "on"),
                              accelerator_options=AcceleratorOptions(
                                  device=AcceleratorDevice.CPU if device == "cpu" else AcceleratorDevice.AUTO))
    conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
    conv.initialize_pipeline(InputFormat.PDF)
    res = {"tool": "docling-pdf", "version": f"docling {version('docling')}", "formula_enrichment": formula,
           "device": device, "load_s": round(time.perf_counter() - t0, 2), "rss_after_load_mb": _rss_mb(), "runs": []}
    items = {}
    for i in range(4):
        t = time.perf_counter()
        doc = conv.convert(pdf, page_range=(page, page)).document
        res["runs"].append(round(time.perf_counter() - t, 2))
        if i == 0:
            fs = [it for it in doc.texts if str(it.label).endswith("formula") and it.prov[0].bbox.l < 400]
            fs.sort(key=lambda it: -it.prov[0].bbox.t)
            items = {f"f{k}": {"latex": it.text} for k, it in enumerate(fs, 1)}
            res["formulas_found"] = len([it for it in doc.texts if str(it.label).endswith("formula")])
    res.update(first_s=res["runs"][0], warm_s=res["runs"][1:], peak_rss_mb=_rss_mb(), items=items)
    json.dump(res, open(out, "w"), indent=1)


def paddle(crops: str, out: str) -> None:
    from paddleocr import FormulaRecognition

    t0 = time.perf_counter()
    model = FormulaRecognition(model_name="PP-FormulaNet_plus-M")
    res = {"tool": "pp-formulanet", "version": f"paddleocr {version('paddleocr')} PP-FormulaNet_plus-M",
           "device": "cpu", "load_s": round(time.perf_counter() - t0, 2), "rss_after_load_mb": _rss_mb(), "runs": []}
    images = sorted(Path(crops).glob("f*.png"))
    items = {}
    for i in range(4):
        t = time.perf_counter()
        for p in images:
            r = list(model.predict(str(p), batch_size=1))[0]
            if i == 0:
                items[p.stem] = {"latex": r["rec_formula"]}
        res["runs"].append(round(time.perf_counter() - t, 2))
    res.update(first_s=res["runs"][0], warm_s=res["runs"][1:], peak_rss_mb=_rss_mb(), items=items)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "docling":
        docling(a[1], a[2], a[3], int(a[4]), a[5])
    elif a[0] == "paddle":
        paddle(a[1], a[2])
    else:
        sys.exit(__doc__)
