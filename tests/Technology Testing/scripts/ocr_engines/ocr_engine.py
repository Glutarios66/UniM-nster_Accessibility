"""Run one OCR engine on pages of a PDF (fresh process, like the pipeline) -> JSON on stdout.

usage: python ocr_engine.py ENGINE PDF PAGES DPI
ENGINE: tesseract | tesseract-par<N> | paddle:<det>:<rec>[:<limit_side_len>] | rapidocr
PAGES: "all" or "0,3"
"""
import json, os, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

t0 = time.time()
engine, pdf, pages_arg, dpi = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
import numpy as np
import pypdfium2 as pdfium

doc = pdfium.PdfDocument(pdf)
pages = list(range(len(doc))) if pages_arg == "all" else [int(x) for x in pages_arg.split(",")]
t_import = time.time() - t0
out = {"engine": engine, "pages": {}}

t1 = time.time()
imgs = {i: doc[i].render(scale=dpi / 72).to_pil().convert("RGB") for i in pages}
t_render = time.time() - t1

if engine.startswith("tesseract"):
    workers = int(engine.split("par")[1]) if "par" in engine else 1
    tess = os.environ.get("TESSERACT_BIN", "tesseract")
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, OMP_THREAD_LIMIT="1") if workers > 1 else dict(os.environ)

    def one(i):
        png = os.path.join(tmp, f"p{i}.png"); imgs[i].save(png)
        r = subprocess.run([tess, png, "stdout", "-l", "deu+eng", "--psm", "3"], capture_output=True, text=True, env=env)
        return i, r.stdout
    t2 = time.time(); t_load = 0.0
    with ThreadPoolExecutor(workers) as ex:
        for i, txt in ex.map(one, pages):
            out["pages"][str(i)] = txt
    t_rec = time.time() - t2
    out["version"] = subprocess.run([tess, "--version"], capture_output=True, text=True).stdout.split("\n")[0]
elif engine.startswith("paddle:"):
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    parts = engine.split(":")
    det, rec = parts[1], parts[2]
    kw = {}
    if len(parts) > 3:
        kw = {"text_det_limit_side_len": int(parts[3]), "text_det_limit_type": "max"}
    from paddleocr import PaddleOCR
    t2 = time.time()
    eng = PaddleOCR(text_detection_model_name=det, text_recognition_model_name=rec, use_doc_orientation_classify=False,
                    use_doc_unwarping=False, use_textline_orientation=False,
                    enable_mkldnn=os.environ.get("OCR_MKLDNN") == "1", **kw)
    t_load = time.time() - t2
    t3 = time.time()
    for i in pages:
        res = eng.predict(np.array(imgs[i])[:, :, ::-1])
        out["pages"][str(i)] = "\n".join(t for r in res for t in r["rec_texts"])
    t_rec = time.time() - t3
    from importlib.metadata import version
    out["version"] = "paddleocr " + version("paddleocr")
elif engine == "easyocr":
    import easyocr
    t2 = time.time()
    eng = easyocr.Reader(["de", "en"], gpu=False, model_storage_directory=os.environ.get("EASYOCR_MODELS"), verbose=False)
    t_load = time.time() - t2
    t3 = time.time()
    for i in pages:
        out["pages"][str(i)] = "\n".join(r[1] for r in eng.readtext(np.array(imgs[i]), detail=1, paragraph=False))
    t_rec = time.time() - t3
    from importlib.metadata import version
    out["version"] = "easyocr " + version("easyocr")
elif engine.startswith("rapidocr"):
    # rapidocr | rapidocr:v6:tiny[:full]   full = no 2000-px downscaling, no text-line classifier (as in paddle_runner)
    from rapidocr import LangDet, LangRec, ModelType, OCRVersion, RapidOCR
    t2 = time.time()
    parts = engine.split(":")
    if len(parts) == 1:
        params = {"Det.ocr_version": OCRVersion.PPOCRV5, "Det.model_type": ModelType.MOBILE,
                  "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE, "Rec.lang_type": LangRec.LATIN}
    else:
        ver = {"v5": OCRVersion.PPOCRV5, "v6": OCRVersion.PPOCRV6}[parts[1]]
        mt = ModelType(parts[2])
        params = {"Det.ocr_version": ver, "Det.model_type": mt, "Rec.ocr_version": ver, "Rec.model_type": mt,
                  "Rec.lang_type": LangRec.LATIN}
        if ver == OCRVersion.PPOCRV6:  # multilingual v6 models are routed by language code; German -> "de"
            from enum import Enum
            De = Enum("De", {"DE": "de"}).DE
            params["Det.lang_type"] = De; params["Rec.lang_type"] = De
        if "full" in parts:
            params.update({"Global.max_side_len": 4000, "Global.use_cls": False})
    params["Global.log_level"] = "warning"
    eng = RapidOCR(params=params)
    t_load = time.time() - t2
    t3 = time.time()
    for i in pages:
        r = eng(np.array(imgs[i]))
        out["pages"][str(i)] = "\n".join(r.txts or [])
    t_rec = time.time() - t3
    from importlib.metadata import version
    out["version"] = "rapidocr " + version("rapidocr")
else:
    raise SystemExit("unknown engine")

out["t"] = {"import": round(t_import, 2), "render": round(t_render, 2), "load": round(t_load, 2),
            "recognise": round(t_rec, 2), "total_in_process": round(time.time() - t0, 2)}
print(json.dumps(out, ensure_ascii=False))
