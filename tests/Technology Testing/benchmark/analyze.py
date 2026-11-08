"""Auswertung aller Läufe nach den Regeln aus PROTOCOL.md. Nur Standardbibliothek + scipy (exakter Wilcoxon).

uv run --with scipy --with pyyaml python analyze.py [--split dev|holdout|...]
Schreibt results/matrix.csv und results/analysis_<split>.json und druckt die Vergleichstabellen.
"""
from __future__ import annotations

import argparse, csv, json, random, re, statistics as st
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
RUNS = ROOT / "var/bench/runs"
DOCS = {d["id"]: d for d in yaml.safe_load((HERE / "corpus.yaml").read_text(encoding="utf-8"))["documents"]}
SEED = 20261107


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return None


def report(rd, sub):
    fs = sorted((rd / sub).glob("*.report.json")) if (rd / sub).exists() else []
    return load(fs[0]) if fs else None


def row(rd: Path) -> dict:
    cfg, name = rd.parent.name, rd.name
    doc = re.sub(r"_r\d+$", "", name)
    m = re.search(r"_r(\d+)$", name)
    d = DOCS[doc]
    r: dict = {"config": cfg, "doc": doc, "rep": int(m.group(1)) if m else 0, "split": d["split"], "type": d["type"]}
    run = load(rd / "run.json") or {}
    man = load(rd / "manifest.json") or {}
    r.update(rc=run.get("rc"), wall_s=run.get("wall_s"), peak_rss_mb=run.get("peak_rss_mb"), status=man.get("status"), error=(man.get("error") or "")[:160] or None)
    ai = (man.get("metrics") or {}).get("ai") or {}
    r["credits"] = max(ai.get("unigpt_credits") or 0, ai.get("unigpt_reported_cost") or 0)
    r["ai_calls"] = ai.get("calls") or 0
    rt = man.get("route") or {}
    r["route"], r["route_rule"] = rt.get("pipeline"), rt.get("rule")
    r["optional_failed"] = sum(1 for s in man.get("stages") or [] if s["status"] in ("failed", "unavailable"))
    e = report(rd, "eval")
    r["ok"] = False
    if e:
        std = e["input"]["standard"]
        p = (e["validator"].get("profiles") or {}).get(std) or {}
        r.update(T=e["scores"]["T"], standard=std, integrity=e["integrity"]["status"], compliant=p.get("compliant"),
                 vera_rules=p.get("failed_rules"), vera_checks=p.get("failed_checks"), conformance=e["conformance_status"],
                 blockers=len(e["scores"].get("blocker_failures") or []),
                 req_fail=sum(1 for q in e["requirements"] if q["status"] == "fail"), identifier=e["input"].get("pdfua_part"))
        fails = [q["id"] for q in e["requirements"] if q["status"] == "fail"]
        r["req_fail_ids"] = " ".join(fails)
        r["ok"] = e["integrity"]["status"] != "integrity_failed" or cfg == "c_original"
    s = report(rd, "eval_sem")
    if s:
        r.update(S=s["scores"]["S"], Q=s["scores"]["Q"], eval_credits=max(s["semantic"]["totals"].get("credits") or 0, s["semantic"]["totals"].get("unigpt_reported_cost") or 0))
    g = load(rd / "reference.json")
    if g:
        r.update(ref_order=g["order"], ref_role_f1=g["role_macro_f1"], ref_heading_f1=g["heading_f1"], ref_level=g.get("heading_level_accuracy"),
                 ref_combined=g["combined"], ref_roles=json.dumps(g.get("role_f1", {})))
    return r


def key(r):
    """Größer ist besser; entspricht den Schritten 1-3 der Vergleichsregel."""
    return (bool(r.get("ok")), bool(r.get("compliant")), -(r["vera_rules"] if r.get("vera_rules") is not None else 10**6))


def compare(a, b, eps_q=0.005, eps_ref=0.01) -> int:
    """>0: a besser, <0: b besser, 0: gleich. Schritte 1-5 der Vergleichsregel."""
    if key(a) != key(b):
        return 1 if key(a) > key(b) else -1
    qa, qb = (a.get("Q"), b.get("Q")) if a.get("Q") is not None and b.get("Q") is not None else (a.get("T"), b.get("T"))
    if qa is not None and qb is not None and abs(qa - qb) >= eps_q:
        return 1 if qa > qb else -1
    ra, rb = a.get("ref_combined"), b.get("ref_combined")
    if ra is not None and rb is not None and abs(ra - rb) >= eps_ref:
        return 1 if ra > rb else -1
    return 0


def med(rows):
    """Median-Lauf je (config, doc), robust gegen Wiederholungen."""
    out = {}
    g = defaultdict(list)
    for r in rows:
        g[(r["config"], r["doc"])].append(r)
    for k, v in g.items():
        v = sorted(v, key=lambda x: (x.get("T") or 0))
        out[k] = v[len(v) // 2]
    return out


def boot(d, n=10000):
    rng = random.Random(SEED)
    ms = sorted(st.mean(rng.choices(d, k=len(d))) for _ in range(n))
    return round(ms[int(.025 * n)], 4), round(ms[int(.975 * n)], 4)


def paired(rows, a, b, metric):
    x = [(rows[(a, d)].get(metric), rows[(b, d)].get(metric)) for (c, d) in rows if c == a and (b, d) in rows]
    x = [(p, q) for p, q in x if p is not None and q is not None]
    if not x:
        return None
    diff = [p - q for p, q in x]
    res = {"n": len(x), "mean_a": round(st.mean(p for p, _ in x), 4), "mean_b": round(st.mean(q for _, q in x), 4), "median_diff": round(st.median(diff), 4)}
    if len(x) >= 2:
        res["ci95_mean_diff"] = boot(diff)
    nz = [v for v in diff if abs(v) > 1e-9]
    if len(x) >= 10 and len(nz) >= 5:
        from scipy.stats import wilcoxon
        res["wilcoxon_p"] = round(float(wilcoxon(nz, method="exact").pvalue), 4)
    return res


def summary(rows):
    g = defaultdict(list)
    for r in rows.values():
        g[r["config"]].append(r)
    out = {}
    for c, v in sorted(g.items()):
        f = lambda k: [x[k] for x in v if x.get(k) is not None]
        mean = lambda k: round(st.mean(f(k)), 4) if f(k) else None
        out[c] = {"n": len(v), "ok": sum(bool(x.get("ok")) for x in v), "compliant": sum(bool(x.get("compliant")) for x in v),
                  "failed_runs": sum(1 for x in v if x.get("rc") not in (0, None)), "vera_rules": mean("vera_rules"), "vera_checks": mean("vera_checks"), "T": mean("T"), "S": mean("S"), "Q": mean("Q"),
                  "ref_order": mean("ref_order"), "ref_role_f1": mean("ref_role_f1"), "ref_heading_f1": mean("ref_heading_f1"),
                  "wall_s_median": round(st.median(f("wall_s")), 1) if f("wall_s") else None, "wall_s_total": round(sum(f("wall_s")), 1), "peak_rss_mb_max": max(f("peak_rss_mb"), default=None), "credits": round(sum(f("credits")), 4)}
    return out


def wins(rows, a, b):
    w = l = t = 0
    detail = {}
    for (c, d), r in rows.items():
        if c == a and (b, d) in rows:
            s = compare(r, rows[(b, d)])
            w, l, t = w + (s > 0), l + (s < 0), t + (s == 0)
            detail[d] = s
    return {"win": w, "loss": l, "tie": t, "detail": detail}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--split", default="dev"); ap.add_argument("--base", default="b_baseline")
    a = ap.parse_args()
    all_rows = [row(p.parent) for p in sorted(RUNS.glob("*/*/run.json"))] + [row(p) for p in sorted((RUNS / "c_original").glob("*")) if p.is_dir()]
    if a.split == "variants":
        for r in all_rows:
            if r["type"] in ("scan_clean", "scan_noisy", "pdf20"):
                r["split"] = "variants"
    cols = ["config", "doc", "rep", "split", "type", "rc", "status", "ok", "integrity", "compliant", "vera_rules", "vera_checks", "T", "S", "Q", "conformance", "blockers", "req_fail", "req_fail_ids",
            "ref_order", "ref_role_f1", "ref_heading_f1", "ref_level", "ref_combined", "wall_s", "peak_rss_mb", "credits", "eval_credits", "ai_calls", "route", "route_rule", "optional_failed", "error"]
    with open(HERE / "results/matrix.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore"); w.writeheader(); w.writerows(all_rows)
    # Hauptwerte: jedes Dokument zählt genau einmal. Inhaltsgleiche Varianten (Scan, PDF 2.0) und Kontrollen separat.
    VARIANTS = ("scan_clean", "scan_noisy", "pdf20")
    rows = med([r for r in all_rows if r["split"] == a.split and (r["type"] not in VARIANTS or a.split == "variants")])
    summ = summary(rows)
    hdr = f"{'config':18s} {'n':>2} {'ok':>2} {'cmp':>3} {'fail':>4} {'vrules':>6} {'vchk':>7} {'T':>6} {'Q':>6} {'order':>6} {'role':>6} {'head':>6} {'med s':>6} {'cred':>6}"
    print(hdr)
    fmt = lambda v, n=6, p=3: (f"{v:{n}.{p}f}" if isinstance(v, (int, float)) else " " * (n - 1) + "-")
    for c, s in summ.items():
        print(f"{c:18s} {s['n']:2d} {s['ok']:2d} {s['compliant']:3d} {s['failed_runs']:4d} {fmt(s['vera_rules'],6,2)} {fmt(s['vera_checks'],7,1)} {fmt(s['T'])} {fmt(s['Q'])} {fmt(s['ref_order'])} {fmt(s['ref_role_f1'])} {fmt(s['ref_heading_f1'])} {fmt(s['wall_s_median'],6,1)} {fmt(s['credits'],6,3)}")
    print("\nDirekter Vergleich gegen", a.base)
    cmp = {}
    for c in summ:
        if c == a.base:
            continue
        cmp[c] = {"wins": wins(rows, c, a.base), "T": paired(rows, c, a.base, "T"), "vera_rules": paired(rows, c, a.base, "vera_rules"), "ref_combined": paired(rows, c, a.base, "ref_combined")}
        w = cmp[c]["wins"]
        print(f"  {c:18s} +{w['win']} -{w['loss']} ={w['tie']}   {w['detail']}")
    (HERE / f"results/analysis_{a.split}.json").write_text(json.dumps({"summary": summ, "versus_base": cmp, "base": a.base}, ensure_ascii=False, indent=1), encoding="utf-8")
