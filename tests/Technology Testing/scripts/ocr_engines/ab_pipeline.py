"""A/B: pipelines paddleocr vs rapidocr (identical except text_recovery), no AI. Writes ab.jsonl (resumable)."""
import collections, json, os, re, shutil, sys, time, unicodedata
from pathlib import Path
import pikepdf, pypdfium2 as pdfium
from pdfa11y.application.services import Service

ROOT = Path.cwd(); OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
CORPUS = ROOT / "var/bench/corpus"
def tf(stem): return next(p for p in (ROOT / "Test Files").iterdir() if unicodedata.normalize("NFC", p.name).startswith(stem))
INPUTS = [("scan_db2518_clean", CORPUS / "scan_db2518_clean.pdf", "gesamtmitdb2518"),
          ("scan_db2518_noisy", CORPUS / "scan_db2518_noisy.pdf", "gesamtmitdb2518"),
          ("scan_plagiate_clean", CORPUS / "scan_plagiate_clean.pdf", "info_plagiate_prueflinge"),
          ("scan_plagiate_noisy", CORPUS / "scan_plagiate_noisy.pdf", "info_plagiate_prueflinge"),
          ("GPT", tf("GPT"), None),
          ("fx_pilot_scanned", ROOT / "fixtures/pilot/scanned.pdf", None),
          ("fx_eval_scanned_memo", ROOT / "fixtures/eval/scanned_memo.pdf", None)]
WORD, UML = re.compile(r"\w+", re.U), re.compile("[äöüÄÖÜß]")

def words(pdf):
    d = pdfium.PdfDocument(str(pdf))
    return [w.lower() for i in range(len(d)) for w in WORD.findall(d[i].get_textpage().get_text_bounded())]

def f1(ref, got):
    ref, got = collections.Counter(ref), collections.Counter(got)
    tp = sum((ref & got).values()); p, r = tp / max(1, sum(got.values())), tp / max(1, sum(ref.values()))
    ru = collections.Counter({k: v for k, v in ref.items() if UML.search(k)})
    return {"f1": round(2 * p * r / (p + r), 4) if p + r else 0.0, "umlaut_recall": round(sum((ru & got).values()) / max(1, sum(ru.values())), 4)}

def roles(pdf):
    c, seq = collections.Counter(), []
    with pikepdf.open(pdf) as p:
        def walk(n):
            if isinstance(n, pikepdf.Dictionary):
                if "/S" in n: c[str(n.S)] += 1; seq.append(str(n.S))
                k = n.get("/K")
                if isinstance(k, pikepdf.Array):
                    for x in k: walk(x)
                elif isinstance(k, pikepdf.Dictionary): walk(k)
        if "/StructTreeRoot" in p.Root: walk(p.Root.StructTreeRoot)
    return dict(c), seq

res_p = OUT / "ab.jsonl"
done = {(j["pipeline"], j["doc"]) for j in map(json.loads, res_p.read_text().splitlines())} if res_p.exists() else set()
svc = Service()
for doc, path, ref in INPUTS:
    for pl in sys.argv[2].split(","):
        label = os.environ.get("AB_LABEL", pl)
        if (label, doc) in done: continue
        t = time.time()
        rs = svc.process_file(path, pl, {"no_cache": True})
        wall = round(time.time() - t, 1)
        rec = svc.get_run(rs.run_id); m = rec.get("metrics") or {}
        o = OUT / f"{doc}__{label}.pdf"; shutil.copyfile(rs.output_pdf, o)
        st = {s["stage"] + ":" + s["adapter"]: (s["status"], s["duration_s"], (s.get("summary") or "")[:120]) for s in rec["stages"]}
        pe = m.get("pdfeval") or {}
        rc, seq = roles(o)
        row = {"pipeline": label, "doc": doc, "run": rs.run_id, "status": rec["status"], "wall_s": wall,
               "run_duration_s": m.get("run_duration_s"), "ocr_stage": st.get("text_recovery:" + pl),
               "verapdf_compliant": m.get("verapdf_compliant"), "verapdf_failed_rules": m.get("verapdf_failed_rules"),
               "pdfeval": {k: pe.get(k) for k in ("T", "Q", "status", "conformance_status", "ran", "error")} if pe else None,
               "roles": rc, "n_struct": len(seq), "peak_rss_mb": (m.get("resources") or {}).get("peak_rss_mb")}
        if ref: row.update(f1(words(tf(ref)), words(o)))
        with res_p.open("a") as f: f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(doc, label, row["status"], wall, row["ocr_stage"], row["verapdf_compliant"], row.get("f1"), row["pdfeval"], flush=True)
print("AB_DONE", flush=True)
