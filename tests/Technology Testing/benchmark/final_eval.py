from __future__ import annotations

import argparse, hashlib, json, os, re, shutil, subprocess, sys, time, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
RUNS = ROOT / "var" / "bench" / "final"
RES = HERE / "results" / "e25_final"
PIPES = HERE / "pipelines"
REM_CAP, EVAL_CAP, PER_RUN, PER_EVAL = 2.2, 7.8, 0.5, 0.35
JUDGE, JUDGE2, GEN, GEN2 = "DeepSeek-V4-Flash", "gemma-3-27b-it", "gemma-4-31B-it", "gemma-3-27b-it"

MAIN = ["00_Abschlussbericht_FuE-Vorhaben-PerEpi-Final (1).pdf", "Beispiel-Dokument_Rev1.pdf",
        "Beispiel_PDF-mit-Titel_ungetaggt_Rev1.0.0.pdf", "Beispiel_PDF-mit-Ueberschriften_ungetaggt_Rev1.0.0.pdf",
        "GPT.pdf", "Informationen für Erstsemester.pdf", "gesamt_mit_db2516.pdf", "gesamt_mit_db2522.pdf",
        "gesamtmitdb2518.pdf", "gesamtmitdb2632.pdf", "info_plagiate_prueflinge.pdf",
        "isced_2013_fields_of_education_code_list.pdf", "lehrreich_deutsch_web.pdf", "wissen_leben_10_2026.pdf"]
MIXED = ROOT / "Test Files Mixed"
REFS = {"00_Abschlussbericht_FuE-Vorhaben-PerEpi-Final (1).pdf": "00_Abschlussbericht_FuE-Vorhaben-PerEpi-Final_Barrierefrei (1).pdf",
        "Beispiel-Dokument_Rev1.pdf": "Beispiel-Dokument_Rev1_PDF-UA_erfuellt.pdf",
        "Beispiel_PDF-mit-Titel_ungetaggt_Rev1.0.0.pdf": "Beispiel_PDF-mit-Titel_barrierefrei_Rev1.0.1.pdf",
        "Beispiel_PDF-mit-Ueberschriften_ungetaggt_Rev1.0.0.pdf": "Beispiel_PDF-mit-Ueberschriften_barrierefrei_Rev1.0.1.pdf"}
VARIANTS = {"scan_db2518_clean": "gesamtmitdb2518.pdf", "scan_db2518_noisy": "gesamtmitdb2518.pdf",
            "scan_plagiate_clean": "info_plagiate_prueflinge.pdf", "scan_plagiate_noisy": "info_plagiate_prueflinge.pdf",
            "gpt_pdf20": "GPT.pdf", "plagiate_pdf20": "info_plagiate_prueflinge.pdf"}
REPEAT_FIXED = ["GPT", "gesamt_mit_db2522", "info_plagiate_prueflinge"]


def did(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", unicodedata.normalize("NFC", Path(name).stem)).strip("_")


def corpus() -> list[dict]:
    docs = []
    nfc = lambda s: unicodedata.normalize("NFC", s)
    for f in sorted((ROOT / "opendataloader_testFiles").glob("*.pdf")):
        main = nfc(f.name) in MAIN
        docs.append({"id": did(f.name), "file": str(f), "group": "main" if main else "excerpt",
                     "ref": str(MIXED / REFS[nfc(f.name)]) if nfc(f.name) in REFS else None})
    for v, src in VARIANTS.items():
        docs.append({"id": v, "file": str(ROOT / "var/bench/corpus" / f"{v}.pdf"), "group": "variant",
                     "text_from": str(ROOT / "opendataloader_testFiles" / src), "ref": None})
    for src, ref in REFS.items():
        docs.append({"id": "ctl_" + did(src), "file": str(MIXED / ref), "group": "control", "ref": None})
    return docs


DOCS = corpus()
BYID = {d["id"]: d for d in DOCS}
G2 = {"PDFA11Y_LLM_MODEL": GEN2, "PDFA11Y_VLM_MODEL": GEN2}
# name -> (pipeline, uses AI, env, phase, generator model)
CONFIGS = {
    "baseline": ("baseline", False, {}, "P", None), "baseline_title": ("baseline_title", True, {}, "P", GEN),
    "figures": ("figures", True, {}, "P", GEN), "hybrid": ("hybrid", True, {}, "P", GEN),
    "auto": ("auto", True, {}, "P", GEN), "preserve": ("preserve", True, {}, "P", GEN),
    "odl_tagged": ("opendataloader_tagged", False, {}, "T", None), "odl": ("opendataloader", False, {}, "T", None),
    "docling": ("docling", False, {}, "T", None), "paddle_layout": ("paddle_layout", False, {}, "T", None),
    "doclayout_yolo": ("doclayout_yolo", False, {}, "T", None),
    "hybrid_g3": ("hybrid", True, G2, "M", GEN2),
    "abl_no_refine": (str(PIPES / "e25_hybrid_no_refine.yaml"), True, {}, "A", GEN),
    "abl_no_tables": (str(PIPES / "e25_hybrid_no_tables.yaml"), True, {}, "A", GEN),
    "abl_pp_formula": (str(PIPES / "e25_hybrid_pp_formula.yaml"), True, {}, "A", GEN),
}
P_ORDER = ["baseline", "baseline_title", "figures", "hybrid", "auto", "preserve"]
T_ORDER = ["odl_tagged", "odl", "docling", "paddle_layout", "doclayout_yolo"]


def jload(p: Path, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def log(name: str, msg: str) -> None:
    (RUNS / "_logs").mkdir(parents=True, exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    with open(RUNS / "_logs" / f"{name}.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)


# remediation
def rem_spent() -> float:
    s = 0.0
    for p in RUNS.glob("*/*/run.json"):
        r = jload(p, {})
        s += r.get("credits") or 0
    return s


def stage_calls(run_dir: Path, adapter: str) -> int:
    m = jload(run_dir / "manifest.json", {})
    return sum((s.get("usage") or {}).get("calls", 0) for s in m.get("stages", []) if s.get("adapter") == adapter)


def run_one(cfg: str, d: dict) -> None:
    """One run; a run that failed because uniGPT did not answer (timeout, HTTP error) is repeated once after 60 s,
    the failed attempt is kept in _failed/."""
    out = RUNS / cfg / d["id"]
    if (out / "run.json").exists():
        return
    _run_one(cfg, d)
    r = jload(out / "run.json", {})
    if r.get("status") == "failed" and re.search(r"uniGPT request failed|ReadTimeout|ConnectTimeout|HTTP 5\d\d|HTTP 429",
                                                  (out / "pdfa11y.log").read_text(errors="replace")):
        keep = RUNS / "_failed" / f"{cfg}__{d['id']}__{time.strftime('%H%M%S')}"
        keep.mkdir(parents=True, exist_ok=True)
        for f in ("run.json", "pdfa11y.log", "manifest.json"):
            if (out / f).exists():
                shutil.copyfile(out / f, keep / f)
        log("remediate", f"RETRY {cfg} {d['id']} after uniGPT failure (kept in {keep.name})")
        (out / "run.json").unlink()
        time.sleep(60)
        _run_one(cfg, d, retry_of=str(keep.relative_to(RUNS)))


def _run_one(cfg: str, d: dict, retry_of: str | None = None) -> None:
    pipeline, ai, extra, _, _ = CONFIGS[cfg] if cfg in CONFIGS else (cfg, True, {}, "V", GEN)
    out = RUNS / cfg / d["id"]
    rec = {"config": cfg, "doc": d["id"], "group": d["group"], "pipeline": Path(pipeline).stem, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "retry_of": retry_of}
    left = min(PER_RUN, REM_CAP - rem_spent())
    if ai and left <= 0:
        log("remediate", f"BUDGET remediation exhausted, skip {cfg} {d['id']}")
        return
    speed = speed_gate(extra.get("PDFA11Y_LLM_MODEL", GEN)) if ai else None
    rec["service_s_per_1k_tokens"] = speed
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    env = dict(os.environ, PDFA11Y_AUTO_OUT="off", PDFA11Y_PDFEVAL="off", TESSDATA_PREFIX=str(ROOT / "var/models/tessdata"),
               PDFA11Y_ALLOW_EXTERNAL_AI="true" if ai else "false", PDFA11Y_MAX_CREDITS=f"{max(left, 0):.6f}", **extra)
    if ai:
        env["PDFA11Y_AI_TIMEOUT_S"] = "900"
    cmd = ["/usr/bin/time", "-l", "uv", "run", "--quiet", "pdfa11y", "process", d["file"], "-p", pipeline, "-o", str(out), "--no-cache", "--json"]
    t0 = time.time()
    try:
        with open(out / "process.json", "w") as so, open(out / "pdfa11y.log", "w") as se:
            rc = subprocess.run(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=so, stderr=se, timeout=3600).returncode
    except subprocess.TimeoutExpired:
        rc = 124
    rec["rc"], rec["wall_s"] = rc, round(time.time() - t0, 2)
    mm = re.search(r"(\d+)\s+maximum resident set size", (out / "pdfa11y.log").read_text(errors="replace"))
    rec["peak_rss_mb"] = round(int(mm.group(1)) / 2**20, 1) if mm else None
    m = jload(out / "manifest.json", {})
    met = m.get("metrics") or {}
    ai_t = met.get("ai") or {}
    rec.update({"status": m.get("status"), "route": (m.get("route") or {}).get("pipeline"),
                "route_rule": (m.get("route") or {}).get("rule"), "run_duration_s": met.get("run_duration_s"),
                "verapdf_compliant": met.get("verapdf_compliant"), "verapdf_failed_rules": met.get("verapdf_failed_rules"),
                "verapdf_profile": met.get("verapdf_profile"), "ai_calls": ai_t.get("calls"),
                "credits": max(ai_t.get("unigpt_credits") or 0, ai_t.get("unigpt_reported_cost") or 0),
                "unigpt_credits": ai_t.get("unigpt_credits"), "unigpt_reported_cost": ai_t.get("unigpt_reported_cost"),
                "output_tokens": ai_t.get("output_tokens"), "ai_latency_s": ai_t.get("latency_s"),
                "worker_peak_rss_mb": (met.get("resources") or {}).get("peak_rss_mb"),
                "stages": [{"stage": s.get("stage"), "adapter": s.get("adapter"), "status": s.get("status"),
                            "duration_s": s.get("duration_s"), "calls": (s.get("usage") or {}).get("calls", 0)}
                           for s in m.get("stages", [])],
                "code": m.get("code"), "output": (out / "remediated.pdf").exists()})
    if rec["output"]:
        rec["fingerprint"] = fingerprint(out / "remediated.pdf")
    (out / "run.json").write_text(json.dumps(rec, ensure_ascii=False))
    RES.mkdir(parents=True, exist_ok=True)
    with open(RES / "runs.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({k: v for k, v in rec.items() if k != "stages"}, ensure_ascii=False) + "\n")
    log("remediate", f"DONE {cfg:15s} {d['id'][:40]:40s} rc={rc} {rec['status']} route={rec['route']} {rec['wall_s']:7.1f}s "
                     f"cr={rec['credits']:.4f} spent={rem_spent():.4f}")


def probe_speed(model: str = GEN) -> float | None:
    """Seconds per 1000 output tokens of a short request without document content (service load indicator)."""
    import httpx
    env = {}
    for line in open(ROOT / ".env", encoding="utf-8"):
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.strip().split("=", 1)
            env[k] = v.strip().strip('"')
    t = time.time()
    try:
        r = httpx.post(env["UNIGPT_BASE_URL"].rstrip("/") + "/chat/completions", timeout=600,
                       headers={"Authorization": "Bearer " + env["UNIGPT_API_KEY"]},
                       json={"model": model, "temperature": 0, "max_tokens": 200,
                             "messages": [{"role": "user", "content": "Write the numbers from 1 to 80 separated by commas, nothing else."}]})
        n = (r.json().get("usage") or {}).get("completion_tokens") or 0
    except Exception:
        return None
    return round((time.time() - t) / max(n, 1) * 1000, 1) if n else None


SPEED_MAX = 120.0


def speed_gate(model: str) -> float | None:
    waited = 0
    while True:
        v = probe_speed(model)
        with open(RUNS / "_logs" / "speed.log", "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {model} {v}\n")
        if v is not None and v <= SPEED_MAX:
            return v
        if waited == 0:
            log("remediate", f"WAIT {model} slow ({v} s/1000 tokens), pausing AI runs")
        time.sleep(600)
        waited += 600


def remediate() -> None:
    main = [d for d in DOCS if d["group"] == "main"]
    p_docs = [d for d in DOCS if d["group"] in ("main", "excerpt")]
    for d in p_docs:
        run_one("baseline", d)
    for d in main:
        for c in T_ORDER:
            run_one(c, d)
    for d in p_docs:
        for c in P_ORDER:
            run_one(c, d)
    for d in main:
        run_one("hybrid_g3", d)
    for d in main:
        run_one("abl_no_refine", d)
    for d in p_docs:
        hd = RUNS / "hybrid" / d["id"]
        if stage_calls(hd, "genai_tables") > 0:
            run_one("abl_no_tables", d)
        if stage_calls(hd, "formula_recognition") > 0:
            run_one("abl_pp_formula", d)
    for d in DOCS:
        if d["group"] in ("variant", "control"):
            run_one("auto", d)
    (RUNS / "_remediate_done").write_text(time.strftime("%Y-%m-%dT%H:%M:%S"))
    log("remediate", f"ALLDONE spent={rem_spent():.4f}")


# fingerprint
def fingerprint(pdf: Path) -> str:
    """Hash of everything a reader or pdfeval can see, without volatile values (IDs, dates, object numbers)."""
    import pikepdf
    h = hashlib.sha256()
    with pikepdf.open(pdf) as doc:
        streams = []
        for obj in doc.objects:
            if isinstance(obj, pikepdf.Stream):
                if obj.get("/Type") == "/Metadata":
                    continue
                try:
                    streams.append(hashlib.sha256(obj.read_bytes()).hexdigest())
                except Exception:
                    streams.append("unreadable")
        h.update("\n".join(sorted(streams)).encode())
        pages = {p.objgen: i for i, p in enumerate(doc.pages)}

        def val(o, depth=0):
            if depth > 6:
                return "…"
            if isinstance(o, pikepdf.Dictionary):
                if o.get("/Type") == "/Page" or o.objgen in pages:
                    return f"page{pages.get(o.objgen)}"
                return {str(k): val(v, depth + 1) for k, v in sorted(o.items()) if k not in ("/P", "/Parent", "/K", "/Pg", "/ParentTree", "/Obj", "/Next", "/Prev", "/First", "/Last")}
            if isinstance(o, pikepdf.Array):
                return [val(v, depth + 1) for v in o]
            if isinstance(o, pikepdf.Stream):
                return "stream"
            return str(o)

        def tree(node, depth=0):
            if depth > 200:
                return
            if isinstance(node, pikepdf.Dictionary):
                if "/S" in node:
                    pg = node.get("/Pg")
                    h.update(json.dumps([depth, val(node), pages.get(pg.objgen) if pg is not None else None], sort_keys=True, default=str).encode())
                k = node.get("/K")
                if k is None:
                    return
                kids = k if isinstance(k, pikepdf.Array) else [k]
                for kid in kids:
                    if isinstance(kid, pikepdf.Dictionary) and "/MCID" in kid:
                        pg = kid.get("/Pg")
                        h.update(f"mcr{int(kid.MCID)}@{pages.get(pg.objgen) if pg is not None else ''}".encode())
                    elif isinstance(kid, pikepdf.Dictionary) and kid.get("/Type") == "/OBJR":
                        h.update(f"objr:{val(kid.get('/Obj'))}".encode())
                    elif isinstance(kid, pikepdf.Dictionary):
                        tree(kid, depth + 1)
                    else:
                        h.update(f"mcid{kid}".encode())
        root = doc.Root
        if "/StructTreeRoot" in root:
            str_root = root.StructTreeRoot
            h.update(json.dumps(val(str_root.get("/RoleMap", pikepdf.Dictionary())), sort_keys=True, default=str).encode())
            tree(str_root)
        for key in ("/Lang", "/MarkInfo", "/ViewerPreferences", "/PageMode"):
            h.update(f"{key}={val(root.get(key))}".encode())
        info = doc.trailer.get("/Info")
        if info is not None:
            for key in ("/Title", "/Author", "/Subject", "/Keywords"):
                h.update(f"{key}={info.get(key)}".encode())
        try:
            meta = doc.open_metadata()
            h.update(json.dumps(sorted((k, str(v)) for k, v in meta.items() if not re.search(r"Date|ID|History|Producer|CreatorTool", k))).encode())
        except Exception:
            pass

        def outline(items, depth=0):
            for it in items:
                h.update(f"ol{depth}:{it.title}".encode())
                outline(it.children, depth + 1)
        try:
            with doc.open_outline() as ol:
                outline(ol.root)
        except Exception:
            pass
        for i, p in enumerate(doc.pages):
            h.update(f"tabs{i}={p.obj.get('/Tabs')}".encode())
            for a in p.obj.get("/Annots", []):
                h.update(json.dumps([i, val(a)], sort_keys=True, default=str).encode())
    return h.hexdigest()


# evaluation
def eval_spent() -> float:
    s = 0.0
    for p in RUNS.rglob("eval.json"):
        e = jload(p, {})
        if not e.get("dedup_of"):
            s += e.get("credits") or 0
    return s


def report_in(d: Path) -> Path | None:
    r = sorted(d.glob("*.report.json"))
    return r[0] if r else None


def pdfeval(pdf: Path, orig: Path | None, out: Path, model: str, cache: Path, gen: str | None) -> dict:
    left = min(PER_EVAL, EVAL_CAP - eval_spent())
    if left <= 0:
        return {"skipped": "budget"}
    cmd = ["uv", "run", "--quiet", "pdfeval", "evaluate", str(pdf), "-o", str(out), "--provider", "unigpt", "--model", model,
           "--allow-external", "--depth", "quick"]
    if orig:
        cmd += ["--original", str(orig)]
    if gen:
        cmd += ["--generator-model", gen]
    env = dict(os.environ, PDFEVAL_MAX_CREDITS=f"{left:.6f}", PDFEVAL_AI_CONCURRENCY=os.environ.get("E25_EVAL_CONC", "1"), PDFEVAL_CACHE_DIR=str(cache))
    t0 = time.time()
    try:
        with open(out / "pdfeval.log", "w") as lg:
            rc = subprocess.run(cmd, cwd=ROOT / "pdfeval", env=env, stdin=subprocess.DEVNULL, stdout=lg, stderr=subprocess.STDOUT, timeout=5400).returncode
    except subprocess.TimeoutExpired:
        rc = 124
    rec = {"rc": rc, "secs": round(time.time() - t0, 1), "model": model, "pdf": str(pdf), "original": str(orig) if orig else None}
    rp = report_in(out)
    if rp:
        r = jload(rp, {})
        t = ((r.get("semantic") or {}).get("totals")) or {}
        sc = r.get("scores") or {}
        rec.update({"report": rp.name, "sha256": (r.get("input") or {}).get("sha256"), "T": sc.get("T"), "S": sc.get("S"), "Q": sc.get("Q"),
                    "status": r.get("conformance_status"), "calls": t.get("calls"), "cached": t.get("cached_responses"),
                    "credits": max(t.get("credits") or 0, t.get("unigpt_reported_cost") or 0)})
    return rec


def jobs() -> list[dict]:
    """All evaluation jobs whose input exists, in priority order."""
    out: list[dict] = []
    main_ids = [d["id"] for d in DOCS if d["group"] == "main"]

    def add(prio, kind, pdf, orig, odir, model=JUDGE, cache="main", gen=None, dedup=None):
        out.append({"prio": prio, "kind": kind, "pdf": Path(pdf), "orig": Path(orig) if orig else None, "dir": Path(odir),
                    "model": model, "cache": RUNS / "_cache" / cache, "gen": gen, "dedup": dedup})

    for d in DOCS:
        add(0, "original", d["file"], None, RUNS / "_original" / d["id"])

    def outputs(cfgs, groups, prio):
        for d in DOCS:
            if d["group"] not in groups:
                continue
            for c in cfgs:
                rd = RUNS / c / d["id"]
                r = jload(rd / "run.json", {})
                if r.get("output"):
                    add(prio, "output", rd / "remediated.pdf", d["file"], rd / "eval", gen=CONFIGS.get(c, (0, 0, 0, 0, GEN))[4] if c in CONFIGS else GEN,
                        dedup=(d["id"], r.get("fingerprint")))

    outputs(P_ORDER, ("main", "excerpt"), 1)
    outputs(T_ORDER, ("main",), 2)
    rep = repeat_docs()
    for doc in rep:
        base = judged_pdf("auto", doc)
        if base:
            for i in (1, 2, 3):
                add(3, "repeatA", base, BYID[doc]["file"], RUNS / "_repA" / doc / f"r{i}", cache=f"repA_{doc}_r{i}", gen=GEN)
    outputs(["hybrid_g3"], ("main",), 4)
    for doc in main_ids:
        base = judged_pdf("auto", doc)
        if base:
            add(5, "judge2", base, BYID[doc]["file"], RUNS / "_judge2" / doc, model=JUDGE2, cache="judge2", gen=GEN)
    outputs(["abl_no_refine", "abl_no_tables", "abl_pp_formula"], ("main", "excerpt"), 6)
    for doc in rep:
        base = judged_pdf("auto", doc)
        if base:
            for i in (1, 2, 3):
                add(7, "repeatB", RUNS / "_repB" / doc / f"v{i}" / "variant.pdf", BYID[doc]["file"], RUNS / "_repB" / doc / f"v{i}" / "eval",
                    cache=f"repB_{doc}_v{i}", gen=GEN)
    outputs(["auto"], ("variant", "control"), 8)
    out.sort(key=lambda j: j["prio"])
    return out


def judged_pdf(cfg: str, doc: str) -> Path | None:
    """The PDF whose report stands for cfg/doc (the twin's PDF if the report was reused)."""
    e = jload(RUNS / cfg / doc / "eval" / "eval.json", None)
    if not e or e.get("rc") not in (0, None) and not e.get("report"):
        return None
    src = e.get("dedup_of") or cfg
    p = RUNS / src / doc / "remediated.pdf"
    return p if p.exists() else None


def repeat_docs() -> list[str]:
    f = RUNS / "_repeat_docs.json"
    if f.exists():
        return jload(f)
    exc = [d["id"] for d in DOCS if d["group"] == "excerpt"]
    if not all((RUNS / "auto" / x / "eval" / "eval.json").exists() for x in exc + REPEAT_FIXED):
        return []
    cand = []
    for x in exc:
        e = jload(RUNS / "auto" / x / "eval" / "eval.json", {})
        r = jload(RUNS / "auto" / x / "eval" / (e.get("report") or "x"), {})
        n = (((r.get("semantic") or {}).get("totals")) or {}).get("items_genai") or 0
        if e.get("Q") not in (None, 0.4) and n:
            cand.append((n, x))
    chosen = REPEAT_FIXED + [x for _, x in sorted(cand, reverse=True)[:2]]
    f.write_text(json.dumps(chosen))
    return chosen


def make_variant(base: Path, target: Path, i: int) -> None:
    import pikepdf
    target.parent.mkdir(parents=True, exist_ok=True)
    with pikepdf.open(base) as pdf:
        pdf.docinfo["/E25Variant"] = str(i)
        pdf.save(target)


def evaluate(worker: int) -> None:
    name = f"eval_w{worker}"
    while True:
        picked = None
        for j in jobs():
            d = j["dir"]
            if (d / "eval.json").exists() or (d / ".lock").exists():
                continue
            if j["kind"] == "repeatB" and not j["pdf"].exists():
                base = judged_pdf("auto", d.parent.parent.name)
                make_variant(base, j["pdf"], int(d.parent.name[1:]))
            if j["dedup"] and j["dedup"][1]:
                twin, busy = None, False
                doc, fp = j["dedup"]
                for c in list(CONFIGS) + ["auto"]:
                    rd = RUNS / c / doc
                    if rd / "eval" == d:
                        continue
                    r = jload(rd / "run.json", {})
                    if r.get("fingerprint") != fp:
                        continue
                    e = jload(rd / "eval" / "eval.json", None)
                    if e and not e.get("dedup_of") and e.get("report"):
                        twin = c
                        break
                    if (rd / "eval" / ".lock").exists():
                        busy = True
                if twin:
                    d.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(RUNS / twin / doc / "eval" / jload(RUNS / twin / doc / "eval" / "eval.json")["report"], d / "twin.report.json")
                    e = dict(jload(RUNS / twin / doc / "eval" / "eval.json"), dedup_of=twin, report="twin.report.json", secs=0, credits=0)
                    (d / "eval.json").write_text(json.dumps(e))
                    log(name, f"DEDUP {d.relative_to(RUNS)} = {twin}")
                    continue
                if busy:
                    continue
            try:
                d.mkdir(parents=True, exist_ok=True)
                os.mkdir(d / ".lock")
            except FileExistsError:
                continue
            picked = j
            break
        if picked is None:
            if (RUNS / "_remediate_done").exists() and all((j["dir"] / "eval.json").exists() for j in jobs()):
                log(name, f"ALLDONE eval spent={eval_spent():.4f}")
                return
            time.sleep(20)
            continue
        j = picked
        rec = pdfeval(j["pdf"], j["orig"], j["dir"], j["model"], j["cache"], j["gen"])
        rec.update({"kind": j["kind"], "prio": j["prio"]})
        if rec.get("skipped"):
            log(name, f"BUDGET evaluation exhausted, skip {j['dir'].relative_to(RUNS)}")
        (j["dir"] / "eval.json").write_text(json.dumps(rec, ensure_ascii=False))
        (j["dir"] / ".lock").rmdir()
        with open(RES / f"evals_w{worker}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(rec, dir=str(j["dir"].relative_to(RUNS))), ensure_ascii=False) + "\n")
        log(name, f"EVAL p{j['prio']} {str(j['dir'].relative_to(RUNS))[:60]:60s} rc={rec['rc']} Q={rec.get('Q')} {rec['secs']:6.0f}s "
                  f"cr={rec.get('credits') or 0:.4f} spent={eval_spent():.4f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["remediate", "evaluate", "analyze", "status"])
    ap.add_argument("--worker", type=int, default=0)
    a = ap.parse_args()
    RES.mkdir(parents=True, exist_ok=True)
    if a.step == "remediate":
        remediate()
    elif a.step == "evaluate":
        evaluate(a.worker)
    elif a.step == "status":
        js = jobs()
        done = sum((j["dir"] / "eval.json").exists() for j in js)
        print(f"runs {len(list(RUNS.glob('*/*/run.json')))}  evals {done}/{len(js)}  rem {rem_spent():.4f}/{REM_CAP}  eval {eval_spent():.4f}/{EVAL_CAP}")
    else:
        import final_eval_analyze
        final_eval_analyze.main()
