import json, sys, glob
from pathlib import Path
import pdfeval
from pdfeval.runner import evaluate
print("using", pdfeval.__file__, file=sys.stderr)
root = Path("/Users/talhayilmaz/Documents/Accessibility_Project")
S = Path(sys.argv[2])
files = sorted(set(glob.glob(str(S.parent / "e5/after/baseline/*/remediated.pdf")) + glob.glob(str(root / "out/batch_2026-11-15_220738/*.pdf"))
                   + glob.glob(str(root / "out/batch_2026-11-16_101134/*.pdf")) + [str(root / "out/gpt_captionfix/remediated.pdf")]
                   + glob.glob(str(root / "Test Files/*.pdf")) + glob.glob(sys.argv[3] + "/*/*.pdf")))
out = {}
for f in files:
    try:
        r = evaluate(Path(f), use_verapdf=False)
    except Exception as e:
        out[f] = {"error": repr(e)}; continue
    rules = {}
    for q in r.requirements:
        for x in q.rules:
            if x.test_type == "D":
                rules[x.rule_id] = {"status": x.status, "score": x.score, "inst": x.instances,
                                    "fails": sorted(f"{fd.page}|{fd.object}|{fd.message[:60]}|{(fd.evidence or '')[:50]}" for fd in x.findings if fd.status == "fail")}
    out[f] = {"T": r.scores["T"], "status": r.conformance_status, "rules": rules}
json.dump(out, open(sys.argv[1], "w"), indent=0)
print(len(files), "files", file=sys.stderr)
