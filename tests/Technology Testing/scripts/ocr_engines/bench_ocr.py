"""OCR comparison: wall time (fresh process incl. model load), peak RSS, word F1 + umlaut recall vs digital text.

usage: python bench_ocr.py WORKDIR TESTFILES_DIR CORPUS_DIR CONFIG[,CONFIG...] [--reps N]
Writes WORKDIR/results.jsonl (one row per config x doc x rep), resumable.
"""
import collections, json, os, platform, re, subprocess, sys, time, unicodedata
from pathlib import Path
import pypdfium2 as pdfium

HERE = Path(__file__).resolve().parent
WORK, TF, CORPUS = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
CONFIGS = sys.argv[4].split(",")
REPS = int(sys.argv[sys.argv.index("--reps") + 1]) if "--reps" in sys.argv else 1
WORK.mkdir(parents=True, exist_ok=True)
X = ["uv", "run", "--no-project", "--python", "3.12", "--exclude-newer", "2026-10-23"]
ENV = {
    "tess": X + ["--with", "pypdfium2", "--with", "pillow", "--with", "numpy", "python"],
    "paddle": X + ["--with", "paddleocr==3.7.0", "--with", "paddlepaddle==3.3.1", "--with", "pypdfium2", "python"],
    "easy": X + ["--with", "easyocr==1.7.2", "--with", "pypdfium2", "python"],
    "rapid": X + ["--with", "rapidocr", "--with", "onnxruntime", "--with", "pypdfium2", "python"],
}
P5 = "PP-OCRv5_server_det", "latin_PP-OCRv5_mobile_rec"
ENGINES = {  # config -> (env, engine arg, extra env)
    "tesseract": ("tess", "tesseract", {}),
    "easyocr": ("easy", "easyocr", {}),
    "tesseract_par4": ("tess", "tesseract-par4", {}),
    "paddle_v6_medium": ("paddle", "paddle:PP-OCRv6_medium_det:PP-OCRv6_medium_rec", {}),  # current default
    "paddle_v6_small": ("paddle", "paddle:PP-OCRv6_small_det:PP-OCRv6_small_rec", {}),
    "paddle_v6_tiny": ("paddle", "paddle:PP-OCRv6_tiny_det:PP-OCRv6_tiny_rec", {}),
    "paddle_v5_mobile": ("paddle", "paddle:PP-OCRv5_mobile_det:latin_PP-OCRv5_mobile_rec", {}),
    "paddle_v6_medium_det1600": ("paddle", "paddle:PP-OCRv6_medium_det:PP-OCRv6_medium_rec:1600", {}),
    "paddle_v6_small_det1600": ("paddle", "paddle:PP-OCRv6_small_det:PP-OCRv6_small_rec:1600", {}),
    "rapidocr_v5_latin": ("rapid", "rapidocr", {}),  # RapidOCR defaults: 2000-px downscaling, text-line classifier
    "rapidocr_v5_mobile_full": ("rapid", "rapidocr:v5:mobile:full", {}),
    "rapidocr_v6_tiny": ("rapid", "rapidocr:v6:tiny", {}),
    "rapidocr_v6_tiny_full": ("rapid", "rapidocr:v6:tiny:full", {}),
    "rapidocr_v6_small_full": ("rapid", "rapidocr:v6:small:full", {}),
    "rapidocr_v6_medium_full": ("rapid", "rapidocr:v6:medium:full", {}),
}
DOCS = [  # id, file, pages, reference (digital original) or None
    ("scan_db2518_clean", CORPUS / "scan_db2518_clean.pdf", "all", "gesamtmitdb2518"),
    ("scan_db2518_noisy", CORPUS / "scan_db2518_noisy.pdf", "all", "gesamtmitdb2518"),
    ("scan_plagiate_clean", CORPUS / "scan_plagiate_clean.pdf", "all", "info_plagiate_prueflinge"),
    ("scan_plagiate_noisy", CORPUS / "scan_plagiate_noisy.pdf", "all", "info_plagiate_prueflinge"),
    ("gpt_p13", None, "12", None),  # the real scanned page of GPT.pdf; time only
]
WORD, UML = re.compile(r"\w+", re.U), re.compile("[äöüÄÖÜß]")


def tf(stem):
    return next(p for p in TF.iterdir() if unicodedata.normalize("NFC", p.name).startswith(stem))


def ref_words(stem):
    d = pdfium.PdfDocument(str(tf(stem)))
    return [w.lower() for i in range(len(d)) for w in WORD.findall(d[i].get_textpage().get_text_bounded())]


def score(ref, text):
    ref, got = collections.Counter(ref), collections.Counter(w.lower() for w in WORD.findall(text))
    tp = sum((ref & got).values()); p, r = tp / max(1, sum(got.values())), tp / max(1, sum(ref.values()))
    ru = collections.Counter({k: v for k, v in ref.items() if UML.search(k)})
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0,
            "umlaut_recall": round(sum((ru & got).values()) / max(1, sum(ru.values())), 4)}


def timed(cmd, env):
    """Wall time and peak RSS (MB) of the child process tree via /usr/bin/time."""
    mac = platform.system() == "Darwin"
    tf_ = WORK / "time.txt"
    full = ["/usr/bin/time", "-l" if mac else "-v", "-o", str(tf_)] + cmd
    t = time.time(); r = subprocess.run(full, capture_output=True, text=True, env=env); wall = time.time() - t
    txt = tf_.read_text() if tf_.exists() else ""
    if mac:
        m = re.search(r"(\d+)\s+maximum resident set size", txt); rss = int(m.group(1)) / 1e6 if m else None
    else:
        m = re.search(r"Maximum resident set size \(kbytes\): (\d+)", txt); rss = int(m.group(1)) / 1e3 if m else None
    return r, round(wall, 2), round(rss, 0) if rss else None


res_p = WORK / "results.jsonl"
done = {(j["config"], j["doc"], j["rep"]) for j in map(json.loads, res_p.read_text().splitlines())} if res_p.exists() else set()
refs = {}
gpt = tf("GPT")
for rep in range(REPS):
    for cfg in CONFIGS:
        envname, eng, extra = ENGINES[cfg]
        for doc, path, pages, ref in DOCS:
            if (cfg, doc, rep) in done:
                continue
            path = path or gpt
            env = dict(os.environ, **extra)
            r, wall, rss = timed(ENV[envname] + [str(HERE / "ocr_engine.py"), eng, str(path), pages, "300"], env)
            row = {"config": cfg, "doc": doc, "rep": rep, "wall_s": wall, "peak_rss_mb": rss, "host": platform.node()}
            try:
                o = json.loads(r.stdout.strip().splitlines()[-1])
                row.update(t=o["t"], version=o.get("version"))
                text = "\n".join(o["pages"].values())
                row["n_words"] = len(WORD.findall(text))
                if ref:
                    refs.setdefault(ref, ref_words(ref)); row.update(score(refs[ref], text))
                else:
                    row["text"] = text[:2000]
            except Exception as e:  # noqa: BLE001
                row["error"] = f"{type(e).__name__}: {e}; stderr: {r.stderr[-800:]}"
            with res_p.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(cfg, doc, rep, wall, rss, row.get("f1"), row.get("umlaut_recall"), row.get("error", "")[:200], flush=True)
print("OCR_BENCH_DONE", flush=True)
