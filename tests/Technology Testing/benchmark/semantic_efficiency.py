"""Validation of the cheaper GenAI evaluation in pdfeval (scoring config 1.2.0), 2026-11-10.

uv run --with pyyaml python semantic_efficiency.py [--run]

Compares on remediated Test Files (fh_hybrid outputs, uniGPT DeepSeek-V4-Flash as judge, one run per variant):
  old_quick   stored benchmark reports (config 1.1.0, --depth quick; var/bench/runs/fh_hybrid/<doc>/eval_sem/)
  quick       config 1.2.0 --depth quick (adaptive sampling cap, prefilter, skip when Q is fixed), fresh cache
  quick_low   as quick with PDFEVAL_REASONING_EFFORT=low, fresh cache
  deep        config 1.2.0 --depth deep (adaptive repeats), fresh cache            (DEEP_DOCS only)
  full        --depth full (3 fixed runs) on the deep cache: extra calls only      (DEEP_DOCS only)
  deep_v2     --depth deep with the top-score confirmation run (adaptive_verify_scores [4]), replayed from the
              deep/full cache: 0 new calls; "cached" = fresh calls the rule would need (DEEP_DOCS only)
Writes results/semantic_efficiency.json. Without --run only the analysis of existing outputs is printed.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUNS = ROOT / "var/bench/runs/fh_hybrid"
OUT = ROOT / "var/bench/semeff"
DOCS = ["titel", "ueberschriften", "db2516"]
DEEP_DOCS = ["ueberschriften"]
CAP = 0.25  # credits per pdfeval run (PDFEVAL_MAX_CREDITS)
JUDGE = ["--provider", "unigpt", "--model", "DeepSeek-V4-Flash", "--allow-external"]


def corpus() -> dict:
    c = yaml.safe_load((HERE / "corpus.yaml").read_text())
    return {d["id"]: d for d in c["documents"]} if isinstance(c, dict) and "documents" in c else \
        {d["id"]: d for d in (c if isinstance(c, list) else next(v for v in c.values() if isinstance(v, list)))}


def run_variant(name: str, doc: str, depth: str, env_extra: dict, cache: Path) -> None:
    out = OUT / name / doc
    if (out / "remediated.report.json").exists():
        return
    out.mkdir(parents=True, exist_ok=True)
    orig = ROOT / "Test Files" / corpus()[doc]["file"]
    cmd = ["uv", "run", "--quiet", "pdfeval", "evaluate", str(RUNS / doc / "remediated.pdf"), "-o", str(out),
           "--original", str(orig), *JUDGE, "--depth", depth]
    env = {**os.environ, "PDFEVAL_MAX_CREDITS": str(CAP), "PDFEVAL_CACHE_DIR": str(cache), **env_extra}
    t0 = time.time()
    with open(out / "run.log", "w") as lg:
        rc = subprocess.run(cmd, cwd=ROOT / "pdfeval", env=env, stdin=subprocess.DEVNULL, stdout=lg,
                            stderr=subprocess.STDOUT, timeout=3600).returncode
    (out / "wall.json").write_text(json.dumps({"rc": rc, "wall_s": round(time.time() - t0, 1)}))
    print(f"DONE {name:10} {doc:15} rc={rc} {time.time() - t0:.0f}s", flush=True)


def load(path: Path):
    return json.loads(path.read_text()) if path.exists() else None


def summary(rep: dict) -> dict:
    t = rep["semantic"]["totals"]
    items = {(r["rule_id"], i["item_id"]): i for q in rep["requirements"] for r in q["rules"]
             if r["test_type"] == "S" and r.get("semantic") for i in r["semantic"]["items"]}
    return {"T": rep["scores"]["T"], "S": rep["scores"]["S"], "Q": rep["scores"]["Q"], "q_status": rep["scores"]["q_status"],
            "calls": t["calls"], "cached": t.get("cached_responses"),
            "credits": round(max(t.get("credits") or 0, t.get("unigpt_reported_cost") or 0), 6),
            "output_tokens": t.get("output_tokens"), "items_scored": sum(1 for i in items.values() if i["status"] == "scored"),
            "S_basis": rep["scores"].get("S_basis"), "skipped": rep["semantic"].get("skipped"),
            "config": rep["methodology"]["scoring_config_version"], "_items": items}


def agreement(a: dict, b: dict) -> dict:
    common = [k for k in a["_items"] if k in b["_items"] and a["_items"][k]["status"] == b["_items"][k]["status"] == "scored"
              and a["_items"][k].get("method", "genai") == "genai"]
    d = [abs(a["_items"][k]["median"] - b["_items"][k]["median"]) for k in common]
    return {"items": len(common), "exact": sum(1 for x in d if x == 0), "within_1": sum(1 for x in d if x <= 1),
            "max_diff": max(d) if d else None}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    a = ap.parse_args()
    if a.run:
        for doc in DOCS:
            run_variant("quick", doc, "quick", {}, OUT / "cache_quick")
            run_variant("quick_low", doc, "quick", {"PDFEVAL_REASONING_EFFORT": "low"}, OUT / "cache_quick_low")
        for doc in DEEP_DOCS:
            run_variant("deep", doc, "deep", {}, OUT / f"cache_deep_{doc}")
            run_variant("full", doc, "full", {}, OUT / f"cache_deep_{doc}")
            run_variant("deep_v2", doc, "deep", {}, OUT / f"cache_deep_{doc}")
    res: dict = {"docs": DOCS, "deep_docs": DEEP_DOCS, "judge": "uniGPT DeepSeek-V4-Flash", "per_doc": {}}
    for doc in DOCS:
        row = {}
        old = load(RUNS / doc / "eval_sem" / "remediated.report.json")
        if old:
            row["old_quick"] = summary(old)
        for v in ("quick", "quick_low", "deep", "full", "deep_v2"):
            rep = load(OUT / v / doc / "remediated.report.json")
            if rep:
                row[v] = summary(rep)
                w = load(OUT / v / doc / "wall.json")
                row[v]["wall_s"] = w and w["wall_s"]
        if "quick" in row and "quick_low" in row:
            row["agreement_quick_vs_low"] = agreement(row["quick"], row["quick_low"])
        if "deep" in row and "full" in row:
            row["agreement_deep_vs_full"] = agreement(row["deep"], row["full"])
            row["full_total_calls"] = row["deep"]["calls"] + row["full"]["calls"]
        res["per_doc"][doc] = row
    for row in res["per_doc"].values():
        for v in row.values():
            if isinstance(v, dict):
                v.pop("_items", None)
    clean = json.loads(json.dumps(res, default=str))
    (HERE / "results" / "semantic_efficiency.json").write_text(json.dumps(clean, indent=1, ensure_ascii=False))
    for doc, row in clean["per_doc"].items():
        print(f"== {doc}")
        for v in ("old_quick", "quick", "quick_low", "deep", "full", "deep_v2"):
            if v in row:
                r = row[v]
                print(f"  {v:10} cfg={r['config']} S={r['S']} Q={r['Q']} ({r['q_status']}) calls={r['calls']} "
                      f"cached={r['cached']} credits={r['credits']} out_tok={r['output_tokens']} items={r['items_scored']}"
                      f"{' skipped' if r['skipped'] else ''} basis={r['S_basis']}")
        for k in ("agreement_quick_vs_low", "agreement_deep_vs_full", "full_total_calls"):
            if k in row:
                print(f"  {k}: {row[k]}")


if __name__ == "__main__":
    main()
