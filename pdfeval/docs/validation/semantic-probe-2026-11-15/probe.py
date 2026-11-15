"""Scores only the affected item (PER-08-S1 page / PER-13-S1 table) of control and mutant with the judge model."""
import json, sys
from pathlib import Path
from pdfeval.catalog import default_catalog, load_scoring
from pdfeval.checks import base as checks_base
from pdfeval.facts import extract
from pdfeval.render import Renderer
from pdfeval.semantic.engine import SemanticEngine
from pdfeval.semantic.inputs import BUILDERS
from pdfeval.semantic.providers import build_provider

man = json.load(open(sys.argv[1])); out_path = sys.argv[2]
cat = default_catalog(); cfg = load_scoring()
rules = {r.rule_id: r for r in cat.rules}
prov = build_provider("unigpt", "DeepSeek-V4-Flash")
engine = SemanticEngine(prov, {**cfg.semantic, "repeats": 1}, cache_dir=None, seed=cfg.sampling["seed"])
res = []
for m in man:
    rule = rules["PER-08-S1" if m["kind"] == "heading" else "PER-13-S1"]
    for variant in ("control", "mutant"):
        pdf = Path(m[variant]); f = extract(pdf)
        ctx = checks_base.CheckContext(facts=f, thresholds=cfg.thresholds, sampling=cfg.sampling, renderer=Renderer(pdf))
        items = [it for it in BUILDERS[rule.semantic.task](ctx, rule.semantic.params) if it.item_id == m["item"]]
        if not items:
            res.append({**m, "variant": variant, "rule": rule.rule_id, "version": rule.version, "error": "item not built"}); continue
        r = engine._item(rule, items[0])
        res.append({"kind": m["kind"], "seed": m["seed"], "item": m["item"], "variant": variant, "rule": rule.rule_id,
                    "version": rule.version, "status": r.status, "score": r.median, "confidence": r.confidence,
                    "rationale": r.rationale, "evidence": r.evidence, "reason": r.reason, "data": items[0].data[:1500]})
        print(rule.rule_id, rule.version, m["seed"][:25], m["item"], variant, r.status, r.median, flush=True)
json.dump({"model": prov.model, "results": res, "totals": engine.totals()}, open(out_path, "w"), indent=1, ensure_ascii=False)
