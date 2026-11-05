"""Grounded content extraction.

pdfminer.six's page interpreter is driven with the *exact* operator list that
pikepdf parses from the page content stream.  Every glyph, image and path that
pdfminer produces is therefore annotated with the index of the operator that
painted it.  The writer later wraps exactly these operator indices (or glyph
ranges within them) into marked-content sequences, which makes the semantic ->
content mapping verifiable rather than geometric guesswork.

The same module is used by the writer to recompute per-glyph byte offsets
needed for splitting text-showing operators.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator, Optional

import pikepdf
from pdfminer.cmapdb import IdentityCMap, IdentityCMapByte
from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LTChar, LTCurve, LTImage, LTLine, LTRect
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.psparser import LIT, PSLiteral
from pdfminer.utils import apply_matrix_pt, mult_matrix

log = logging.getLogger(__name__)

TEXT_SHOW_OPS = {"Tj", "TJ", "'", '"'}
PATH_CONSTRUCT_OPS = {"m", "l", "c", "v", "y", "h", "re"}
PATH_PAINT_OPS = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"}
MC_OPS = {"BMC", "BDC", "EMC"}
INLINE_IMAGE_OP = "INLINE IMAGE"


@dataclass
class GlyphRec:
    op_index: int
    char_index: int  # index within the operator's glyph sequence
    text: str
    bbox: tuple[float, float, float, float]
    fontname: str
    size: float
    upright: bool
    render_mode: int
    color: Optional[str]
    in_form: bool
    existing_mcid: Optional[int]
    in_artifact: bool
    adv: float  # advance (pdfminer user space)


@dataclass
class GraphicRec:
    kind: str  # image|inline_image|path|shading|form
    op_start: int
    op_end: int
    bbox: tuple[float, float, float, float]
    name: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    digest: Optional[str] = None
    stroke: bool = False
    fill: bool = False
    is_line: bool = False
    is_rect: bool = False
    existing_mcid: Optional[int] = None
    in_artifact: bool = False


@dataclass
class OpCharMap:
    """For a text-showing operator: where each glyph lives inside the operands."""

    op_index: int
    operator: str
    # per glyph: (seq_index, byte_offset, byte_len)  (seq_index addresses TJ array elements)
    glyphs: list[tuple[int, int, int]]
    splittable: bool


@dataclass
class PagePrimitives:
    index: int
    width: float
    height: float
    rotation: int
    mediabox: tuple[float, float, float, float]
    cropbox: tuple[float, float, float, float]
    op_count: int
    content_digest: str
    glyphs: list[GlyphRec] = field(default_factory=list)
    graphics: list[GraphicRec] = field(default_factory=list)
    char_maps: dict[int, OpCharMap] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    operators: list[str] = field(default_factory=list)


def content_digest(ops: list) -> str:
    try:
        data = pikepdf.unparse_content_stream(ops)
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("cannot unparse content stream for digest: %s", exc)
        data = repr([str(o.operator) for o in ops]).encode()
    return hashlib.sha256(data).hexdigest()


def parse_page_ops(page: pikepdf.Page) -> list:
    """Parse the page's (possibly multi-stream) content as one operator list."""
    return list(pikepdf.parse_content_stream(page))


def _conv(o: Any) -> Any:
    """Convert a pikepdf operand to the object model pdfminer expects."""
    if isinstance(o, (bool, int, float)) or o is None:
        return o
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, pikepdf.Name):
        return LIT(str(o)[1:])
    if isinstance(o, pikepdf.String):
        return bytes(o)
    if isinstance(o, pikepdf.Array):
        return [_conv(x) for x in o]
    if isinstance(o, pikepdf.Dictionary):
        return {str(k)[1:]: _conv(v) for k, v in o.items()}
    if isinstance(o, pikepdf.Object):
        tc = o._type_code
        if tc == pikepdf.ObjectType.integer:
            return int(o)
        if tc == pikepdf.ObjectType.real:
            return float(o)
        if tc == pikepdf.ObjectType.boolean:
            return bool(o)
        if tc == pikepdf.ObjectType.null:
            return None
        if tc == pikepdf.ObjectType.name:
            return LIT(str(o)[1:])
        if tc == pikepdf.ObjectType.string:
            return bytes(o)
    if isinstance(o, bytes):
        return o
    return o


def _op_name(op: Any) -> str:
    return str(op.operator) if not isinstance(op, pikepdf.ContentStreamInlineImage) else INLINE_IMAGE_OP


def _color_str(c: Any) -> Optional[str]:
    if c is None:
        return None
    try:
        if isinstance(c, (list, tuple)):
            return ",".join(f"{float(x):.3g}" for x in c)
        return f"{float(c):.3g}"
    except (TypeError, ValueError):
        return str(c)


class _Device(PDFPageAggregator):
    """Aggregator that annotates every produced layout object with operator info."""

    def __init__(self, rsrcmgr: PDFResourceManager, prims: PagePrimitives):
        super().__init__(rsrcmgr, laparams=None)
        self.prims = prims
        self.op_index = -1
        self.path_start: Optional[int] = None
        self.render_mode = 0
        self.in_form = False
        self.mcid: Optional[int] = None
        self.in_artifact = False
        self.char_counter = 0
        self.form_unit: Optional[int] = None
        self._form_mc: list[bool] = []

    # marked content *inside form XObjects* is executed by pdfminer's own nested interpreter, which reports it
    # here; page-level marks are tracked by _Interpreter.execute (mc_stack). Without this, an author's /Artifact
    # mark inside a form (InDesign/Acrobat running headers) would be invisible to the IR (PDF/UA-1 7.1-1/-2).
    def begin_tag(self, tag, props=None):  # type: ignore[override]
        if self.in_form:
            self._form_mc.append(self.in_artifact)
            if getattr(tag, "name", None) == "Artifact":
                self.in_artifact = True
        super().begin_tag(tag, props)

    def end_tag(self):  # type: ignore[override]
        if self.in_form and self._form_mc:
            self.in_artifact = self._form_mc.pop()
        super().end_tag()

    def render_char(self, matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate):  # type: ignore[override]
        adv = super().render_char(matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate)
        item = self.cur_item._objs[-1]
        if isinstance(item, LTChar):
            self.prims.glyphs.append(
                GlyphRec(
                    op_index=self.op_index,
                    char_index=self.char_counter,
                    text=item.get_text(),
                    bbox=(item.x0, item.y0, item.x1, item.y1),
                    fontname=item.fontname or "",
                    size=float(item.size),
                    upright=bool(item.upright),
                    render_mode=self.render_mode,
                    color=_color_str(getattr(graphicstate, "ncolor", None)),
                    in_form=self.in_form,
                    existing_mcid=self.mcid,
                    in_artifact=self.in_artifact,
                    adv=float(adv),
                )
            )
        if not self.in_form:
            self.char_counter += 1
        return adv

    def render_image(self, name, stream):  # type: ignore[override]
        super().render_image(name, stream)
        item = self.cur_item._objs[-1]
        if isinstance(item, LTImage):
            digest = None
            try:
                raw = stream.get_rawdata() or b""
                digest = hashlib.sha1(raw[:262144] + str(len(raw)).encode()).hexdigest()
            except Exception as exc:  # pragma: no cover - defensive
                self.prims.warnings.append(f"op {self.op_index}: cannot hash image: {exc}")
            w = stream.get("Width") if hasattr(stream, "get") else None
            h = stream.get("Height") if hasattr(stream, "get") else None
            self.prims.graphics.append(
                GraphicRec(
                    kind="form" if self.in_form else "image",
                    op_start=self.op_index,
                    op_end=self.op_index,
                    bbox=(item.x0, item.y0, item.x1, item.y1),
                    name=str(name),
                    width=int(w) if isinstance(w, (int, float)) else None,
                    height=int(h) if isinstance(h, (int, float)) else None,
                    digest=digest,
                    existing_mcid=self.mcid,
                    in_artifact=self.in_artifact,
                )
            )

    def paint_path(self, gstate, stroke, fill, evenodd, path):  # type: ignore[override]
        before = len(self.cur_item._objs)
        super().paint_path(gstate, stroke, fill, evenodd, path)
        new = self.cur_item._objs[before:]
        start = self.path_start if (self.path_start is not None and not self.in_form) else self.op_index
        for item in new:
            if isinstance(item, (LTCurve, LTLine, LTRect)):
                self.prims.graphics.append(
                    GraphicRec(
                        kind="form" if self.in_form else "path",
                        op_start=start if not self.in_form else self.op_index,
                        op_end=self.op_index,
                        bbox=(item.x0, item.y0, item.x1, item.y1),
                        stroke=bool(stroke),
                        fill=bool(fill),
                        is_line=isinstance(item, LTLine),
                        is_rect=isinstance(item, LTRect),
                        existing_mcid=self.mcid,
                        in_artifact=self.in_artifact,
                    )
                )


class _Interpreter(PDFPageInterpreter):
    """Top-level interpreter executing a pikepdf operator list."""

    def __init__(self, rsrcmgr, device, pike_ops=None, prims: Optional[PagePrimitives] = None,
                 properties: Optional[dict] = None):
        super().__init__(rsrcmgr, device)
        self._pike_ops = pike_ops
        self._prims = prims
        self._properties = properties or {}

    def dup(self):  # nested interpreters (form XObjects) use pdfminer's own parser
        return PDFPageInterpreter(self.rsrcmgr, self.device)

    # --- helpers -------------------------------------------------------
    def _char_map(self, i: int, opname: str, seq: list) -> None:
        font = self.textstate.font
        if font is None:
            return
        glyphs: list[tuple[int, int, int]] = []
        splittable = True
        if font.is_multibyte():
            cmap = getattr(font, "cmap", None)
            if isinstance(cmap, IdentityCMapByte):
                width = 1
            elif isinstance(cmap, IdentityCMap):
                width = 2
            else:
                width = 0
                splittable = False
        else:
            width = 1
        for si, obj in enumerate(seq):
            if isinstance(obj, bytes):
                if width:
                    n = len(obj) // width
                    for k in range(n):
                        glyphs.append((si, k * width, width))
                else:
                    for k, _cid in enumerate(font.decode(obj)):
                        glyphs.append((si, -1, -1))
        self._prims.char_maps[i] = OpCharMap(op_index=i, operator=opname, glyphs=glyphs, splittable=splittable)

    def execute(self, streams):  # type: ignore[override]
        if self._pike_ops is None:
            return super().execute(streams)
        dev: _Device = self.device  # type: ignore[assignment]
        mc_stack: list[tuple[Optional[int], bool]] = []
        for i, op in enumerate(self._pike_ops):
            name = _op_name(op)
            self._prims.operators.append(name)
            dev.op_index = i
            dev.char_counter = 0
            if name == INLINE_IMAGE_OP:
                self._inline_image(i, op)
                continue
            args = [_conv(x) for x in op.operands]
            if name in PATH_CONSTRUCT_OPS and dev.path_start is None:
                dev.path_start = i
            if name in ("BDC", "BMC"):
                tag = args[0].name if args and isinstance(args[0], PSLiteral) else ""
                mcid = None
                if name == "BDC" and len(args) > 1:
                    props = args[1]
                    if isinstance(props, PSLiteral):
                        props = self._properties.get(props.name, {})
                    if isinstance(props, dict) and isinstance(props.get("MCID"), int):
                        mcid = props["MCID"]
                parent_art = mc_stack[-1][1] if mc_stack else False
                mc_stack.append((mcid if mcid is not None else (mc_stack[-1][0] if mc_stack else None),
                                 parent_art or tag == "Artifact"))
                dev.mcid, dev.in_artifact = mc_stack[-1]
            elif name == "EMC":
                if mc_stack:
                    mc_stack.pop()
                else:
                    self._prims.warnings.append(f"op {i}: unbalanced EMC")
                dev.mcid, dev.in_artifact = mc_stack[-1] if mc_stack else (None, False)
            if name in TEXT_SHOW_OPS:
                dev.render_mode = int(self.textstate.render or 0)
                if name == "TJ":
                    seq = args[0] if args and isinstance(args[0], list) else []
                else:
                    seq = [args[-1]] if args else []
                self._char_map(i, name, seq)
            if name == "sh":
                self._prims.graphics.append(GraphicRec(
                    kind="shading", op_start=i, op_end=i,
                    bbox=(0.0, 0.0, self._prims.width, self._prims.height),
                    existing_mcid=dev.mcid, in_artifact=dev.in_artifact))
            if name == "Do":
                xname = args[0].name if args and isinstance(args[0], PSLiteral) else None
                xobj = self.xobjmap.get(xname) if xname else None
                try:
                    from pdfminer.pdftypes import stream_value
                    sub = stream_value(xobj).get("Subtype") if xobj is not None else None
                except Exception:
                    sub = None
                dev.in_form = bool(sub is not None and getattr(sub, "name", None) == "Form")
            method = "do_" + name.replace("*", "_a").replace('"', "_w").replace("'", "_q")
            func = getattr(self, method, None)
            if func is not None:
                nargs = func.__code__.co_argcount - 1
                try:
                    if nargs == 0:
                        func()
                    elif len(args) >= nargs:
                        func(*args[-nargs:])
                    else:
                        self._prims.warnings.append(f"op {i} {name}: expected {nargs} operands, got {len(args)}")
                except Exception as exc:
                    self._prims.warnings.append(f"op {i} {name}: interpreter error {type(exc).__name__}: {exc}")
            if name == "Do":
                dev.in_form = False
                dev._form_mc.clear()
                dev.in_artifact = mc_stack[-1][1] if mc_stack else False
            if name in PATH_PAINT_OPS:
                dev.path_start = None
        if mc_stack:
            self._prims.warnings.append(f"{len(mc_stack)} unclosed marked-content sequences")

    def _inline_image(self, i: int, op) -> None:
        pts = [apply_matrix_pt(self.ctm, p) for p in ((0, 0), (1, 0), (0, 1), (1, 1))]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        dev: _Device = self.device  # type: ignore[assignment]
        w = h = None
        try:
            ii = op.iimage
            w, h = int(ii.width), int(ii.height)
            digest = hashlib.sha1(bytes(ii.unparse())[:262144]).hexdigest()
        except Exception as exc:
            digest = None
            self._prims.warnings.append(f"op {i}: inline image inspection failed: {exc}")
        self._prims.graphics.append(GraphicRec(
            kind="inline_image", op_start=i, op_end=i, bbox=(min(xs), min(ys), max(xs), max(ys)),
            width=w, height=h, digest=digest, existing_mcid=dev.mcid, in_artifact=dev.in_artifact))


def _page_ctm(page: PDFPage, honor_rotation: bool = True) -> tuple:
    (x0, y0, x1, y1) = page.mediabox
    if not honor_rotation:
        return (1, 0, 0, 1, -x0, -y0)
    if page.rotate == 90:
        return (0, -1, 1, 0, -y0, x1)
    if page.rotate == 180:
        return (-1, 0, 0, -1, x1, y1)
    if page.rotate == 270:
        return (0, 1, -1, 0, y1, -x0)
    return (1, 0, 0, 1, -x0, -y0)


def _properties(pike_page: pikepdf.Page) -> dict:
    try:
        res = pike_page.obj.get("/Resources")
        props = res.get("/Properties") if res is not None else None
        if props is None:
            return {}
        return {str(k)[1:]: _conv(v) for k, v in props.items()}
    except Exception:
        return {}


def iter_page_primitives(pdf_path: Path, pages: Optional[set[int]] = None,
                         unrotated: Optional[set[int]] = None) -> Iterator[PagePrimitives]:
    """Yield grounded primitives for each page (optionally a subset)."""
    with open(pdf_path, "rb") as fh, pikepdf.open(pdf_path) as pike:
        parser = PDFParser(fh)
        document = PDFDocument(parser)
        rsrcmgr = PDFResourceManager(caching=True)
        for idx, (mpage, ppage) in enumerate(zip(PDFPage.create_pages(document), pike.pages)):
            if pages is not None and idx not in pages:
                continue
            ops = parse_page_ops(ppage)
            mb = tuple(float(v) for v in mpage.mediabox)
            cb = tuple(float(v) for v in (mpage.cropbox or mpage.mediabox))
            honor = not (unrotated and idx in unrotated)
            ctm = _page_ctm(mpage, honor)
            w, h = abs(mb[2] - mb[0]), abs(mb[3] - mb[1])
            if honor and mpage.rotate in (90, 270):
                w, h = h, w
            prims = PagePrimitives(
                index=idx, width=w, height=h, rotation=int(mpage.rotate or 0) if honor else 0, mediabox=mb, cropbox=cb,
                op_count=len(ops), content_digest=content_digest(ops),
            )
            device = _Device(rsrcmgr, prims)
            interp = _Interpreter(rsrcmgr, device, pike_ops=ops, prims=prims, properties=_properties(ppage))
            if not honor:
                _saved_rot = mpage.rotate
                mpage.rotate = 0
            device.begin_page(mpage, ctm)
            interp.render_contents(mpage.resources, mpage.contents, ctm=ctm)
            device.end_page(mpage)
            if not honor:
                mpage.rotate = _saved_rot
            yield prims


def extract_char_maps(pdf_path: Path) -> dict[int, tuple[str, dict[int, OpCharMap]]]:
    """Return {page_index: (content_digest, char_maps)} for the writer."""
    out = {}
    for prims in iter_page_primitives(pdf_path):
        out[prims.index] = (prims.content_digest, prims.char_maps)
    return out


__all__ = [
    "GlyphRec", "GraphicRec", "OpCharMap", "PagePrimitives", "iter_page_primitives",
    "extract_char_maps", "parse_page_ops", "content_digest", "TEXT_SHOW_OPS",
    "PATH_CONSTRUCT_OPS", "PATH_PAINT_OPS", "INLINE_IMAGE_OP", "mult_matrix",
]
