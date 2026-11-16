"""Monotonicity of the new status: a mutated (worse) PDF never gets a better status than its seed (no AI; a scripted
judge gives every semantic item 4, so the status depends only on the deterministic part)."""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, "tests")
from conftest import build, GOOD  # noqa: E402  test-only builders
from pdfeval.validation.mutations import MUTATIONS, apply, NotApplicableMutation
import pdfeval.runner as runner
from pdfeval.semantic.providers import ModelReply, Provider

class Judge(Provider):
    name = "scripted-test"; local = True
    def __init__(self): super().__init__("adr14-monotonicity")
    def available(self): return True, "test"
    def complete(self, system, user, images, max_tokens):
        return ModelReply(json.dumps({"score": 4, "rationale": "r", "evidence": "e", "confidence": 0.9}), 1, 1, 0, 0, self.model, {})

runner.build_provider = lambda *a, **k: Judge()
rank = {"integrity_failed": -1, "baseline_not_met": 0, "baseline_incomplete": 1, "baseline_met_with_findings": 2, "baseline_met": 3, "baseline_met_plus": 4}
d = Path(tempfile.mkdtemp())
seed = Path(sys.argv[2]) if len(sys.argv) > 2 else build(GOOD, d / "good.pdf")
base = runner.evaluate(seed, verapdf_profiles=("ua2",))
b_new, b_old = base.conformance_status, base.scores["conformance_status_strict"]
print("seed:", b_new, "| strict:", b_old)
rows, viol = [], 0
for m in MUTATIONS:
    try: mp = apply(seed, m, d / f"{m.id}.pdf")
    except NotApplicableMutation: continue
    r = runner.evaluate(mp, verapdf_profiles=("ua2",))
    new, old = r.headline_status, r.scores["conformance_status_strict"]
    bad = rank[new] > rank[b_new]
    viol += bad
    rows.append({"mutation": m.id, "new": new, "strict": old, "worse_than_seed_new": rank[new] < rank[b_new],
                 "worse_than_seed_strict": rank.get(old, 0) < rank[b_old], "violation": bad,
                 "assessments": {q.id: q.assessment for q in r.requirements if q.assessment in ("minor", "not_met")}})
    print(f"  {m.id:24s} new={new:28s} strict={old:20s} {'VIOLATION' if bad else ''} {rows[-1]['assessments']}")
print(f"mutations: {len(rows)}, monotonicity violations: {viol}, lower than seed: new {sum(r['worse_than_seed_new'] for r in rows)}, strict {sum(r['worse_than_seed_strict'] for r in rows)}")
json.dump({"seed": {"new": b_new, "strict": b_old}, "mutations": rows, "violations": viol}, open(sys.argv[1], "w"), indent=1)
