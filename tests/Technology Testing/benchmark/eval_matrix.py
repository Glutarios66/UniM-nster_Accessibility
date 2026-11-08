"""pdfeval (deterministisch) und Referenzmetriken für alle Läufe; semantisch nur für die im Aufruf genannten Konfigurationen.

uv run python eval_matrix.py [--semantic REGEX] [--only REGEX] [--docs REGEX]
Schreibt je Lauf eval/remediated.report.json, eval_sem/…, reference.json. Für das Original: var/bench/runs/c_original/<doc>/
"""
from __future__ import annotations

import argparse, glob, json, os, re, shutil, subprocess, time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
RUNS = ROOT / "var/bench/runs"
CORPUS = {d["id"]: d for d in yaml.safe_load((HERE / "corpus.yaml").read_text(encoding="utf-8"))["documents"]}
EVAL_CAP = 2.5


def src(d):
    if d.get("derived"):
        return ROOT / "var/bench/corpus" / f"{d['id']}.pdf"
    return ROOT / "Test Files" / d["file"]


def doc_of(name):
    return re.sub(r"_r\d+$", "", name)


def sem_spent():
    s = 0.0
    for f in glob.glob(str(RUNS / "*/*/eval_sem/*.report.json")):
        t = (json.load(open(f)).get("semantic") or {}).get("totals") or {}
        s += max(t.get("credits") or 0, t.get("unigpt_reported_cost") or 0)
    return s


def pdfeval(pdf, orig, out, semantic=False, cap=0.0):
    cmd = ["uv", "run", "--quiet", "pdfeval", "evaluate", str(pdf), "-o", str(out)]
    if orig:
        cmd += ["--original", str(orig)]
    env = dict(os.environ)
    if semantic:
        cmd += ["--provider", "unigpt", "--model", "DeepSeek-V4-Flash", "--allow-external", "--depth", "quick"]
        env["PDFEVAL_MAX_CREDITS"] = f"{cap:.6f}"
    t0 = time.time()
    with open(str(out) + ".log", "w") as lg:
        rc = subprocess.run(cmd, cwd=ROOT / "pdfeval", env=env, stdin=subprocess.DEVNULL, stdout=lg, stderr=subprocess.STDOUT, timeout=3600).returncode
    return rc, time.time() - t0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--semantic"); ap.add_argument("--only"); ap.add_argument("--docs")
    a = ap.parse_args()
    # Kontrolle: unverändertes Original bewerten
    for did, d in CORPUS.items():
        if a.docs and not re.search(a.docs, did):
            continue
        if not src(d).exists():
            continue
        o = RUNS / "c_original" / did
        if not (o / "eval").exists():
            o.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src(d), o / "remediated.pdf")
            pdfeval(o / "remediated.pdf", None, o / "eval")
            print("ORIG", did, flush=True)
    for rd in sorted(p.parent for p in RUNS.glob("*/*/remediated.pdf")):
        cfg, name = rd.parent.name, rd.name
        if a.only and not re.search(a.only, cfg) or (a.docs and not re.search(a.docs, name)):
            continue
        d = CORPUS[doc_of(name)]
        if cfg != "c_original" and not (rd / "eval").exists():
            rc, dt = pdfeval(rd / "remediated.pdf", src(d), rd / "eval")
            print(f"EVAL {cfg} {name} rc={rc} {dt:.0f}s", flush=True)
        if d.get("ref") and not (rd / "reference.json").exists():
            r = subprocess.run(["uv", "run", "--quiet", "python", str(HERE / "score_reference.py"), str(rd / "remediated.pdf"),
                                str(ROOT / "Test Files" / d["ref"])], cwd=ROOT / "pdfeval", capture_output=True, text=True)
            if r.returncode == 0:
                (rd / "reference.json").write_text(r.stdout)
            else:
                print("REFFAIL", cfg, name, r.stderr[-300:], flush=True)
        if a.semantic and re.search(a.semantic, cfg) and d["ai"] and not (rd / "eval_sem").exists():
            left = EVAL_CAP - sem_spent()
            if left <= 0:
                print("EVAL BUDGET EXHAUSTED", flush=True)
                continue
            rc, dt = pdfeval(rd / "remediated.pdf", src(d) if cfg != "c_original" else None, rd / "eval_sem", True, min(left, 0.3))
            print(f"SEM {cfg} {name} rc={rc} {dt:.0f}s spent={sem_spent():.4f}", flush=True)
    print("EVALDONE", flush=True)
