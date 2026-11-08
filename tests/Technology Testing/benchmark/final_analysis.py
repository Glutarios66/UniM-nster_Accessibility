"""Endauswertung nach PROTOCOL.md: Vorher/Nachher auf dev, Hauptvergleich (Holdout und dev+Holdout), Router-Oracle/Regret,
Kontrolle "keine Verschlechterung", Varianten, erweiterter Satz ohne KI, Nutzung von llm_refine, Kosten.

uv run --with scipy --with pyyaml python final_analysis.py  ->  results/final.json
"""
from __future__ import annotations

import json, statistics as st
from collections import Counter, defaultdict
from pathlib import Path

import analyze as A

VAR = ("scan_clean", "scan_noisy", "pdf20")
rows = [A.row(p.parent) for p in sorted(A.RUNS.glob("*/*/run.json"))] + [A.row(p) for p in sorted((A.RUNS / "c_original").glob("*")) if p.is_dir()]
R = {(r["config"], r["doc"]): r for r in rows if r["rep"] in (0, 1)}
med = A.med(rows)
docs = lambda split: [d for d, m in A.DOCS.items() if m["split"] == split and m["type"] not in VAR]
HOLD, DEV, CTRL, EXT = docs("holdout"), docs("dev"), docs("control"), docs("extended")
VARI = [d for d, m in A.DOCS.items() if m["type"] in VAR]
CFG = ("fb_baseline", "fh_hybrid", "fp_preserve")
ROUTE = {"baseline": "fb_baseline", "hybrid": "fh_hybrid", "preserve": "fp_preserve"}


def subset(cfgs, ds):
    return {(c, d): med[(c, d)] for c in cfgs for d in ds if (c, d) in med}


def tab(cfgs, ds):
    return A.summary(subset(cfgs, ds))


def with_route_q(r):
    """Auto-Lauf bekommt S/Q des Festkonfigurationslaufs seiner Route (Protokoll: S wird nicht doppelt bezahlt)."""
    r = dict(r)
    b = med.get((ROUTE.get(r.get("route")), r["doc"]))
    if b and b.get("Q") is not None and r.get("Q") is None:
        s = b["S"]
        r["S"], r["Q"] = s, round(.5 * r["T"] + .5 * s, 4) if r.get("blockers") == 0 else min(.4, .5 * r["T"] + .5 * s)
    return r


def score(r):
    return r.get("Q") if r.get("Q") is not None else r.get("T")


def oracle(ds, noai=False):
    auto = "fa_auto_noai" if noai else "fa_auto"
    cand = ("fb_baseline", "fp_preserve") if noai else CFG
    out = []
    for d in ds:
        a = med.get((auto, d))
        if not a:
            continue
        a = with_route_q(a)
        c = {k: med[(k, d)] for k in cand if (k, d) in med}
        best = None
        for k, v in c.items():
            if best is None or A.compare(v, c[best]) > 0:
                best = k
        ties = [k for k, v in c.items() if A.compare(v, c[best]) == 0]
        chosen = ROUTE.get(a.get("route"))
        cost = min(ties, key=lambda k: (c[k].get("credits") or 0, c[k].get("wall_s") or 0))
        out.append({"doc": d, "route": chosen, "rule": a.get("route_rule"), "best": ties, "hit": chosen in ties,
                    "against_best": A.compare(a, c[best]), "regret_score": round(max(0, (score(c[best]) or 0) - (score(a) or 0)), 4),
                    "regret_rules": max(0, (a.get("vera_rules") or 0) - (c[best].get("vera_rules") or 0)),
                    "compliant_auto": a.get("compliant"), "compliant_best": c[best].get("compliant"), "T_auto": a.get("T"), "Q_auto": a.get("Q"),
                    "scores": {k: {"T": v.get("T"), "Q": v.get("Q"), "rules": v.get("vera_rules"), "compliant": v.get("compliant"), "rc": v.get("rc")} for k, v in c.items()}})
    return out


def control():
    out = []
    for d in CTRL:
        o = med.get(("c_original", d)); row = {"doc": d, "original": {k: o.get(k) for k in ("T", "compliant", "vera_rules")} if o else None}
        for c in ("fp_preserve", "fa_auto", "fb_baseline", "fh_hybrid"):
            r = med.get((c, d))
            if r:
                row[c] = {k: r.get(k) for k in ("T", "compliant", "vera_rules", "route", "ref_order", "ref_role_f1", "ref_heading_f1", "ref_combined", "req_fail_ids")}
        out.append(row)
    return out


def llm_use():
    c = defaultdict(Counter)
    for rd in A.RUNS.glob("*/*/manifest.json"):
        cfg = rd.parts[-3]
        if cfg not in ("fh_hybrid", "fa_auto", "g_llm", "g_full"):
            continue
        for dc in A.load(rd).get("decisions") or []:
            rule = dc.get("rule") or ""
            if rule.startswith("llm."):
                c[cfg][f"{rule}:{dc.get('outcome')}"] += 1
    return {k: dict(v) for k, v in c.items()}


res = {"dev_before": tab(("b_baseline", "g_full", "p_det", "a_auto", "c_original"), DEV), "dev_after": tab(CFG + ("fa_auto", "c_original"), DEV),
       "holdout": tab(CFG + ("fa_auto", "fh_nollm", "c_original"), HOLD), "all_main": tab(CFG + ("fa_auto", "c_original"), DEV + HOLD),
       "control": control(), "variants": tab(CFG + ("fa_auto",), VARI), "extended": tab(("fb_baseline", "fp_preserve", "fa_auto_noai"), EXT),
       "oracle_main": oracle(DEV + HOLD), "oracle_variants": oracle(VARI), "oracle_ext": oracle(EXT, True), "llm": llm_use()}
main = subset(CFG + ("fa_auto", "c_original", "fh_nollm"), DEV + HOLD)
for k in list(main):
    if k[0] == "fa_auto":
        main[k] = with_route_q(main[k])
for a, b in (("fh_hybrid", "fb_baseline"), ("fa_auto", "fb_baseline"), ("fa_auto", "fh_hybrid"), ("fh_hybrid", "fh_nollm")):
    res[f"{a}_vs_{b}"] = {"wins": A.wins(main, a, b), **{m: A.paired(main, a, b, m) for m in ("T", "Q", "vera_rules", "wall_s", "credits")}}
o = res["oracle_main"]
res["router"] = {"n": len(o), "hits": sum(x["hit"] for x in o), "worse_than_best": sum(x["against_best"] < 0 for x in o), "better_than_best": sum(x["against_best"] > 0 for x in o), "mean_regret": round(st.mean(x["regret_score"] for x in o), 4), "max_regret": max(x["regret_score"] for x in o)}
(A.HERE / "results/final.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
fmt = lambda v: "-" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v)
for name in ("dev_before", "dev_after", "holdout", "all_main", "variants", "extended"):
    print("\n##", name)
    for c, s in res[name].items():
        print(f"{c:14s}", " ".join(f"{k}={fmt(s[k])}" for k in ("n", "ok", "compliant", "failed_runs", "vera_rules", "T", "S", "Q", "ref_order", "ref_role_f1", "ref_heading_f1", "wall_s_median", "peak_rss_mb_max", "credits")))
print("\n## router", res["router"])
for x in o + res["oracle_variants"] + res["oracle_ext"]:
    print(f"{x['doc']:22s} {x['rule']:30s} route={x['route']:12s} best={x['best']} hit={x['hit']} cmp={x['against_best']} regret={x['regret_score']} " + " ".join(f"{k[:2]}:{fmt(v['T'])}/{fmt(v['Q'])}/{v['rules']}" for k, v in x["scores"].items()))
print("\n## pairs")
for k, v in res.items():
    if "_vs_" in k:
        print(k, json.dumps(v))
print("\n## control"); [print(json.dumps(r)) for r in res["control"]]
print("\n## llm", res["llm"])
