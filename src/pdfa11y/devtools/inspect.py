"""Dump the structure tree of a PDF with the text actually behind each MCID."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pikepdf

from pdfa11y.adapters.layout.grounded import iter_page_primitives
from pdfa11y.pdfutil import pdf_text


def structure_tree(pdf_path: Path, max_text: int = 80) -> dict[str, Any]:
    texts: dict[tuple[int, int], str] = {}
    for prims in iter_page_primitives(pdf_path):
        for g in prims.glyphs:
            if g.existing_mcid is not None:
                k = (prims.index, g.existing_mcid)
                texts[k] = texts.get(k, "") + g.text
    with pikepdf.open(pdf_path) as pdf:
        page_index = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        info = {"pdf_version": str(pdf.pdf_version), "lang": pdf_text(pdf.Root.get("/Lang")) or None,
                "marked": bool(pdf.Root.get("/MarkInfo", {}).get("/Marked", False)),
                "title": None, "pdfua_part": None, "tree": None}
        try:
            meta = pdf.open_metadata()
            info["title"] = str(meta.get("dc:title")) if meta.get("dc:title") else None
            info["pdfua_part"] = meta.get("pdfuaid:part")
        except Exception:
            pass
        root = pdf.Root.get("/StructTreeRoot")
        if root is None:
            return info

        def walk(node, pg, depth):
            if depth > 200 or not isinstance(node, pikepdf.Dictionary):
                return None
            if "/Pg" in node:
                pg = page_index.get(node.Pg.objgen, pg)
            out: dict[str, Any] = {"role": str(node.get("/S", "?")).lstrip("/"), "kids": []}
            for key, name in (("/Alt", "alt"), ("/ActualText", "actual_text"), ("/Lang", "lang")):
                if key in node:
                    out[name] = pdf_text(node[key])
            if "/A" in node:
                a = node.A
                attrs = a if isinstance(a, pikepdf.Array) else [a]
                def val(v):
                    if isinstance(v, pikepdf.Array):
                        return [round(float(x), 2) if not isinstance(x, pikepdf.Name) else str(x).lstrip("/") for x in v]
                    return str(v).lstrip("/")
                out["attributes"] = [{str(k).lstrip("/"): val(v) for k, v in x.items()} for x in attrs
                                     if isinstance(x, pikepdf.Dictionary)]
            k = node.get("/K")
            kids = list(k) if isinstance(k, pikepdf.Array) else ([k] if k is not None else [])
            for kid in kids:
                if isinstance(kid, int) or (isinstance(kid, pikepdf.Object) and kid._type_code == pikepdf.ObjectType.integer):
                    out["kids"].append({"mcid": int(kid), "page": pg, "text": texts.get((pg, int(kid)), "")[:max_text]})
                elif isinstance(kid, pikepdf.Dictionary) and kid.get("/Type") == pikepdf.Name.MCR:
                    kpg = page_index.get(kid.Pg.objgen, pg) if "/Pg" in kid else pg
                    out["kids"].append({"mcid": int(kid.MCID), "page": kpg, "text": texts.get((kpg, int(kid.MCID)), "")[:max_text]})
                elif isinstance(kid, pikepdf.Dictionary) and kid.get("/Type") == pikepdf.Name.OBJR:
                    o = kid.get("/Obj")
                    out["kids"].append({"objr": str(o.get("/Subtype", "?")).lstrip("/") if o is not None else None})
                else:
                    c = walk(kid, pg, depth + 1)
                    if c:
                        out["kids"].append(c)
            return out

        k = root.get("/K")
        kids = list(k) if isinstance(k, pikepdf.Array) else ([k] if k is not None else [])
        info["tree"] = [walk(x, None, 0) for x in kids]
        return info


def render_tree(info: dict[str, Any]) -> str:
    lines = [f"PDF {info['pdf_version']}  Lang={info['lang']}  Marked={info['marked']}  "
             f"Title={info['title']!r}  pdfuaid:part={info['pdfua_part']}"]

    def rec(n, d):
        extra = ""
        if n.get("alt"):
            extra += f" Alt={n['alt'][:70]!r}"
        if n.get("attributes"):
            extra += f" A={n['attributes']}"
        mc = [k for k in n["kids"] if "mcid" in k]
        text = " ".join(k["text"] for k in mc).strip()
        mcs = ",".join(f"p{k['page']}:{k['mcid']}" for k in mc[:6]) + ("…" if len(mc) > 6 else "")
        objr = [k["objr"] for k in n["kids"] if "objr" in k]
        lines.append("  " * d + f"{n['role']}{extra}" + (f" [MCID {mcs}] {text[:70]!r}" if mc else "") +
                     (f" [OBJR {objr}]" if objr else ""))
        for k in n["kids"]:
            if "role" in k:
                rec(k, d + 1)
    for t in info.get("tree") or []:
        if t:
            rec(t, 0)
    if not info.get("tree"):
        lines.append("(no structure tree)")
    return "\n".join(lines)
