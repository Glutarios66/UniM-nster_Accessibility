"""Credits spent so far by the technology-test runs (higher of the two uniGPT figures) -> remaining budget."""
import glob, json, sys
runs, cap, per_run = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
spent = 0.0
for m in glob.glob(f"{runs}/*/*/manifest.json"):
    try:
        a = json.load(open(m))["metrics"]["ai"]
        spent += max(a.get("unigpt_credits") or 0, a.get("unigpt_reported_cost") or 0)
    except Exception:
        pass
print(f"{max(0.0, min(per_run, cap - spent)):.6f}")
