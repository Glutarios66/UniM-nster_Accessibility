"""Recompute the conformance status of stored pdfeval reports with the strict rule (<= 1.3.0) and ADR-0014."""
import glob, json, os, sys, collections, itertools
from pdfeval.catalog import load_scoring
from pdfeval.scoring import conformance, conformance_strict
cfg = load_scoring()
root = "/Users/talhayilmaz/Documents/Accessibility_Project"
paths = sorted(set(glob.glob(f"{root}/var/storage/runs/*/pdfeval/*.report.json") + glob.glob(f"{root}/out/**/*.report.json", recursive=True)
                   + glob.glob(f"{root}/var/storage/runs/*/pdfeval_report.json")))
seen, rows_all = set(), []
for p in paths:
    try: r = json.load(open(p))
    except Exception: continue
    if "requirements" not in r or not r["requirements"] or "rules" not in r["requirements"][0]: continue
    key = (r["input"].get("sha256"), r.get("semantic", {}).get("status"), r.get("methodology", {}).get("catalog_version"))
    if key in seen: continue
    seen.add(key)
    rows = [{"id": q["id"], "tier": q["tier"], "blocker": q["blocker"], "report_only": q.get("report_only", False),
             "s_score": q.get("s_score"), "t_score": q.get("t_score"),
             "rules": [{"test_type": x["test_type"], "status": x["status"], "score": x["score"]} for x in q["rules"]]} for q in r["requirements"]]
    rows_all.append({"file": r["input"]["file"], "ai": bool(r["scores"].get("S") is not None), "Q": r["scores"].get("Q"),
                     "T": r["scores"].get("T"), "integrity": (r.get("integrity") or {}).get("status"), "rows": rows, "path": p.replace(root + "/", "")})
def status(rows, c=None):
    if c: cfg.conformance = {**cfg.conformance, **c}
    s = conformance(rows, cfg)
    return s
base = dict(cfg.conformance)
trans = collections.Counter(); ai_list = []
for x in rows_all:
    old, new = conformance_strict(x["rows"], cfg), conformance(x["rows"], cfg)
    trans[(x["ai"], old, new)] += 1
    if x["ai"]: ai_list.append((x["file"][:45], x["Q"], old, new))
print("reports:", len(rows_all), "with AI:", sum(x["ai"] for x in rows_all))
for (ai, o, n), c in sorted(trans.items()): print(f"  {'mit KI ' if ai else 'ohne KI'}  {o:22s} -> {n:28s} {c}")
print("\nreports with AI (Q, strict -> new):")
for a in ai_list: print("  ", a)
# sensitivity on reports with AI
print("\nsensitivity (reports with AI): status counts per threshold set")
grid = list(itertools.product([0.90, 0.95, 0.98], [0.70, 0.80, 0.90], [0.40, 0.50, 0.60]))
res = {}
for dm, dn, sm in grid:
    cfg.conformance = {**base, "d_met": dm, "d_minor": dn, "s_minor": sm}
    res[(dm, dn, sm)] = tuple(conformance(x["rows"], cfg) for x in rows_all if x["ai"])
cfg.conformance = base
ref = res[(0.95, 0.80, 0.50)]
changed = {k: sum(a != b for a, b in zip(v, ref)) for k, v in res.items()}
print("  reference (0.95/0.80/0.50):", collections.Counter(ref))
print("  max files changing vs reference:", max(changed.values()), "of", len(ref), "| settings with no change:", sum(1 for v in changed.values() if v == 0), "of", len(grid))
for k, v in sorted(changed.items(), key=lambda kv: -kv[1])[:6]: print("   ", k, v, collections.Counter(res[k]))
# Q vs status agreement
rank = {"baseline_not_met": 0, "baseline_incomplete": 1, "baseline_met_with_findings": 2, "baseline_met": 3, "baseline_met_plus": 4}
ai = [x for x in rows_all if x["ai"] and x["Q"] is not None]
pairs = [(x["Q"], rank[conformance(x["rows"], cfg)]) for x in ai]
conc = disc = 0
for (q1, s1), (q2, s2) in itertools.combinations(pairs, 2):
    if q1 == q2 or s1 == s2: continue
    conc += (q1 - q2) * (s1 - s2) > 0; disc += (q1 - q2) * (s1 - s2) < 0
print(f"\nQ vs new status (AI reports, pairs with different Q and status): concordant {conc}, discordant {disc}")
json.dump({"transitions": {f"{'ai' if a else 'no_ai'}:{o}->{n}": c for (a, o, n), c in trans.items()},
           "ai_reports": ai_list, "sensitivity_changed_vs_reference": {str(k): v for k, v in changed.items()},
           "q_status_pairs": {"concordant": conc, "discordant": disc}, "n_reports": len(rows_all)},
          open(sys.argv[1], "w"), indent=1, ensure_ascii=False)
