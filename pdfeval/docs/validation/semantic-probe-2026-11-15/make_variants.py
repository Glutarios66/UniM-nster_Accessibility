"""Builds the probe set for PER-08-S1 and PER-13-S1 from remediated Test Files outputs (no AI).

heading: a short paragraph containing a digit (statistic-like) on a page with headings -> retagged as H2.
         control = unchanged file.
table:   first table whose first row holds >= 2 TH and which has >= 1 data row: every TH gets an /ID; the data cells
         get /Headers pointing to the TH of their own column (table_ok) or of the next column (table_bad).
"""
import json, re, sys, glob, os
from pathlib import Path
import pikepdf
from pdfeval.facts import extract

seeds = sorted(glob.glob(sys.argv[1] + "/baseline/*/remediated.pdf"))
out_dir = Path(sys.argv[2]); out_dir.mkdir(parents=True, exist_ok=True)
manifest = []
HEAD = {"H1", "H2", "H3", "H4", "H5", "H6", "H", "Title"}
for seed in seeds:
    name = Path(seed).parent.name[:40]
    f = extract(Path(seed))
    role = lambda e: e.role or e.raw_role
    text = lambda i: f.elem_text(i, 200).strip()
    pages_with_head = {f.elem_pages(e.idx)[0] for e in f.elems if role(e) in HEAD and f.elem_pages(e.idx)}
    cand = None
    for i in f.doc_order():
        e = f.elems[i]
        if role(e) != "P" or not e.objgen or not f.elem_pages(i):
            continue
        t = text(i)
        if 4 <= len(t) <= 60 and re.search(r"\d", t) and f.elem_pages(i)[0] in pages_with_head:
            cand = (i, t, f.elem_pages(i)[0]); break
    if cand:
        i, t, pg = cand
        ctrl = out_dir / f"{name}__heading_ctrl.pdf"; mut = out_dir / f"{name}__heading_mut.pdf"
        with pikepdf.open(seed) as pdf:
            pdf.save(ctrl)
            pdf.get_object(f.elems[i].objgen).S = pikepdf.Name.H2
            pdf.save(mut)
        manifest.append({"kind": "heading", "seed": name, "page": pg, "item": f"page {pg + 1}", "text": t,
                         "control": str(ctrl), "mutant": str(mut)})
    # tables
    for t_el in [e for e in f.elems if role(e) == "Table"]:
        rows = []
        for c in t_el.children:
            ce = f.elems[c]
            if role(ce) == "TR": rows.append(ce)
            elif role(ce) in ("THead", "TBody", "TFoot"): rows += [f.elems[g] for g in ce.children if role(f.elems[g]) == "TR"]
        if len(rows) < 2: continue
        head = [f.elems[c] for c in rows[0].children]
        if len(head) < 2 or any(role(h) != "TH" or not h.objgen for h in head): continue
        data = [[f.elems[c] for c in r.children] for r in rows[1:]]
        if not any(any(role(c) == "TD" for c in r) for r in data): continue
        variants = {}
        for kind, shift in (("table_ok", 0), ("table_bad", 1)):
            p = out_dir / f"{name}__{kind}.pdf"
            with pikepdf.open(seed) as pdf:
                ids = []
                for k, h in enumerate(head):
                    o = pdf.get_object(h.objgen); hid = f"pdfeval-th-{t_el.idx}-{k}"; o.ID = pikepdf.String(hid); ids.append(hid)
                for r in data:
                    for col, c in enumerate(r):
                        if role(c) == "TD" and c.objgen:
                            o = pdf.get_object(c.objgen)
                            hd = pikepdf.Array([pikepdf.String(ids[(col + shift) % len(ids)])])
                            a = o.get("/A")
                            if isinstance(a, pikepdf.Dictionary) and a.get("/O") == pikepdf.Name.Table:
                                a.Headers = hd
                            else:  # Table attribute object (ISO 32000-1, 14.8.5.7); other owners are kept
                                d = pikepdf.Dictionary(O=pikepdf.Name.Table, Headers=hd)
                                o.A = pikepdf.Array(([*a] if isinstance(a, pikepdf.Array) else ([a] if a is not None else [])) + [d])
                pdf.save(p)
            variants[kind] = str(p)
        manifest.append({"kind": "table", "seed": name, "item": f"table#{t_el.idx}", "page": t_el.page,
                         "control": variants["table_ok"], "mutant": variants["table_bad"],
                         "cols": len(head), "rows": len(rows)})
        break
json.dump(manifest, open(out_dir / "manifest.json", "w"), indent=1, ensure_ascii=False)
for m in manifest: print(m["kind"], m["seed"], m["item"], m.get("text", ""), m.get("cols", ""), m.get("rows", ""))
