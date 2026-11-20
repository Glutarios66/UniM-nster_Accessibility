import json, statistics as st, sys
from collections import defaultdict
rows = [json.loads(l) for l in open(sys.argv[1])]
by = defaultdict(list)
for r in rows:
    by[r["config"]].append(r)
print(f"{'config':28} {'F1 clean':>9} {'F1 noisy':>9} {'uml':>6} {'s/scan(4p)':>10} {'s gpt p13':>9} {'load':>6} {'RSS MB':>7} err")
for cfg, rs in by.items():
    ok = [r for r in rs if "error" not in r]
    sc = [r for r in ok if r["doc"].startswith("scan")]
    cl = [r["f1"] for r in sc if "clean" in r["doc"]]; no = [r["f1"] for r in sc if "noisy" in r["doc"]]
    um = [r["umlaut_recall"] for r in sc]
    g = [r for r in ok if r["doc"] == "gpt_p13"]
    f = lambda xs: f"{st.mean(xs):.4f}" if xs else "-"
    print(f"{cfg:28} {f(cl):>9} {f(no):>9} {f(um):>6} {st.mean(r['wall_s'] for r in sc) if sc else 0:10.1f} "
          f"{g[0]['wall_s'] if g else 0:9.1f} {st.mean(r['t']['load'] for r in ok) if ok else 0:6.1f} "
          f"{max((r['peak_rss_mb'] or 0) for r in ok) if ok else 0:7.0f} {len(rs) - len(ok)}")
