"""T6b reading order with a hand-checked reference (replaces the Apple-Vision order for multi-column pages).

The Apple Vision reference of T2 reads two-page spreads and columns row by row across the gap ("Das Studium startet
in der / Sollte Ihr Fach nicht zu finden / Regel mit einer ..."); tools that read the same wrong way scored high.
Here the reference is built from reading regions fixed by hand after looking at the rendered pages: regions are read
in the given order, top to bottom inside each region (pdfplumber words inside the crop box). Running headers
(top < 35 pt) are artifacts and excluded, as in the structure tree.

python bench_order.py build                 -> results/T6b_reading_order_reference.json   (needs pdfplumber)
python bench_order.py score RUN_DIR [...]   -> similarity of the structure-tree word order per page (stdlib only)
"""

from __future__ import annotations

import json
import sys
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.argv, ARGS = sys.argv[:1] + ["-"], sys.argv[1:]
import bench_collect as B  # noqa: E402

DOC = "Informationen für Erstsemester"
TOP = 35.0
W2 = 325.984  # half of a two-page spread (651.969 pt)
REGIONS = {  # page index -> reading regions (x0, top, x1, bottom) in pdfplumber coordinates
    0: [(0, 0, 326, 539)],                                                   # cover
    7: [(0, TOP, W2, 320), (0, 320, 170, 539), (170, 320, W2, 539), (W2, TOP, 652, 539)],  # heading, 2 columns, quote
    15: [(0, TOP, W2, 539), (W2, TOP, 652, 539)],                             # spread: left page, right page
    23: [(0, TOP, W2, 539), (W2, TOP, 652, 539)],
    31: [(0, 0, 326, 539)],                                                  # back cover
}
REF = B.OUT / "T6b_reading_order_reference.json"


def build() -> None:
    import pdfplumber
    out = {"doc": DOC, "regions": {str(k): v for k, v in REGIONS.items()}, "words": {}}
    with pdfplumber.open(HERE.parents[2] / "Test Files" / f"{DOC}.pdf") as d:
        for pi, regs in REGIONS.items():
            ws = []
            for (x0, top, x1, bot) in regs:
                ws += B.words(d.pages[pi].crop((x0, top, x1, bot), strict=False).extract_text() or "")
            out["words"][str(pi)] = ws
    REF.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("->", REF)


def score(run_dirs: list[str]) -> list[dict]:
    ref = json.loads(REF.read_text(encoding="utf-8"))["words"]
    rows = []
    for d in run_dirs:
        ir = json.loads((Path(d) / "ir.json").read_text(encoding="utf-8"))
        tw = B.tree_order_words(ir, list(REGIONS))
        sims = {pi: round(SequenceMatcher(None, tw.get(pi, [])[:4000], ref[str(pi)][:4000], autojunk=False).ratio(), 3)
                for pi in REGIONS}
        rows.append({"run": Path(d).name, "mean": round(sum(sims.values()) / len(sims), 3), "pages": sims})
        print(f"{Path(d).name:28s} {rows[-1]['mean']:.3f} {sims}")
    return rows


if __name__ == "__main__":
    build() if ARGS[0] == "build" else score(ARGS[1:])
