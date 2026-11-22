"""Typed, versioned Intermediate Representation (IR) of a PDF document.

The IR is the contract between all stages.  It deliberately keeps *grounding*
information: every semantic element references concrete PDF content (text spans
that map to content-stream operator indices and character ranges, graphic
objects that map to operator ranges, annotations that map to object numbers).
The writer uses only these references to produce marked content; it never
re-derives content from text.

Coordinate conventions
----------------------
* ``bbox``: PDF user space *after* applying page rotation and moving the
  MediaBox origin to (0, 0) (this is pdfminer's page space).  Origin bottom-left,
  unit = 1/72 inch.
* ``nbox``: normalised [0, 1] coordinates relative to the page, origin top-left
  (convenient for rendered images / VLM predictions).
"""

from __future__ import annotations

import enum
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

IR_SCHEMA_VERSION = "1.3.0"  # 1.1: generated navigation annotations, Reference role; 1.2: TextSpan.space_char_*; 1.3: Annotation.dest_resolves/removed (D67)


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=False)


class BBox(_Model):
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    def union(self, other: "BBox") -> "BBox":
        return BBox(
            x0=min(self.x0, other.x0),
            y0=min(self.y0, other.y0),
            x1=max(self.x1, other.x1),
            y1=max(self.y1, other.y1),
        )

    def intersection_area(self, other: "BBox") -> float:
        w = min(self.x1, other.x1) - max(self.x0, other.x0)
        h = min(self.y1, other.y1) - max(self.y0, other.y0)
        return w * h if w > 0 and h > 0 else 0.0

    def contains_point(self, x: float, y: float, tol: float = 0.0) -> bool:
        return self.x0 - tol <= x <= self.x1 + tol and self.y0 - tol <= y <= self.y1 + tol

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.x0, self.y0, self.x1, self.y1)

    @staticmethod
    def union_all(boxes: list["BBox"]) -> Optional["BBox"]:
        if not boxes:
            return None
        out = boxes[0]
        for b in boxes[1:]:
            out = out.union(b)
        return out


class Role(str, enum.Enum):
    """Standard structure types (ISO 32000-1 14.8.4) used by the writer."""

    DOCUMENT = "Document"
    PART = "Part"
    SECT = "Sect"
    DIV = "Div"
    H1 = "H1"
    H2 = "H2"
    H3 = "H3"
    H4 = "H4"
    H5 = "H5"
    H6 = "H6"
    P = "P"
    L = "L"
    LI = "LI"
    LBL = "Lbl"
    LBODY = "LBody"
    TABLE = "Table"
    THEAD = "THead"
    TBODY = "TBody"
    TR = "TR"
    TH = "TH"
    TD = "TD"
    FIGURE = "Figure"
    FORMULA = "Formula"
    CAPTION = "Caption"
    LINK = "Link"
    NOTE = "Note"
    SPAN = "Span"
    QUOTE = "Quote"
    CODE = "Code"
    TOC = "TOC"
    TOCI = "TOCI"
    REFERENCE = "Reference"
    ARTIFACT = "Artifact"  # pseudo-role: content marked as artifact, not a struct element

    @classmethod
    def heading(cls, level: int) -> "Role":
        level = max(1, min(6, level))
        return cls(f"H{level}")

    @property
    def heading_level(self) -> Optional[int]:
        if self.value in {"H1", "H2", "H3", "H4", "H5", "H6"}:
            return int(self.value[1])
        return None


# Roles whose content is "leaf" text (can directly own marked content).
TEXT_LEAF_ROLES = {
    Role.H1, Role.H2, Role.H3, Role.H4, Role.H5, Role.H6, Role.P, Role.LBL,
    Role.LBODY, Role.TH, Role.TD, Role.CAPTION, Role.LINK, Role.SPAN, Role.NOTE,
    Role.QUOTE, Role.CODE, Role.FORMULA, Role.FIGURE, Role.TOCI,
}

CONTAINER_ROLES = {
    Role.DOCUMENT, Role.PART, Role.SECT, Role.DIV, Role.L, Role.LI, Role.TABLE,
    Role.THEAD, Role.TBODY, Role.TR, Role.TOC,
}


class Provenance(_Model):
    """Who produced/changed a value and how."""

    stage: str
    adapter: str
    adapter_version: str = "1"
    method: str = ""  # e.g. "rule:font-size-cluster", "llm:anthropic/claude-..."
    model: Optional[str] = None
    prompt_hash: Optional[str] = None
    timestamp: str = Field(default_factory=utcnow)
    note: Optional[str] = None


class Evidence(_Model):
    kind: str  # e.g. "font_size_ratio", "caption_regex", "llm_rationale"
    value: Any = None
    detail: Optional[str] = None


# ---------------------------------------------------------------------------
# Low-level grounded primitives (output of layout extraction)
# ---------------------------------------------------------------------------


class TextSpan(_Model):
    """A word-like run of glyphs produced by ONE content-stream text operator.

    ``op_index`` is the index of the text-showing operator in the page's
    (concatenated, pikepdf-parsed) content stream; ``char_start``/``char_end``
    address glyphs within that operator (0-based, end exclusive).
    """

    id: str
    page: int
    op_index: int
    char_start: int
    char_end: int
    text: str
    bbox: BBox
    nbox: Optional[BBox] = None
    font_name: str = ""
    font_size: float = 0.0
    bold: bool = False
    italic: bool = False
    color: Optional[str] = None
    fill_override: Optional[str] = None  # D34: new fill colour "r,g,b" for low contrast (writer sets and restores it)
    splittable: bool = True  # False when the op cannot be split at glyph level
    in_form_xobject: bool = False
    existing_mcid: Optional[int] = None
    invisible: bool = False  # text render mode 3 (e.g. OCR layer)
    unicode_ok: bool = True  # False if glyphs lacked a Unicode mapping
    space_after: bool = False  # a word break follows: a whitespace glyph, or a gap that split the operator's glyphs
    # D52: a whitespace *character* follows / precedes inside the same text operator (None = not recorded, IR before D52)
    space_char_after: Optional[bool] = None
    space_char_before: Optional[bool] = None
    source_artifact: bool = False  # every glyph was inside an /Artifact marked-content sequence of the source


class Line(_Model):
    id: str
    page: int
    span_ids: list[str]
    bbox: BBox
    text: str
    font_size: float
    bold_ratio: float = 0.0
    region_id: Optional[str] = None


class GraphicKind(str, enum.Enum):
    IMAGE = "image"
    INLINE_IMAGE = "inline_image"
    PATH = "path"
    SHADING = "shading"
    FORM = "form"  # form XObject without text


class GraphicObject(_Model):
    id: str
    page: int
    kind: GraphicKind
    op_start: int  # first operator of the unit (path construction start / Do / sh)
    op_end: int  # painting operator (inclusive)
    bbox: BBox
    nbox: Optional[BBox] = None
    xobject_name: Optional[str] = None
    image_width: Optional[int] = None
    image_height: Optional[int] = None
    image_digest: Optional[str] = None  # hash of image stream (for repetition detection)
    stroke: bool = False
    fill: bool = False
    is_line: bool = False
    is_rect: bool = False
    existing_mcid: Optional[int] = None


class Annotation(_Model):
    id: str
    page: int
    subtype: str
    rect: BBox
    objgen: Optional[tuple[int, int]] = None
    annot_index: int  # index in the page /Annots array
    rect_user: Optional[BBox] = None  # rectangle in default user space (unrotated)
    uri: Optional[str] = None
    dest: Optional[str] = None
    contents: Optional[str] = None
    existing_struct_parent: Optional[int] = None
    # navigation links created by the pipeline (not present in the input PDF); materialised by the writer
    generated: bool = False
    nav_kind: Optional[str] = None  # "heading" | "figure" | "table" | "toc" | "url" | "email"
    target_element_id: Optional[str] = None
    target_page: Optional[int] = None
    target_xy: Optional[tuple[float, float]] = None  # default user space (left, top) on target_page
    # D67: internal destination (/Dest or GoTo /D) found in this document? None = no internal destination
    dest_resolves: Optional[bool] = None
    # D67: dead link removed by the navigation stage; the writer drops it from /Annots (its text stays)
    removed: bool = False


class Region(_Model):
    id: str
    page: int
    kind: Literal["column", "band", "table", "figure", "margin", "block"] = "block"
    bbox: BBox
    order: int = 0


class PageFeatures(_Model):
    text_op_count: int = 0
    char_count: int = 0
    image_count: int = 0
    image_coverage: float = 0.0  # fraction of page area covered by images
    path_count: int = 0
    invisible_text_chars: int = 0
    unmapped_unicode_chars: int = 0
    column_count: int = 1
    ruling_line_count: int = 0
    table_candidates: int = 0
    is_scanned: bool = False
    needs_ocr: bool = False
    has_existing_mcids: bool = False


class PageIR(_Model):
    index: int  # 0-based
    width: float
    height: float
    rotation: int = 0
    mediabox: tuple[float, float, float, float]
    cropbox: Optional[tuple[float, float, float, float]] = None
    content_op_count: int = 0
    content_digest: Optional[str] = None  # hash of parsed op stream (alignment guard)
    features: PageFeatures = Field(default_factory=PageFeatures)
    spans: list[TextSpan] = Field(default_factory=list)
    lines: list[Line] = Field(default_factory=list)
    graphics: list[GraphicObject] = Field(default_factory=list)
    annotations: list[Annotation] = Field(default_factory=list)
    regions: list[Region] = Field(default_factory=list)
    existing_struct_parents: Optional[int] = None
    tabs: Optional[str] = None
    layout_rotation: int = 0  # page rotation included in span/graphic coordinates (0 = unrotated user space)


# ---------------------------------------------------------------------------
# Semantic structure
# ---------------------------------------------------------------------------


class ContentRef(_Model):
    """Reference from a semantic element to grounded PDF content."""

    kind: Literal["span", "graphic", "annotation"]
    ref_id: str
    page: int
    seq: int = 0  # global reading sequence index (assigned by structure analysis)


class TableCellInfo(_Model):
    row: int
    col: int
    row_span: int = 1
    col_span: int = 1
    is_header: bool = False
    scope: Optional[Literal["Row", "Column", "Both"]] = None
    header_ids: list[str] = Field(default_factory=list)


class ListInfo(_Model):
    numbering: Literal["None", "Disc", "Circle", "Square", "Decimal", "UpperRoman",
                       "LowerRoman", "UpperAlpha", "LowerAlpha", "Unordered", "Ordered"] = "None"
    depth: int = 0
    label: Optional[str] = None


class ArtifactInfo(_Model):
    type: Literal["Pagination", "Layout", "Page", "Background"] = "Layout"
    subtype: Optional[Literal["Header", "Footer", "Watermark", "PageNum", "Bates"]] = None
    reason: str = ""


class Element(_Model):
    id: str
    role: Role
    parent_id: Optional[str] = None
    children: list[str] = Field(default_factory=list)
    content: list[ContentRef] = Field(default_factory=list)
    pages: list[int] = Field(default_factory=list)
    bbox: Optional[BBox] = None  # bbox on first page
    text: str = ""
    reading_order: Optional[int] = None
    region_id: Optional[str] = None
    # semantics
    alt: Optional[str] = None
    actual_text: Optional[str] = None
    expansion: Optional[str] = None
    lang: Optional[str] = None
    title: Optional[str] = None
    heading_level: Optional[int] = None
    list_info: Optional[ListInfo] = None
    table_cell: Optional[TableCellInfo] = None
    table_shape: Optional[tuple[int, int]] = None  # (rows, cols) for Table elements
    caption_id: Optional[str] = None  # for Figure/Table: associated Caption element
    caption_for: Optional[str] = None  # for Caption: the Figure/Table it describes
    artifact: Optional[ArtifactInfo] = None
    decorative: bool = False
    # quality / provenance
    confidence: float = 1.0
    needs_review: bool = False
    source_adapter: str = ""
    provenance: list[Provenance] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)
    # mapping back to existing structure (preserve mode)
    existing_objgen: Optional[tuple[int, int]] = None


class Severity(str, enum.Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class Issue(_Model):
    code: str
    severity: Severity = Severity.WARNING
    message: str
    stage: Optional[str] = None
    page: Optional[int] = None
    element_id: Optional[str] = None
    requirement_ids: list[str] = Field(default_factory=list)
    data: dict[str, Any] = Field(default_factory=dict)


class Decision(_Model):
    """A recorded automated decision (routing, fallback, accept/reject AI output)."""

    stage: str
    rule: str
    outcome: str
    reason: str
    features: dict[str, Any] = Field(default_factory=dict)
    alternatives: list[str] = Field(default_factory=list)
    fallback: bool = False
    timestamp: str = Field(default_factory=utcnow)


class Transformation(_Model):
    stage: str
    adapter: str
    adapter_version: str
    summary: str
    started: str
    finished: str
    duration_s: float
    cache_hit: bool = False
    params_hash: Optional[str] = None
    counts: dict[str, int] = Field(default_factory=dict)


class SourceInfo(_Model):
    filename: str
    sha256: str
    size_bytes: int
    pdf_version: str
    page_count: int
    encrypted: bool = False
    producer: Optional[str] = None
    creator: Optional[str] = None
    working_pdf_sha256: Optional[str] = None  # differs from sha256 if text recovery altered PDF
    working_pdf_note: Optional[str] = None


class MetadataIR(_Model):
    title: Optional[str] = None
    title_source: Optional[str] = None
    author: Optional[str] = None
    subject: Optional[str] = None
    keywords: Optional[str] = None
    lang: Optional[str] = None
    lang_source: Optional[str] = None
    lang_confidence: Optional[float] = None
    has_xmp: bool = False
    xmp_title: Optional[str] = None
    pdfua_part: Optional[str] = None
    display_doc_title: Optional[bool] = None
    has_outlines: bool = False


class FontInfo(_Model):
    name: str
    subtype: str
    embedded: bool
    has_to_unicode: bool
    pages: list[int] = Field(default_factory=list)


class TaggingState(_Model):
    marked: bool = False
    has_struct_tree: bool = False
    struct_elem_count: int = 0
    mcid_count: int = 0
    parent_tree_ok: Optional[bool] = None
    roles_used: dict[str, int] = Field(default_factory=dict)
    role_map: dict[str, str] = Field(default_factory=dict)
    usable: Optional[bool] = None
    problems: list[str] = Field(default_factory=list)
    suspects: bool = False


class DocumentProfile(_Model):
    """Document-level classification used for automatic routing."""

    born_digital_pages: int = 0
    scanned_pages: int = 0
    empty_pages: int = 0
    category: Literal["born_digital", "scanned", "mixed", "empty", "unknown"] = "unknown"
    already_tagged: bool = False
    existing_tags_usable: bool = False
    multi_column_pages: int = 0
    table_candidate_count: int = 0
    figure_candidate_count: int = 0
    complexity: Literal["simple", "moderate", "complex"] = "simple"
    notes: list[str] = Field(default_factory=list)


class DocumentIR(_Model):
    schema_version: str = IR_SCHEMA_VERSION
    ir_id: str
    created: str = Field(default_factory=utcnow)
    source: SourceInfo
    metadata: MetadataIR = Field(default_factory=MetadataIR)
    tagging: TaggingState = Field(default_factory=TaggingState)
    fonts: list[FontInfo] = Field(default_factory=list)
    profile: DocumentProfile = Field(default_factory=DocumentProfile)
    pages: list[PageIR] = Field(default_factory=list)
    # Semantic structure: flat element table + root id. The *original* (pre-existing)
    # structure is preserved separately from the *proposed* one.
    root_id: Optional[str] = None
    elements: dict[str, Element] = Field(default_factory=dict)
    original_root_id: Optional[str] = None
    original_elements: dict[str, Element] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    history: list[Transformation] = Field(default_factory=list)
    stage_state: dict[str, Any] = Field(default_factory=dict)

    # ---- helpers -------------------------------------------------------
    def span_index(self) -> dict[str, TextSpan]:
        return {s.id: s for p in self.pages for s in p.spans}

    def graphic_index(self) -> dict[str, GraphicObject]:
        return {g.id: g for p in self.pages for g in p.graphics}

    def annotation_index(self) -> dict[str, Annotation]:
        return {a.id: a for p in self.pages for a in p.annotations}

    def add_issue(self, code: str, message: str, severity: Severity = Severity.WARNING, **kw: Any) -> Issue:
        issue = Issue(code=code, message=message, severity=severity, **kw)
        self.issues.append(issue)
        return issue

    def add_decision(self, **kw: Any) -> Decision:
        d = Decision(**kw)
        self.decisions.append(d)
        return d

    def walk(self, root_id: Optional[str] = None, original: bool = False):
        """Depth-first walk of the (proposed or original) element tree."""
        elements = self.original_elements if original else self.elements
        rid = root_id or (self.original_root_id if original else self.root_id)
        if rid is None or rid not in elements:
            return
        stack = [(rid, 0)]
        seen: set[str] = set()
        while stack:
            eid, depth = stack.pop()
            if eid in seen:
                continue
            seen.add(eid)
            el = elements[eid]
            yield el, depth
            for cid in reversed(el.children):
                if cid in elements:
                    stack.append((cid, depth + 1))

    def content_elements(self) -> list[Element]:
        return [e for e in self.elements.values() if e.content]
