"""Einmalige, vollständige Faktenextraktion aus einem beliebigen PDF.

Alle Regeln arbeiten auf diesen Fakten ("test input").  Die Extraktion ist
deterministisch: gleiche Datei -> gleiche Fakten (keine Zeitstempel, stabile
Sortierung).
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import pikepdf
from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LTChar, LTCurve, LTFigure, LTImage, LTLine, LTRect
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.psparser import PSLiteral

log = logging.getLogger(__name__)
logging.getLogger("pdfminer").setLevel(logging.ERROR)

NS_PDF17 = "http://iso.org/pdf/ssn"
NS_PDF20 = "http://iso.org/pdf2/ssn"
NS_MATHML = "http://www.w3.org/1998/Math/MathML"
STD17 = {"Document", "Part", "Art", "Sect", "Div", "BlockQuote", "Caption", "TOC", "TOCI", "Index", "NonStruct",
         "Private", "P", "H", "H1", "H2", "H3", "H4", "H5", "H6", "L", "LI", "Lbl", "LBody", "Table", "TR", "TH", "TD",
         "THead", "TBody", "TFoot", "Span", "Quote", "Note", "Reference", "BibEntry", "Code", "Link", "Annot", "Ruby",
         "RB", "RT", "RP", "Warichu", "WT", "WP", "Figure", "Formula", "Form"}
STD20 = {"Document", "DocumentFragment", "Part", "Sect", "Div", "Aside", "NonStruct", "P", "H", "H1", "H2", "H3",
         "H4", "H5", "H6", "Title", "FENote", "Sub", "Lbl", "Span", "Em", "Strong", "Link", "Annot", "Form", "Ruby",
         "RB", "RT", "RP", "Warichu", "WT", "WP", "L", "LI", "LBody", "Table", "TR", "TH", "TD", "THead", "TBody",
         "TFoot", "Caption", "Figure", "Formula", "Artifact"}


def text_of(obj: Any) -> Optional[str]:
    if obj is None:
        return None
    try:
        return str(obj)
    except Exception:
        try:
            return bytes(obj).decode("latin-1", "replace")
        except Exception:
            return None


# ---------------------------------------------------------------------------
# data classes
# ---------------------------------------------------------------------------


@dataclass
class Glyph:
    page: int
    text: str
    bbox: tuple[float, float, float, float]
    font: str
    size: float
    color: Optional[tuple[float, float, float]]
    render_mode: int
    mcid: Optional[int]
    artifact: bool
    in_form: bool
    upright: bool
    seq: int
    rotated: bool = False  # Grundlinie > ~3° gegen die Horizontale gedreht (aus der Textmatrix)


@dataclass
class Paint:
    page: int
    kind: str  # text|path|image
    bbox: tuple[float, float, float, float]
    mcid: Optional[int]
    artifact: bool
    stroke_color: Optional[tuple[float, float, float]] = None
    fill_color: Optional[tuple[float, float, float]] = None
    stroke: bool = False
    fill: bool = False
    artifact_props: Optional[dict] = None


@dataclass
class MCSeq:
    page: int
    tag: str
    mcid: Optional[int]
    artifact: bool
    props: dict
    nested_in_mcid: bool
    nested_in_artifact: bool


@dataclass
class Line:
    page: int
    text: str
    bbox: tuple[float, float, float, float]
    size: float
    fonts: list[str]
    mcids: list[Optional[int]]
    artifact_ratio: float
    invisible: bool
    bold: bool


@dataclass
class StructElem:
    idx: int
    objgen: Optional[tuple[int, int]]
    raw_role: str
    role: Optional[str]  # resolved standard role
    ns: Optional[str]
    role_error: Optional[str]
    parent: Optional[int]
    parent_ok: bool
    children: list[int] = field(default_factory=list)
    kids: list[tuple] = field(default_factory=list)  # ("elem", idx) | ("mcid", page, mcid) | ("objr", objgen) | ("mcr_stream", ...)
    page: Optional[int] = None
    alt: Optional[str] = None
    actual_text: Optional[str] = None
    lang: Optional[str] = None
    expansion: Optional[str] = None
    elem_id: Optional[str] = None
    attrs: dict[str, Any] = field(default_factory=dict)
    has_af_mathml: bool = False
    title: Optional[str] = None


@dataclass
class Annot:
    page: int
    index: int
    subtype: str
    rect: tuple[float, float, float, float]
    objgen: Optional[tuple[int, int]]
    flags: int
    struct_parent: Optional[int]
    contents: Optional[str]
    action: Optional[dict]
    aa: dict[str, dict]
    target_ok: Optional[bool] = None
    target: Optional[str] = None
    field_name: Optional[str] = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class FormField:
    name: str
    ft: Optional[str]
    tu: Optional[str]
    flags: int
    value: Optional[str]
    options: int
    aa: dict[str, dict]
    widgets: list[tuple[int, int]]  # (page, annot index)
    widget_objgens: list[tuple[int, int]]
    appearance_states: list[str]
    as_state: Optional[str]


@dataclass
class OutlineItem:
    title: Optional[str]
    depth: int
    target_page: Optional[int]
    target_ok: bool
    detail: str


@dataclass
class ScriptAction:
    location: str
    trigger: str
    action: str
    code: Optional[str]
    target: Optional[str] = None


@dataclass
class FontFact:
    name: str
    subtype: str
    embedded: bool
    to_unicode: bool
    encoding: Optional[str]
    pages: list[int]


@dataclass
class PageFacts:
    index: int
    width: float
    height: float
    rotation: int
    struct_parents: Optional[int]
    tabs: Optional[str]
    glyphs: list[Glyph] = field(default_factory=list)
    paints: list[Paint] = field(default_factory=list)
    mcseqs: list[MCSeq] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    annots: list[Annot] = field(default_factory=list)
    image_coverage: float = 0.0
    duration: Optional[float] = None
    has_transition: bool = False
    warnings: list[str] = field(default_factory=list)
    # visible page area (CropBox within the MediaBox) in pdfminer coordinates; glyphs drawn outside it are not shown
    visible: Optional[tuple[float, float, float, float]] = None
    offpage_artifact_glyphs: int = 0  # artifact glyphs outside the visible area, left out of glyphs/paints/lines (ADR-0021)

    def mcid_text(self) -> dict[int, str]:
        out: dict[int, str] = {}
        for g in self.glyphs:
            if g.mcid is not None:
                out[g.mcid] = out.get(g.mcid, "") + g.text
        return out


@dataclass
class DocumentFacts:
    path: Path
    sha256: str
    pdf_version: str
    n_pages: int
    encrypted: bool
    info_title: Optional[str]
    xmp_present: bool
    xmp_title: Optional[str]
    pdfua_part: Optional[str]
    lang: Optional[str]
    marked: Optional[bool]
    suspects: Optional[bool]
    display_doc_title: Optional[bool]
    has_struct_tree: bool
    elems: list[StructElem]
    root_kids: list[int]
    role_map: dict[str, str]
    parent_tree: dict[int, Any]
    parent_tree_error: Optional[str]
    struct_errors: list[str]
    pages: list[PageFacts]
    fonts: list[FontFact]
    fields: list[FormField]
    outlines: list[OutlineItem]
    page_labels: list[dict]
    scripts: list[ScriptAction]
    media_annots: list[Annot]
    embedded_files: list[dict]
    acroform_xfa: bool
    open_action: Optional[dict]
    errors: list[str] = field(default_factory=list)

    # -- derived lookups ------------------------------------------------------
    def mcid_owner(self) -> dict[tuple[int, int], list[int]]:
        out: dict[tuple[int, int], list[int]] = {}
        for e in self.elems:
            for k in e.kids:
                if k[0] == "mcid":
                    out.setdefault((k[1], k[2]), []).append(e.idx)
        return out

    def objr_owner(self) -> dict[tuple[int, int], list[int]]:
        out: dict[tuple[int, int], list[int]] = {}
        for e in self.elems:
            for k in e.kids:
                if k[0] == "objr" and k[1] is not None:
                    out.setdefault(k[1], []).append(e.idx)
        return out

    def elem_text(self, idx: int, limit: int = 4000) -> str:
        texts = {p.index: p.mcid_text() for p in self.pages} if not hasattr(self, "_mtext") else self._mtext  # type: ignore[attr-defined]
        self._mtext = texts  # type: ignore[attr-defined]
        out: list[str] = []

        def rec(i: int, depth: int) -> None:
            if depth > 200 or sum(len(x) for x in out) > limit:
                return
            for k in self.elems[i].kids:
                if k[0] == "mcid":
                    out.append(texts.get(k[1], {}).get(k[2], ""))
                elif k[0] == "elem":
                    rec(k[1], depth + 1)
        rec(idx, 0)
        return re.sub(r"\s+", " ", " ".join(x for x in out if x)).strip()[:limit]

    def elem_pages(self, idx: int) -> list[int]:
        pages: set[int] = set()

        def rec(i: int, depth: int) -> None:
            if depth > 200:
                return
            e = self.elems[i]
            if e.page is not None:
                pages.add(e.page)
            for k in e.kids:
                if k[0] == "mcid":
                    pages.add(k[1])
                elif k[0] == "elem":
                    rec(k[1], depth + 1)
        rec(idx, 0)
        return sorted(pages)

    def elem_bbox(self, idx: int) -> Optional[tuple[int, tuple[float, float, float, float]]]:
        """Bounding box (page, bbox) of all marked content of an element (first page)."""
        mcids: dict[int, set[int]] = {}

        def rec(i: int, depth: int) -> None:
            if depth > 200:
                return
            for k in self.elems[i].kids:
                if k[0] == "mcid":
                    mcids.setdefault(k[1], set()).add(k[2])
                elif k[0] == "elem":
                    rec(k[1], depth + 1)
        rec(idx, 0)
        if not mcids:
            return None
        pg = min(mcids)
        boxes = [p.bbox for p in self.pages[pg].paints if p.mcid in mcids[pg]]
        if not boxes:
            return None
        return pg, (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))

    def doc_order(self) -> list[int]:
        order: list[int] = []
        seen: set[int] = set()

        def rec(i: int, depth: int) -> None:
            if i in seen or depth > 300:
                return
            seen.add(i)
            order.append(i)
            for c in self.elems[i].children:
                rec(c, depth + 1)
        for r in self.root_kids:
            rec(r, 0)
        return order

    def visible_text(self, page: Optional[int] = None, include_artifacts: bool = True) -> str:
        pages = self.pages if page is None else [self.pages[page]]
        out = []
        for p in pages:
            for ln in p.lines:
                if ln.invisible:
                    continue
                if not include_artifacts and ln.artifact_ratio > 0.5:
                    continue
                out.append(ln.text)
        return "\n".join(out)


# ---------------------------------------------------------------------------
# pdfminer pass (glyphs, paints, marked content)
# ---------------------------------------------------------------------------


def _rgb(cs_name: Optional[str], ncomp: int, color: Any) -> Optional[tuple[float, float, float]]:
    try:
        vals = list(color) if isinstance(color, (list, tuple)) else [color]
        vals = [float(v) for v in vals if isinstance(v, (int, float))]
    except (TypeError, ValueError):
        return None
    if not vals:
        return None
    n = ncomp or len(vals)
    if cs_name in ("DeviceGray", "CalGray") or (cs_name == "ICCBased" and n == 1) or (cs_name is None and len(vals) == 1):
        g = vals[0]
        return (g, g, g)
    if cs_name in ("DeviceRGB", "CalRGB") or (cs_name == "ICCBased" and n == 3) or (cs_name is None and len(vals) == 3):
        if len(vals) >= 3:
            return (vals[0], vals[1], vals[2])
    if cs_name == "DeviceCMYK" or (cs_name == "ICCBased" and n == 4) or (cs_name is None and len(vals) == 4):
        if len(vals) >= 4:
            c, m, y, k = vals[:4]
            return ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
    return None


class _Device(PDFPageAggregator):
    def __init__(self, rsrcmgr, page: PageFacts, properties: dict):
        super().__init__(rsrcmgr, laparams=None)
        self.pf = page
        self.stack: list[tuple[str, Optional[int], dict]] = []
        self.properties = properties
        self.interp: Optional[PDFPageInterpreter] = None
        self.seq = 0

    # marked content ---------------------------------------------------------
    def begin_tag(self, tag, props=None):  # type: ignore[override]
        name = tag.name if isinstance(tag, PSLiteral) else str(tag)
        pd: dict = {}
        if isinstance(props, dict):
            pd = props
        elif isinstance(props, PSLiteral):
            pd = self.properties.get(props.name, {}) or {}
        mcid = pd.get("MCID") if isinstance(pd.get("MCID"), int) else None
        in_mcid = any(m is not None for _, m, _ in self.stack)
        in_art = any(t == "Artifact" for t, _, _ in self.stack)
        clean = {k: (v.name if isinstance(v, PSLiteral) else v) for k, v in pd.items()
                 if isinstance(v, (int, float, str, PSLiteral))}
        self.pf.mcseqs.append(MCSeq(self.pf.index, name, mcid, name == "Artifact", clean, in_mcid, in_art))
        self.stack.append((name, mcid, clean))

    def end_tag(self):  # type: ignore[override]
        if self.stack:
            self.stack.pop()
        else:
            self.pf.warnings.append("unbalanced EMC")

    def _state(self) -> tuple[Optional[int], bool, Optional[dict]]:
        mcid = next((m for _, m, _ in reversed(self.stack) if m is not None), None)
        art = next((p for t, _, p in reversed(self.stack) if t == "Artifact"), None)
        return mcid, art is not None, art

    def _color(self, gs, stroke: bool) -> Optional[tuple[float, float, float]]:
        cs = getattr(gs, "scs" if stroke else "ncs", None)
        col = getattr(gs, "scolor" if stroke else "ncolor", None)
        return _rgb(getattr(cs, "name", None), getattr(cs, "ncomponents", 0), col)

    # content ----------------------------------------------------------------
    def render_char(self, matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate):  # type: ignore[override]
        adv = super().render_char(matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate)
        item = self.cur_item._objs[-1]
        if isinstance(item, LTChar):
            mcid, art, artp = self._state()
            rm = 0
            if self.interp is not None:
                rm = int(getattr(self.interp.textstate, "render", 0) or 0)
            color = _rgb(getattr(ncs, "name", None), getattr(ncs, "ncomponents", 0), graphicstate.ncolor)
            bb = (round(item.x0, 2), round(item.y0, 2), round(item.x1, 2), round(item.y1, 2))
            vis = self.pf.visible
            if art and vis is not None and not (vis[0] - 1 <= (bb[0] + bb[2]) / 2 <= vis[2] + 1
                                                and vis[1] - 1 <= (bb[1] + bb[3]) / 2 <= vis[3] + 1):
                # ADR-0021: an artifact glyph outside the visible page area is neither shown nor read (ISO 32000-1
                # 14.11.2: content outside the crop box is not displayed); it is left out like absent content
                self.pf.offpage_artifact_glyphs += 1
                return adv
            self.pf.glyphs.append(Glyph(self.pf.index, item.get_text(), bb, item.fontname or "", round(float(item.size), 2),
                                        color, rm, mcid, art, isinstance(self.cur_item, LTFigure), bool(item.upright),
                                        self.seq, _rotated(item.matrix)))
            self.seq += 1
            if rm != 3 and rm != 7:
                self.pf.paints.append(Paint(self.pf.index, "text", bb, mcid, art, fill_color=color, fill=True,
                                            artifact_props=artp))
        return adv

    def paint_path(self, gstate, stroke, fill, evenodd, path):  # type: ignore[override]
        before = len(self.cur_item._objs)
        super().paint_path(gstate, stroke, fill, evenodd, path)
        mcid, art, artp = self._state()
        for item in self.cur_item._objs[before:]:
            if isinstance(item, (LTCurve, LTLine, LTRect)):
                self.pf.paints.append(Paint(self.pf.index, "path", (item.x0, item.y0, item.x1, item.y1), mcid, art,
                                            stroke_color=self._color(gstate, True), fill_color=self._color(gstate, False),
                                            stroke=bool(stroke), fill=bool(fill), artifact_props=artp))

    def render_image(self, name, stream):  # type: ignore[override]
        super().render_image(name, stream)
        item = self.cur_item._objs[-1]
        if isinstance(item, LTImage):
            mcid, art, artp = self._state()
            self.pf.paints.append(Paint(self.pf.index, "image", (item.x0, item.y0, item.x1, item.y1), mcid, art,
                                        artifact_props=artp))


class _Interp(PDFPageInterpreter):
    def execute(self, streams):  # type: ignore[override]
        dev = self.device
        prev = getattr(dev, "interp", None)
        dev.interp = self  # type: ignore[attr-defined]
        try:
            super().execute(streams)
        finally:
            dev.interp = prev  # type: ignore[attr-defined]


def _lines(pf: PageFacts) -> list[Line]:
    out: list[Line] = []
    cur: list[Glyph] = []

    def flush():
        if not cur:
            return
        text = ""
        prev = None
        for g in cur:
            if prev is not None and g.bbox[0] - prev.bbox[2] > 0.15 * max(prev.size, 1) and not text.endswith(" ") \
                    and not g.text.startswith(" "):
                text += " "
            text += g.text
            prev = g
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            vis = [g for g in cur if g.text.strip()]
            bb = (min(g.bbox[0] for g in cur), min(g.bbox[1] for g in cur), max(g.bbox[2] for g in cur),
                  max(g.bbox[3] for g in cur))
            sizes = sorted(g.size for g in vis) or [0]
            out.append(Line(pf.index, text, bb, sizes[len(sizes) // 2], sorted({g.font for g in vis}),
                            sorted({g.mcid for g in vis}, key=lambda x: -1 if x is None else x),
                            sum(1 for g in vis if g.artifact) / max(len(vis), 1),
                            all(g.render_mode in (3, 7) for g in vis),
                            sum(1 for g in vis if re.search(r"bold|black|heavy|semibold", g.font, re.I)) > 0.6 * max(len(vis), 1)))
        cur.clear()

    for g in pf.glyphs:
        if cur:
            p = cur[-1]
            size = max(p.size, 1.0)
            if abs(g.bbox[1] - p.bbox[1]) > 0.6 * size or g.bbox[0] < p.bbox[0] - 1.5 * size or \
                    g.bbox[0] - p.bbox[2] > 3 * size:
                flush()
        cur.append(g)
    flush()
    return out


def _page_props(page: pikepdf.Page) -> dict:
    out = {}
    try:
        props = page.obj.get("/Resources", {}).get("/Properties")
        if props is not None:
            for k, v in props.items():
                if isinstance(v, pikepdf.Dictionary) and "/MCID" in v:
                    out[str(k)[1:]] = {"MCID": int(v.MCID)}
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# pikepdf pass (objects)
# ---------------------------------------------------------------------------


def _number_tree(node, depth=0) -> dict[int, Any]:
    out: dict[int, Any] = {}
    if node is None or depth > 32:
        return out
    nums = node.get("/Nums")
    if nums is not None:
        for i in range(0, len(nums) - 1, 2):
            out[int(nums[i])] = nums[i + 1]
    for k in node.get("/Kids", []) or []:
        out.update(_number_tree(k, depth + 1))
    return out


def _name_tree(node, depth=0) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if node is None or depth > 32:
        return out
    names = node.get("/Names")
    if names is not None:
        for i in range(0, len(names) - 1, 2):
            out[text_of(names[i]) or ""] = names[i + 1]
    for k in node.get("/Kids", []) or []:
        out.update(_name_tree(k, depth + 1))
    return out


def _action_dict(a) -> Optional[dict]:
    if not isinstance(a, pikepdf.Dictionary):
        return None
    s = str(a.get("/S", "")).lstrip("/")
    code = None
    js = a.get("/JS")
    if js is not None:
        try:
            code = js.read_bytes().decode("utf-8", "replace") if isinstance(js, pikepdf.Stream) else text_of(js)
        except Exception:
            code = None
    d = a.get("/D")
    out = {"S": s, "JS": code, "URI": text_of(a.get("/URI")), "D": repr(d)[:120] if d is not None else None,
           "F": text_of(a.get("/F")) if not isinstance(a.get("/F"), pikepdf.Dictionary) else text_of(a.F.get("/F"))}
    nxt = a.get("/Next")
    if nxt is not None:
        out["Next"] = [_action_dict(x) for x in (nxt if isinstance(nxt, pikepdf.Array) else [nxt])]
    return out


def _aa(d) -> dict[str, dict]:
    out = {}
    aa = d.get("/AA") if isinstance(d, pikepdf.Dictionary) else None
    if isinstance(aa, pikepdf.Dictionary):
        for k, v in aa.items():
            ad = _action_dict(v)
            if ad:
                out[str(k).lstrip("/")] = ad
    return out


def _rotated(m) -> bool:
    a, b = float(m[0]), float(m[1])
    return abs(b) > 0.05 * max(abs(a), 1e-9) or a < 0


def _parse_struct(pdf: pikepdf.Pdf, page_index: dict, errors: list[str]):
    root = pdf.Root.get("/StructTreeRoot")
    if root is None:
        return False, [], [], {}, {}, None
    role_map = {str(k).lstrip("/"): str(v).lstrip("/") for k, v in (root.get("/RoleMap") or {}).items()}
    elems: list[StructElem] = []
    visited: dict[tuple[int, int], int] = {}
    parent_tree, pt_err = {}, None
    try:
        parent_tree = _number_tree(root.get("/ParentTree"))
    except Exception as exc:
        pt_err = f"ParentTree unreadable: {exc}"

    def ns_uri(nsobj) -> Optional[str]:
        if isinstance(nsobj, pikepdf.Dictionary):
            return text_of(nsobj.get("/NS"))
        return None

    def resolve(raw: str, nsobj) -> tuple[Optional[str], Optional[str], Optional[str]]:
        seen = set()
        cur, cur_ns = raw, nsobj
        for _ in range(32):
            uri = ns_uri(cur_ns)
            key = (cur, uri)
            if key in seen:
                return None, uri, "circular role mapping"
            seen.add(key)
            if uri == NS_MATHML:
                return cur, uri, None
            if uri == NS_PDF20 and cur in STD20:
                return cur, uri, None
            if (uri is None or uri == NS_PDF17) and cur in STD17:
                return cur, uri or NS_PDF17, None
            rmns = cur_ns.get("/RoleMapNS") if isinstance(cur_ns, pikepdf.Dictionary) else None
            if isinstance(rmns, pikepdf.Dictionary) and ("/" + cur) in rmns:
                tgt = rmns["/" + cur]
                if isinstance(tgt, pikepdf.Array) and len(tgt) >= 1:
                    cur = str(tgt[0]).lstrip("/")
                    cur_ns = tgt[1] if len(tgt) > 1 else None
                else:
                    cur = str(tgt).lstrip("/")
                    cur_ns = None
                continue
            if uri is None and cur in role_map:
                cur = role_map[cur]
                continue
            return None, uri, f"non-standard type '{raw}' without valid role mapping"
        return None, None, "role mapping too deep"

    def attrs_of(node) -> dict[str, Any]:
        out: dict[str, Any] = {}
        a = node.get("/A")
        items = list(a) if isinstance(a, pikepdf.Array) else ([a] if a is not None else [])
        for it in items:
            if isinstance(it, pikepdf.Dictionary):
                for k, v in it.items():
                    if k == "/O":
                        continue
                    key = str(k).lstrip("/")
                    if isinstance(v, pikepdf.Name):
                        out[key] = str(v).lstrip("/")
                    elif isinstance(v, (int, float, bool)):
                        out[key] = v
                    elif isinstance(v, pikepdf.Array):
                        out[key] = [text_of(x) if not isinstance(x, (int, float)) else x for x in v]
                    else:
                        out[key] = text_of(v)
        return out

    def walk(node, parent: Optional[int], parent_obj, pg: Optional[int], depth: int) -> Optional[int]:
        if depth > 300 or not isinstance(node, pikepdf.Dictionary):
            return None
        if node.is_indirect:
            if node.objgen in visited:
                errors.append(f"structure element {node.objgen} referenced more than once (cycle/DAG)")
                return None
            visited[node.objgen] = len(elems)
        raw = str(node.get("/S", "/?")).lstrip("/")
        role, ns, err = resolve(raw, node.get("/NS"))
        if "/Pg" in node:
            pg = page_index.get(node.Pg.objgen, pg)
        p_entry = node.get("/P")
        parent_ok = p_entry is not None and parent_obj is not None and p_entry.is_indirect and \
            parent_obj.is_indirect and p_entry.objgen == parent_obj.objgen
        idx = len(elems)
        af = node.get("/AF")
        has_mathml = False
        if af is not None:
            for spec in (af if isinstance(af, pikepdf.Array) else [af]):
                try:
                    sub = str(spec.get("/EF", {}).get("/F", {}).get("/Subtype", ""))
                    if "mathml" in sub.lower() or "mathml" in (text_of(spec.get("/F")) or "").lower():
                        has_mathml = True
                except Exception:
                    pass
        el = StructElem(idx, node.objgen if node.is_indirect else None, raw, role, ns, err, parent, parent_ok, page=pg,
                        alt=text_of(node.get("/Alt")), actual_text=text_of(node.get("/ActualText")),
                        lang=text_of(node.get("/Lang")), expansion=text_of(node.get("/E")),
                        elem_id=text_of(node.get("/ID")), attrs=attrs_of(node), has_af_mathml=has_mathml,
                        title=text_of(node.get("/T")))
        elems.append(el)
        k = node.get("/K")
        kids = list(k) if isinstance(k, pikepdf.Array) else ([k] if k is not None else [])
        for kid in kids:
            if isinstance(kid, int) or (isinstance(kid, pikepdf.Object) and kid._type_code == pikepdf.ObjectType.integer):
                if pg is None:
                    errors.append(f"MCID {int(kid)} in element {raw} without /Pg")
                else:
                    el.kids.append(("mcid", pg, int(kid)))
            elif isinstance(kid, pikepdf.Dictionary):
                t = kid.get("/Type")
                if t == pikepdf.Name.MCR:
                    kpg = page_index.get(kid.Pg.objgen, pg) if "/Pg" in kid else pg
                    if "/Stm" in kid:
                        el.kids.append(("mcr_stream", kpg, int(kid.MCID)))
                    elif kpg is None:
                        errors.append(f"MCR {int(kid.MCID)} without page")
                    else:
                        el.kids.append(("mcid", kpg, int(kid.MCID)))
                elif t == pikepdf.Name.OBJR:
                    o = kid.get("/Obj")
                    el.kids.append(("objr", o.objgen if o is not None and o.is_indirect else None))
                else:
                    cidx = walk(kid, idx, node, pg, depth + 1)
                    if cidx is not None:
                        el.children.append(cidx)
                        el.kids.append(("elem", cidx))
        return idx

    root_kids: list[int] = []
    k = root.get("/K")
    for kid in (list(k) if isinstance(k, pikepdf.Array) else ([k] if k is not None else [])):
        r = walk(kid, None, root, None, 0)
        if r is not None:
            root_kids.append(r)
    if pt_err:
        errors.append(pt_err)
    # convert to plain data (pikepdf objects become invalid when the file is closed)
    plain: dict[int, Any] = {}
    for key, val in parent_tree.items():
        if isinstance(val, pikepdf.Array):
            plain[key] = [x.objgen if isinstance(x, pikepdf.Dictionary) and x.is_indirect else None for x in val]
        elif isinstance(val, pikepdf.Dictionary) and val.is_indirect:
            plain[key] = val.objgen
        else:
            plain[key] = None
    return True, elems, root_kids, role_map, plain, pt_err


def extract(path: Path) -> DocumentFacts:
    path = Path(path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    errors: list[str] = []
    with pikepdf.open(path) as pdf:
        page_index = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        named = _named_dests(pdf)
        pages: list[PageFacts] = []
        for i, p in enumerate(pdf.pages):
            mb = [float(v) for v in p.mediabox]
            rot = int(p.obj.get("/Rotate", 0)) % 360
            w, h = abs(mb[2] - mb[0]), abs(mb[3] - mb[1])
            if rot in (90, 270):
                w, h = h, w
            sp = p.obj.get("/StructParents")
            tabs = p.obj.get("/Tabs")
            dur = p.obj.get("/Dur")
            pf = PageFacts(i, w, h, rot, int(sp) if sp is not None else None, str(tabs).lstrip("/") if tabs is not None else None,
                           duration=float(dur) if dur is not None else None, has_transition="/Trans" in p.obj)
            pf.visible = _visible_area(p, mb, rot, w, h)
            for ai, a in enumerate(p.obj.get("/Annots", []) or []):
                if not isinstance(a, pikepdf.Dictionary):
                    continue
                try:
                    r = [float(v) for v in a.get("/Rect", [0, 0, 0, 0])]
                    rect = (min(r[0], r[2]) - mb[0], min(r[1], r[3]) - mb[1], max(r[0], r[2]) - mb[0], max(r[1], r[3]) - mb[1])
                except Exception:
                    rect = (0.0, 0.0, 0.0, 0.0)
                sp_a = a.get("/StructParent")
                sub = str(a.get("/Subtype", "")).lstrip("/")
                target_ok = target = None
                act = a.get("/A")
                if sub == "Link":
                    d = a.get("/Dest")
                    if d is None and isinstance(act, pikepdf.Dictionary) and act.get("/S") == pikepdf.Name.GoTo:
                        d = act.get("/D")
                    if d is not None:
                        pg, why = _resolve_dest(pdf, d, page_index, named)
                        target_ok, target = pg is not None, (f"page {pg + 1}" if pg is not None else why)
                    elif isinstance(act, pikepdf.Dictionary) and act.get("/S") == pikepdf.Name.URI:
                        uri = text_of(act.get("/URI")) or ""
                        target_ok, target = bool(re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", uri)), uri
                    elif isinstance(act, pikepdf.Dictionary):
                        target_ok, target = True, f"action {str(act.get('/S', '')).lstrip('/')}"
                    else:
                        target_ok, target = False, "no destination or action"
                extra: dict[str, Any] = {}
                if sub == "RichMedia":
                    try:
                        cond = a.RichMediaSettings.Activation.get("/Condition")
                        extra["activation"] = str(cond).lstrip("/") if cond is not None else "XA"
                    except Exception:
                        extra["activation"] = None
                pf.annots.append(Annot(i, ai, sub, rect, a.objgen if a.is_indirect else None, int(a.get("/F", 0)),
                                       int(sp_a) if sp_a is not None else None, text_of(a.get("/Contents")),
                                       _action_dict(act), _aa(a), target_ok, target,
                                       text_of(a.get("/T")) or (text_of(a.Parent.get("/T")) if "/Parent" in a else None),
                                       extra))
            pages.append(pf)
        info = pdf.docinfo if pdf.docinfo is not None else {}
        xmp_present = "/Metadata" in pdf.Root
        xmp_title = pdfua = None
        try:
            meta = pdf.open_metadata()
            t = meta.get("dc:title")
            xmp_title = str(t) if t else None
            pdfua = meta.get("pdfuaid:part")
        except Exception as exc:
            errors.append(f"XMP unreadable: {exc}")
        mi = pdf.Root.get("/MarkInfo")
        vp = pdf.Root.get("/ViewerPreferences")
        struct_errors: list[str] = []
        has_tree, elems, root_kids, role_map, parent_tree, pt_err = _parse_struct(pdf, page_index, struct_errors)
        fonts = _fonts(pdf)
        fields, xfa = _fields(pdf, page_index)
        outlines = _outlines(pdf, page_index)
        labels = _page_labels(pdf)
        scripts = _scripts(pdf, pages, fields)
        embedded = _embedded(pdf)
        oa = pdf.Root.get("/OpenAction")
        open_action = _action_dict(oa) if isinstance(oa, pikepdf.Dictionary) else ({"S": "GoTo-array"} if oa is not None else None)
        facts = DocumentFacts(
            path=path, sha256=sha, pdf_version=str(pdf.pdf_version), n_pages=len(pdf.pages),
            encrypted=bool(pdf.is_encrypted), info_title=text_of(info.get("/Title")) or None, xmp_present=xmp_present,
            xmp_title=xmp_title, pdfua_part=str(pdfua) if pdfua else None, lang=text_of(pdf.Root.get("/Lang")),
            marked=bool(mi.get("/Marked", False)) if mi is not None else None,
            suspects=bool(mi.get("/Suspects", False)) if mi is not None else None,
            display_doc_title=bool(vp.get("/DisplayDocTitle", False)) if vp is not None else None,
            has_struct_tree=has_tree, elems=elems, root_kids=root_kids, role_map=role_map, parent_tree=parent_tree,
            parent_tree_error=pt_err, struct_errors=struct_errors, pages=pages, fonts=fonts, fields=fields,
            outlines=outlines, page_labels=labels, scripts=scripts,
            media_annots=[a for p in pages for a in p.annots if a.subtype in ("Screen", "Movie", "Sound", "RichMedia", "3D")],
            embedded_files=embedded, acroform_xfa=xfa, open_action=open_action, errors=errors)
        props = [_page_props(p) for p in pdf.pages]
    # pdfminer pass
    with open(path, "rb") as fh:
        doc = PDFDocument(PDFParser(fh))
        rsrc = PDFResourceManager(caching=True)
        for i, mpage in enumerate(PDFPage.create_pages(doc)):
            if i >= len(facts.pages):
                break
            pf = facts.pages[i]
            dev = _Device(rsrc, pf, props[i])
            interp = _Interp(rsrc, dev)
            try:
                interp.process_page(mpage)
            except Exception as exc:  # recorded, page facts remain partial
                pf.warnings.append(f"content interpretation error: {type(exc).__name__}: {exc}")
                facts.errors.append(f"page {i}: content interpretation error {type(exc).__name__}")
            pf.lines = _lines(pf)
            area = max(pf.width * pf.height, 1.0)
            img = 0.0
            for pt in pf.paints:
                if pt.kind == "image":
                    x0, y0, x1, y1 = pt.bbox
                    img += max(0.0, min(x1, pf.width) - max(x0, 0)) * max(0.0, min(y1, pf.height) - max(y0, 0))
            pf.image_coverage = round(min(1.0, img / area), 4)
    return facts


def _visible_area(page: pikepdf.Page, mb: list[float], rot: int, w: float, h: float) -> tuple[float, float, float, float]:
    """CropBox clipped to the MediaBox, in pdfminer's coordinates (origin at the MediaBox corner). For rotated pages
    with a CropBox smaller than the MediaBox the whole page is taken (conservative: nothing is left out)."""
    full = (0.0, 0.0, w, h)
    try:
        cb = [float(v) for v in page.obj.get("/CropBox", page.mediabox)]
    except Exception:
        return full
    x0, x1 = sorted((cb[0], cb[2]))
    y0, y1 = sorted((cb[1], cb[3]))
    mx0, mx1 = sorted((mb[0], mb[2]))
    my0, my1 = sorted((mb[1], mb[3]))
    x0, y0, x1, y1 = max(x0, mx0), max(y0, my0), min(x1, mx1), min(y1, my1)
    if x1 <= x0 or y1 <= y0:
        return full
    if rot != 0 and (x0, y0, x1, y1) != (mx0, my0, mx1, my1):
        return full
    return (x0 - mx0, y0 - my0, x1 - mx0, y1 - my0)


def _fonts(pdf: pikepdf.Pdf) -> list[FontFact]:
    fonts: dict[Any, FontFact] = {}

    def visit(res, pi, depth=0):
        if res is None or depth > 6:
            return
        for _, f in (res.get("/Font") or {}).items():
            try:
                key = f.objgen if f.is_indirect else id(f)
                sub = str(f.get("/Subtype", "")).lstrip("/")
                desc = f.get("/FontDescriptor")
                if sub == "Type0" and "/DescendantFonts" in f:
                    desc = f.DescendantFonts[0].get("/FontDescriptor")
                emb = sub == "Type3" or (desc is not None and any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3")))
                enc = f.get("/Encoding")
                encs = str(enc).lstrip("/") if isinstance(enc, pikepdf.Name) else ("Differences" if enc is not None else None)
                ff = fonts.setdefault(key, FontFact(str(f.get("/BaseFont", "?")).lstrip("/"), sub, bool(emb),
                                                    "/ToUnicode" in f, encs, []))
                if pi not in ff.pages:
                    ff.pages.append(pi)
            except Exception:
                continue
        for _, x in (res.get("/XObject") or {}).items():
            try:
                if x.get("/Subtype") == pikepdf.Name.Form:
                    visit(x.get("/Resources"), pi, depth + 1)
            except Exception:
                continue
    for i, p in enumerate(pdf.pages):
        visit(p.obj.get("/Resources"), i)
    return sorted(fonts.values(), key=lambda f: (f.name, f.pages))


def _fields(pdf: pikepdf.Pdf, page_index: dict) -> tuple[list[FormField], bool]:
    af = pdf.Root.get("/AcroForm")
    if af is None:
        return [], False
    xfa = "/XFA" in af
    out: list[FormField] = []
    annot_pos: dict[tuple[int, int], tuple[int, int]] = {}
    for pi, p in enumerate(pdf.pages):
        for ai, a in enumerate(p.obj.get("/Annots", []) or []):
            if isinstance(a, pikepdf.Dictionary) and a.is_indirect:
                annot_pos[a.objgen] = (pi, ai)

    def walk(node, prefix: str, inherited_ft, depth=0):
        if depth > 30 or not isinstance(node, pikepdf.Dictionary):
            return
        t = text_of(node.get("/T"))
        name = f"{prefix}.{t}" if prefix and t else (t or prefix)
        ft = node.get("/FT", inherited_ft)
        kids = node.get("/Kids")
        field_kids = [k for k in (kids or []) if isinstance(k, pikepdf.Dictionary) and "/T" in k]
        if field_kids:
            for k in field_kids:
                walk(k, name or "", ft, depth + 1)
            return
        widgets = [k for k in (kids or []) if isinstance(k, pikepdf.Dictionary)] or [node]
        ap_states: list[str] = []
        for w in widgets:
            n = w.get("/AP", {}).get("/N") if isinstance(w.get("/AP"), pikepdf.Dictionary) else None
            if isinstance(n, pikepdf.Dictionary):
                ap_states.extend(str(k).lstrip("/") for k in n.keys())
        v = node.get("/V")
        opt = node.get("/Opt")
        aa = _aa(node)
        for w in widgets:
            aa.update({f"widget:{k}": v2 for k, v2 in _aa(w).items()})
        as_state = widgets[0].get("/AS")
        out.append(FormField(name or "?", str(ft).lstrip("/") if ft is not None else None, text_of(node.get("/TU")),
                             int(node.get("/Ff", 0)), text_of(v) if not isinstance(v, pikepdf.Name) else str(v).lstrip("/"),
                             len(opt) if isinstance(opt, pikepdf.Array) else 0, aa,
                             [annot_pos[w.objgen] for w in widgets if w.is_indirect and w.objgen in annot_pos],
                             [w.objgen for w in widgets if w.is_indirect], sorted(set(ap_states)),
                             str(as_state).lstrip("/") if as_state is not None else None))
    for f in af.get("/Fields", []) or []:
        walk(f, "", None)
    return out, xfa


def _resolve_dest(pdf: pikepdf.Pdf, d, page_index: dict, named: dict) -> tuple[Optional[int], str]:
    try:
        if isinstance(d, (pikepdf.String, pikepdf.Name)):
            key = text_of(d) if isinstance(d, pikepdf.String) else str(d).lstrip("/")
            tgt = named.get(key)
            if tgt is None:
                return None, f"named destination '{key}' not found"
            d = tgt.get("/D") if isinstance(tgt, pikepdf.Dictionary) else tgt
        if isinstance(d, pikepdf.Array) and len(d) > 0:
            p = d[0]
            if isinstance(p, pikepdf.Dictionary) and p.is_indirect and p.objgen in page_index:
                return page_index[p.objgen], "ok"
            if isinstance(p, int):
                return (int(p), "ok (page number)") if 0 <= int(p) < len(pdf.pages) else (None, "page number out of range")
            return None, "destination page not in document"
        if isinstance(d, pikepdf.Dictionary) and "/D" in d:
            return _resolve_dest(pdf, d.D, page_index, named)
    except Exception as exc:
        return None, f"unresolvable destination: {exc}"
    return None, "no destination"


def _named_dests(pdf: pikepdf.Pdf) -> dict:
    named: dict = {}
    d = pdf.Root.get("/Dests")
    if isinstance(d, pikepdf.Dictionary):
        named.update({str(k).lstrip("/"): v for k, v in d.items()})
    names = pdf.Root.get("/Names")
    if isinstance(names, pikepdf.Dictionary) and "/Dests" in names:
        named.update(_name_tree(names.Dests))
    return named


def _outlines(pdf: pikepdf.Pdf, page_index: dict) -> list[OutlineItem]:
    out: list[OutlineItem] = []
    ol = pdf.Root.get("/Outlines")
    if ol is None:
        return out
    named = _named_dests(pdf)
    seen = set()

    def walk(item, depth):
        while isinstance(item, pikepdf.Dictionary) and depth < 20:
            if item.is_indirect:
                if item.objgen in seen:
                    out.append(OutlineItem(None, depth, None, False, "outline cycle"))
                    return
                seen.add(item.objgen)
            title = text_of(item.get("/Title"))
            d = item.get("/Dest")
            a = item.get("/A")
            if d is None and isinstance(a, pikepdf.Dictionary):
                if a.get("/S") == pikepdf.Name.GoTo:
                    d = a.get("/D")
                elif a.get("/S") == pikepdf.Name.URI:
                    out.append(OutlineItem(title, depth, None, True, "URI action"))
                    walk(item.get("/First"), depth + 1)
                    item = item.get("/Next")
                    continue
            pg, why = _resolve_dest(pdf, d, page_index, named)
            out.append(OutlineItem(title, depth, pg, pg is not None, why))
            walk(item.get("/First"), depth + 1)
            item = item.get("/Next")
    walk(ol.get("/First"), 0)
    return out


def _page_labels(pdf: pikepdf.Pdf) -> list[dict]:
    pl = pdf.Root.get("/PageLabels")
    if pl is None:
        return []
    out = []
    for k, v in sorted(_number_tree(pl).items()):
        if isinstance(v, pikepdf.Dictionary):
            out.append({"start_index": k, "S": str(v.get("/S")).lstrip("/") if "/S" in v else None,
                        "St": int(v.get("/St", 1)), "P": text_of(v.get("/P"))})
        else:
            out.append({"start_index": k, "invalid": True})
    return out


def _scripts(pdf: pikepdf.Pdf, pages: list[PageFacts], fields: list[FormField]) -> list[ScriptAction]:
    out: list[ScriptAction] = []

    def add(loc: str, trig: str, ad: Optional[dict]) -> None:
        if not ad:
            return
        out.append(ScriptAction(loc, trig, ad.get("S", ""), ad.get("JS"), ad.get("URI") or ad.get("F")))
        for n in ad.get("Next", []) or []:
            add(loc, trig + ">Next", n)
    oa = pdf.Root.get("/OpenAction")
    if isinstance(oa, pikepdf.Dictionary):
        add("document", "OpenAction", _action_dict(oa))
    for k, v in _aa(pdf.Root).items():
        add("document", k, v)
    names = pdf.Root.get("/Names")
    if isinstance(names, pikepdf.Dictionary) and "/JavaScript" in names:
        for n, v in sorted(_name_tree(names.JavaScript).items()):
            add("document", f"named:{n}", _action_dict(v))
    for i, p in enumerate(pdf.pages):
        for k, v in _aa(p.obj).items():
            add(f"page {i}", k, v)
    for p in pages:
        for a in p.annots:
            add(f"page {p.index} annot {a.index} ({a.subtype})", "A", a.action)
            for k, v in a.aa.items():
                add(f"page {p.index} annot {a.index} ({a.subtype})", k, v)
    for f in fields:
        for k, v in f.aa.items():
            add(f"field {f.name}", k, v)
    # deduplicate (widgets merged with fields appear twice)
    uniq = []
    seen = set()
    for s in out:
        key = (s.trigger.split(":")[-1], s.action, s.code, s.target, s.location.split(" (")[0])
        if key not in seen:
            seen.add(key)
            uniq.append(s)
    return uniq


def _embedded(pdf: pikepdf.Pdf) -> list[dict]:
    names = pdf.Root.get("/Names")
    if not isinstance(names, pikepdf.Dictionary) or "/EmbeddedFiles" not in names:
        return []
    out = []
    for n, spec in sorted(_name_tree(names.EmbeddedFiles).items()):
        try:
            sub = str(spec.get("/EF", {}).get("/F", {}).get("/Subtype", "")).lstrip("/")
        except Exception:
            sub = ""
        out.append({"name": n, "subtype": sub.replace("#2F", "/"), "desc": text_of(spec.get("/Desc"))})
    return out
