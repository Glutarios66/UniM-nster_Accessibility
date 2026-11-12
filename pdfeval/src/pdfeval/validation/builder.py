"""Erzeugt getaggte Test-PDFs aus einer Spezifikation (unabhängig von jedem Remediation-System).

Jedes Inhaltselement wird mit eigener MCID gezeichnet; Strukturbaum, ParentTree, OBJR, Attribute und
Metadaten werden explizit aufgebaut, sodass Pass-, Fail- und N/A-Fälle gezielt erzeugt werden können.
Schrift: Helvetica (Standard-14, WinAnsiEncoding) – Text ist ableitbar abgebildet, aber nicht eingebettet
(veraPDF meldet daher 8.4.5.5.1; die eigenen Unicode-Prüfungen bestehen).
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import pikepdf

NS20 = "http://iso.org/pdf2/ssn"
W, H = 595.0, 842.0
MARGIN = 60.0


def _esc(s: str) -> bytes:
    return s.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


@dataclass
class Page:
    ops: list[bytes] = field(default_factory=list)
    mcid: int = 0
    parents: list = field(default_factory=list)  # index = MCID -> struct elem
    annots: list = field(default_factory=list)
    y: float = H - MARGIN


class Builder:
    def __init__(self, lang: Optional[str] = "en", title: Optional[str] = "Test document", display_doc_title: bool = True,
                 marked: bool = True, tagged: bool = True, tabs: Optional[str] = "S", namespace: bool = True):
        self.pdf = pikepdf.new()
        self.lang, self.title, self.ddt, self.marked, self.tagged, self.tabs_mode = lang, title, display_doc_title, marked, tagged, tabs
        self.font = self.pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                              BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))
        self.fontb = self.pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                               BaseFont=pikepdf.Name("/Helvetica-Bold"), Encoding=pikepdf.Name.WinAnsiEncoding))
        self.root = self.pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructTreeRoot))
        self.ns = self.pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Namespace, NS=pikepdf.String(NS20))) if namespace else None
        self.doc = self._elem("Document", self.root)
        self.root.K = pikepdf.Array([self.doc])
        self.pages: list[Page] = []
        self.page_objs: list[pikepdf.Dictionary] = []
        self.next_key = 0
        self.nums: list = []
        self.images: dict[str, pikepdf.Stream] = {}
        self.fields: list = []
        self.open_js: Optional[str] = None
        self.page_extra: list[dict] = []
        self.outline: list[tuple[str, int]] = []
        self.ids = 0
        self._pending: dict = {}  # annotation objgen -> owning struct elem (StructParent assigned in save)
        self.new_page()

    # -- low level ---------------------------------------------------------
    def _elem(self, role: str, parent, **kw) -> pikepdf.Dictionary:
        d = pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=pikepdf.Name("/" + role), P=parent)
        if self.ns is not None:
            d.NS = self.ns
        for k, v in kw.items():
            if v is not None:
                d[f"/{k}"] = v
        return self.pdf.make_indirect(d)

    def _add_kid(self, parent, kid) -> None:
        k = parent.get("/K")
        if k is None:
            parent.K = pikepdf.Array([kid])
        elif isinstance(k, pikepdf.Array):
            k.append(kid)
        else:
            parent.K = pikepdf.Array([k, kid])

    def new_page(self) -> Page:
        self.pages.append(Page())
        self.page_extra.append({})
        return self.pages[-1]

    @property
    def page(self) -> Page:
        return self.pages[-1]

    def _need(self, h: float) -> None:
        if self.page.y - h < MARGIN:
            self.new_page()

    def _mc(self, tag: str, elem, body: bytes) -> None:
        p = self.page
        if self.tagged and elem is not None:
            p.ops.append(f"/{tag} <</MCID {p.mcid}>> BDC\n".encode() + body + b"EMC\n")
            self._add_kid(elem, p.mcid)
            elem.Pg = self._page_ref(len(self.pages) - 1)
            p.parents.append(elem)
            p.mcid += 1
        else:
            p.ops.append(body)

    def _page_ref(self, i: int):
        while len(self.page_objs) <= i:
            self.page_objs.append(self.pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Page)))
        return self.page_objs[i]

    def _text(self, text: str, size: float, x: float, y: float, bold: bool = False, color=(0, 0, 0)) -> bytes:
        f = "/F2" if bold else "/F1"
        return (f"BT {color[0]} {color[1]} {color[2]} rg {f} {size} Tf {x} {y} Td (".encode() + _esc(text) + b") Tj ET\n")

    # -- content -----------------------------------------------------------
    def heading(self, level: int, text: str, parent=None, role: Optional[str] = None) -> pikepdf.Dictionary:
        size = {1: 20, 2: 16, 3: 13}.get(level, 12)
        self._need(size * 2)
        self.page.y -= size * 1.6
        e = self._elem(role or f"H{level}", parent or self.doc)
        self._add_kid(parent or self.doc, e)
        self._mc(role or f"H{level}", e, self._text(text, size, MARGIN, self.page.y, bold=True))
        self.outline.append((text, len(self.pages) - 1))
        return e

    def paragraph(self, text: str, parent=None, lang: Optional[str] = None, color=(0, 0, 0), size: float = 10.5,
                  role: str = "P") -> pikepdf.Dictionary:
        words = text.split()
        lines, cur = [], ""
        for w in words:
            if len(cur) + len(w) + 1 > 90:
                lines.append(cur)
                cur = w
            else:
                cur = f"{cur} {w}".strip()
        if cur:
            lines.append(cur)
        e = self._elem(role, parent or self.doc, Lang=pikepdf.String(lang) if lang else None)
        self._add_kid(parent or self.doc, e)
        for ln in lines:
            self._need(size * 1.5)
            self.page.y -= size * 1.4
            self._mc(role, e, self._text(ln, size, MARGIN, self.page.y, color=color))
        self.page.y -= 4
        return e

    def artifact_text(self, text: str, y: Optional[float] = None, subtype: Optional[str] = "Footer", typ: str = "Pagination") -> None:
        props = f"<</Type /{typ}" + (f" /Subtype /{subtype}" if subtype else "") + ">>"
        body = self._text(text, 8, MARGIN, y if y is not None else 30)
        self.page.ops.append(f"/Artifact {props} BDC\n".encode() + body + b"EMC\n" if self.tagged else body)

    def rule_line(self, artifact: bool = True) -> None:
        body = f"0.5 w {MARGIN} {self.page.y - 6} m {W - MARGIN} {self.page.y - 6} l S\n".encode()
        self.page.y -= 10
        self.page.ops.append(b"/Artifact BMC\n" + body + b"EMC\n" if artifact and self.tagged else body)

    def _image(self, name: str, w: int = 40, h: int = 30) -> str:
        if name not in self.images:
            raw = bytes((x * 7 % 256, y * 9 % 256, (x + y) * 5 % 256) [c] for y in range(h) for x in range(w) for c in range(3))
            self.images[name] = self.pdf.make_stream(zlib.compress(raw), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image,
                                                     Width=w, Height=h, ColorSpace=pikepdf.Name.DeviceRGB, BitsPerComponent=8,
                                                     Filter=pikepdf.Name.FlateDecode)
        return name

    def figure(self, alt: Optional[str] = "Bar chart of sales per quarter rising from 10 to 40.", caption: Optional[str] = None,
               parent=None, actual_text: Optional[str] = None, artifact: bool = False, width: float = 240, height: float = 150,
               caption_position: str = "last", group: bool = False, bbox_attr: bool = True) -> Optional[pikepdf.Dictionary]:
        self._need(height + 40)
        self.page.y -= height + 10
        name = self._image("Im1")
        body = f"q {width} 0 0 {height} {MARGIN} {self.page.y} cm /{name} Do Q\n".encode()
        if artifact:
            self.page.ops.append(b"/Artifact <</Type /Layout>> BDC\n" + body + b"EMC\n" if self.tagged else body)
            return None
        container = parent or self.doc
        if caption and group:
            container = self._elem("Div", parent or self.doc)
            self._add_kid(parent or self.doc, container)
        attrs = pikepdf.Dictionary(O=pikepdf.Name.Layout, BBox=pikepdf.Array([MARGIN, self.page.y, MARGIN + width, self.page.y + height]))
        fig = self._elem("Figure", container, Alt=pikepdf.String(alt) if alt is not None else None,
                         ActualText=pikepdf.String(actual_text) if actual_text else None, A=attrs if bbox_attr else None)
        cap_parent = container if group else fig  # default: Caption is a child of the Figure (PDF 2.0 / ISO 32005)
        self._add_kid(container, fig)
        if caption and caption_position == "first":
            self._caption(caption, cap_parent, y=self.page.y + height + 4)
        self._mc("Figure", fig, body)
        if caption and caption_position == "last":
            self.page.y -= 14
            self._caption(caption, cap_parent, y=self.page.y)
        return fig

    def _caption(self, text: str, parent, y: float):
        c = self._elem("Caption", parent)
        self._add_kid(parent, c)
        self._mc("Caption", c, self._text(text, 9, MARGIN, y))
        return c

    def bullet_list(self, items: list[str], numbering: Optional[str] = "Disc", parent=None, tag_as_list: bool = True,
                    marker: str = "•") -> pikepdf.Dictionary:
        attrs = pikepdf.Dictionary(O=pikepdf.Name.List, ListNumbering=pikepdf.Name("/" + numbering)) if numbering else None
        if not tag_as_list:
            for it in items:
                self.paragraph(f"{marker} {it}", parent=parent)
            return None
        lst = self._elem("L", parent or self.doc, A=attrs)
        self._add_kid(parent or self.doc, lst)
        for k, it in enumerate(items):
            self._need(16)
            self.page.y -= 15
            li = self._elem("LI", lst)
            self._add_kid(lst, li)
            lbl = self._elem("Lbl", li)
            self._add_kid(li, lbl)
            body = self._elem("LBody", li)
            self._add_kid(li, body)
            m = marker if numbering != "Decimal" else f"{k + 1}."
            self._mc("Lbl", lbl, self._text(m, 10.5, MARGIN + 6, self.page.y))
            self._mc("LBody", body, self._text(it, 10.5, MARGIN + 22, self.page.y))
        return lst

    def table(self, rows: list[list[str]], header: bool = True, scope: bool = True, parent=None, caption: Optional[str] = None,
              header_role: str = "TH", as_paragraphs: bool = False) -> pikepdf.Dictionary:
        """``as_paragraphs``: the same visible table, but every row is tagged as one P (a table the remediation
        did not recognise; PER-13-S2)."""
        if as_paragraphs:
            if caption:
                self.paragraph(caption, parent=parent)
            colw = 110
            for ri, row in enumerate(rows):
                self._need(18)
                self.page.y -= 16
                p = self._elem("P", parent or self.doc)
                self._add_kid(parent or self.doc, p)
                for ci, cell in enumerate(row):
                    self._mc("P", p, self._text(cell, 10, MARGIN + ci * colw, self.page.y, bold=header and ri == 0))
                self.page.ops.append(b"/Artifact BMC\n" + f"0.3 w {MARGIN} {self.page.y - 3} m {MARGIN + colw * len(row)} "
                                     f"{self.page.y - 3} l S\n".encode() + b"EMC\n" if self.tagged else b"")
            return p
        t = self._elem("Table", parent or self.doc)
        self._add_kid(parent or self.doc, t)
        if caption:
            self.page.y -= 14
            self._caption(caption, t, y=self.page.y)
        colw = 110
        for ri, row in enumerate(rows):
            self._need(18)
            self.page.y -= 16
            tr = self._elem("TR", t)
            self._add_kid(t, tr)
            for ci, cell in enumerate(row):
                is_h = header and ri == 0
                role = header_role if is_h else "TD"
                a = pikepdf.Dictionary(O=pikepdf.Name.Table, Scope=pikepdf.Name.Column) if (is_h and scope and role == "TH") else None
                c = self._elem(role, tr, A=a)
                self._add_kid(tr, c)
                self._mc(role, c, self._text(cell, 10, MARGIN + ci * colw, self.page.y, bold=is_h))
            self.page.ops.append(b"/Artifact BMC\n" + f"0.3 w {MARGIN} {self.page.y - 3} m {MARGIN + colw * len(row)} {self.page.y - 3} l S\n".encode()
                                 + b"EMC\n" if self.tagged else b"")
        return t

    def link(self, text: str, uri: str = "https://www.w3.org/WAI/", parent=None, tagged_annot: bool = True,
             contents: Optional[str] = None, rect_size: Optional[tuple[float, float]] = None) -> None:
        self._need(16)
        self.page.y -= 15
        p = self._elem("P", parent or self.doc)
        self._add_kid(parent or self.doc, p)
        lk = self._elem("Link", p)
        self._add_kid(p, lk)
        x, y = MARGIN, self.page.y
        w = rect_size[0] if rect_size else len(text) * 5.2
        h = rect_size[1] if rect_size else 12
        self._mc("Link", lk, self._text(text, 10.5, x, y, color=(0, 0, 0.8)))
        annot = self.pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Rect=[x, y - 2, x + w, y - 2 + h], Border=[0, 0, 0],
            A=pikepdf.Dictionary(S=pikepdf.Name.URI, URI=pikepdf.String(uri))))
        if contents is not None:
            annot.Contents = pikepdf.String(contents)
        if tagged_annot and self.tagged:
            self._add_kid(lk, pikepdf.Dictionary(Type=pikepdf.Name.OBJR, Obj=annot, Pg=self._page_ref(len(self.pages) - 1)))
            self._pending[annot.objgen] = lk
        self.page.annots.append(annot)

    def text_field(self, name: str, tu: Optional[str] = "E-mail address", required: bool = False, js_validate: Optional[str] = None,
                   in_struct: bool = True, ft: str = "Tx", password: bool = False) -> None:
        self._need(30)
        self.page.y -= 26
        ff = (2 if required else 0) | (8192 if password else 0)
        w = self.pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, FT=pikepdf.Name("/" + ft),
                                                      T=pikepdf.String(name), Rect=[MARGIN, self.page.y, MARGIN + 200, self.page.y + 20],
                                                      Ff=ff, F=4))
        if tu is not None:
            w.TU = pikepdf.String(tu)
        if js_validate:
            w.AA = pikepdf.Dictionary(V=pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String(js_validate)))
        if in_struct and self.tagged:
            fe = self._elem("Form", self.doc)
            self._add_kid(self.doc, fe)
            self._add_kid(fe, pikepdf.Dictionary(Type=pikepdf.Name.OBJR, Obj=w, Pg=self._page_ref(len(self.pages) - 1)))
            self._pending[w.objgen] = fe
        self.page.annots.append(w)
        self.fields.append(w)

    def media(self, contents: Optional[str] = "Video: product demo with captions", autoplay: bool = False) -> None:
        self._need(60)
        self.page.y -= 60
        a = self.pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Screen,
                                                      Rect=[MARGIN, self.page.y, MARGIN + 160, self.page.y + 50]))
        if contents is not None:
            a.Contents = pikepdf.String(contents)
        if autoplay:
            a.AA = pikepdf.Dictionary(PO=pikepdf.Dictionary(S=pikepdf.Name.Rendition, OP=0))
        if self.tagged:
            ae = self._elem("Annot", self.doc)
            self._add_kid(self.doc, ae)
            self._add_kid(ae, pikepdf.Dictionary(Type=pikepdf.Name.OBJR, Obj=a, Pg=self._page_ref(len(self.pages) - 1)))
            self._pending[a.objgen] = ae
        self.page.annots.append(a)

    def untagged_text(self, text: str) -> None:
        self.page.y -= 14
        self.page.ops.append(self._text(text, 10.5, MARGIN, self.page.y))

    # -- save --------------------------------------------------------------
    def save(self, path: Path, outline: bool = False, page_duration: Optional[float] = None) -> Path:
        pdf = self.pdf
        num_entries = []
        for i, pg in enumerate(self.pages):
            po = self._page_ref(i)
            po.MediaBox = [0, 0, W, H]
            res = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=self.font, F2=self.fontb))
            if self.images:
                res.XObject = pikepdf.Dictionary({f"/{k}": v for k, v in self.images.items()})
            po.Resources = res
            po.Contents = pdf.make_stream(b"".join(pg.ops))
            if self.tagged and pg.parents:
                po.StructParents = self.next_key
                num_entries.append((self.next_key, pdf.make_indirect(pikepdf.Array(pg.parents))))
                self.next_key += 1
            if pg.annots:
                po.Annots = pikepdf.Array(pg.annots)
                if self.tabs_mode:
                    po.Tabs = pikepdf.Name("/" + self.tabs_mode)
            if page_duration is not None:
                po.Dur = page_duration
            pdf.pages.append(pikepdf.Page(po))
        if self.tagged:
            pdf.Root.StructTreeRoot = self.root
            self.root.ParentTree = pdf.make_indirect(pikepdf.Dictionary(Nums=pikepdf.Array(
                [x for k, v in num_entries for x in (k, v)] + [x for k, v in self._annot_parents() for x in (k, v)])))
            self.root.ParentTreeNextKey = self.next_key
            if self.ns is not None:
                self.root.Namespaces = pikepdf.Array([self.ns])
        if self.marked:
            pdf.Root.MarkInfo = pikepdf.Dictionary(Marked=True)
        if self.lang:
            pdf.Root.Lang = pikepdf.String(self.lang)
        if self.ddt:
            pdf.Root.ViewerPreferences = pikepdf.Dictionary(DisplayDocTitle=True)
        if self.fields:
            pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(self.fields))
        if getattr(self, "page_open_action", None):
            pdf.pages[0].obj.AA = pikepdf.Dictionary(O=pikepdf.Dictionary(S=pikepdf.Name("/" + self.page_open_action),
                                                                         F=pikepdf.String("https://example.org/submit")))
        if self.open_js:
            pdf.Root.OpenAction = pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String(self.open_js))
        if self.title is not None:
            with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
                meta["dc:title"] = self.title
            pdf.docinfo["/Title"] = pikepdf.String(self.title)
        if outline and self.outline:
            with pdf.open_outline() as ol:
                for t, pi in self.outline:
                    ol.root.append(pikepdf.OutlineItem(t, pi))
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        pdf.save(path, min_version="2.0")
        return path

    def _annot_parents(self):
        out = []
        for pg in self.pages:
            for a in pg.annots:
                pending = self._pending.get(a.objgen)
                if pending is not None:
                    a.StructParent = self.next_key
                    out.append((self.next_key, pending))
                    self.next_key += 1
        return out


def build(spec: dict[str, Any], path: Path) -> Path:
    """Declarative entry point used by fixtures and mutation tests."""
    b = Builder(**spec.get("doc", {}))
    for item in spec.get("content", []):
        args = {k: v for k, v in item.items() if k != "kind"}
        getattr(b, item["kind"])(**args)
    if spec.get("open_js"):
        b.open_js = spec["open_js"]
    b.page_open_action = spec.get("page_open_action")
    return b.save(path, outline=spec.get("outline", False), page_duration=spec.get("page_duration"))
