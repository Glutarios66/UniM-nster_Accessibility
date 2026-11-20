"""Time one formula-stage component in a fresh process (as paddle_runner.py does) -> JSON on stdout.

usage: python fx_engine.py layout MODEL PDF PAGES [mkldnn]
       python fx_engine.py formula MODEL PDF BOXES.json [mkldnn]
"""
import json, os, sys, time
t0 = time.time()
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
import numpy as np
import pypdfium2 as pdfium
kind, model, pdf = sys.argv[1], sys.argv[2], sys.argv[3]
mk = len(sys.argv) > 5 and sys.argv[5] == "mkldnn"
doc = pdfium.PdfDocument(pdf)
out = {"kind": kind, "model": model, "mkldnn": mk}
if kind == "layout":
    from paddleocr import LayoutDetection
    t1 = time.time(); det = LayoutDetection(model_name=model, enable_mkldnn=mk); t_load = time.time() - t1
    pages = [int(p) for p in sys.argv[4].split(",")]
    t2 = time.time(); res = {}
    for pi in pages:
        img = np.array(doc[pi].render(scale=2.0).to_pil().convert("RGB"))[:, :, ::-1]
        w, h = doc[pi].get_size()
        boxes = []
        for r in det.predict(img, batch_size=1, layout_nms=True, threshold=0.5):
            for b in r["boxes"]:
                if b["label"] == "formula":
                    x0, y0, x1, y1 = [float(v) / 2.0 for v in b["coordinate"]]
                    boxes.append([round(x0, 1), round(h - y1, 1), round(x1, 1), round(h - y0, 1), round(float(b["score"]), 3)])
        res[str(pi)] = boxes
    out["formula_boxes"] = res
else:
    from paddleocr import FormulaRecognition
    kw = {} if not mk else {"enable_mkldnn": True}
    if len(sys.argv) > 5 and sys.argv[5] == "nomkldnn":
        kw = {"enable_mkldnn": False}
    t1 = time.time(); rec = FormulaRecognition(model_name=model, **kw); t_load = time.time() - t1
    boxes = json.load(open(sys.argv[4])); scale = 300 / 72.0
    t2 = time.time(); res = {}; renders = {}
    for k, b in boxes.items():
        pi = int(b["page"])
        if pi not in renders:
            renders[pi] = (doc[pi].render(scale=scale).to_pil().convert("RGB"), doc[pi].get_size()[1])
        img, h = renders[pi]
        x0, y0, x1, y1 = b["bbox"]; pad = 4
        crop = img.crop((max(0, (x0 - pad) * scale), max(0, (h - y1 - pad) * scale), (x1 + pad) * scale, (h - y0 + pad) * scale))
        res[k] = list(rec.predict(np.array(crop)[:, :, ::-1], batch_size=1))[0]["rec_formula"]
    out["latex"] = res
out["t"] = {"load": round(t_load, 2), "predict": round(time.time() - t2, 2), "total": round(time.time() - t0, 2)}
print(json.dumps(out, ensure_ascii=False))
