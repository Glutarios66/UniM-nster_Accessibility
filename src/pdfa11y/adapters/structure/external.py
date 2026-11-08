"""Structure from external layout tools: OpenDataLoader, Docling, DocLayout-YOLO.

Every tool only delivers typed regions; ``regions.build_from_regions`` maps them onto pdfa11y's grounded text
lines, so the tagging stays exact (every glyph is still tied to its content-stream operator). The tools differ
in what they see:

=================  ==========================  ==============  ===============  =============================
adapter            tool                        reading order   heading levels   runs
=================  ==========================  ==============  ===============  =============================
opendataloader     OpenDataLoader PDF (Java)   yes (XY-Cut++)  yes              in process (Python wrapper)
docling            Docling (layout model)      yes             yes              isolated environment (uv)
doclayout_yolo     DocLayout-YOLO (image)      no -> XY-cut    no -> normalised isolated environment (uv), AGPL
paddle_layout      PaddleOCR PP-DocLayout      no -> XY-cut    no -> normalised isolated environment (uv)
=================  ==========================  ==============  ===============  =============================

Heavy tools run in their own environment (``uv run --no-project --with <tool>==<version>``), so their
dependencies (PyTorch, ...) never enter the project environment. The command can be replaced through
PDFA11Y_DOCLING_CMD / PDFA11Y_DOCLAYOUT_YOLO_CMD / PDFA11Y_PADDLE_CMD (e.g. the python of a prepared virtualenv).
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from pdfa11y.adapters.layout.xycut import Box, xycut
from pdfa11y.adapters.structure.regions import Region, RegionParams, build_from_regions
from pdfa11y.ir.models import BBox, DocumentIR, Provenance, Severity
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

HERE = Path(__file__).resolve().parents[1] / "external"
UV_ISOLATED = ["uv", "run", "--no-project", "--python", "3.12", "--exclude-newer", "2026-10-23"]


def _regions_from_json(data: dict, n_pages: int) -> dict[int, Optional[list[Region]]]:
    out: dict[int, Optional[list[Region]]] = {}
    for k, regs in (data.get("pages") or {}).items():
        pi = int(k)
        if 0 <= pi < n_pages:
            out[pi] = [Region(role=r["role"], bbox=BBox(x0=min(r["bbox"][0], r["bbox"][2]), y0=min(r["bbox"][1], r["bbox"][3]),
                                                       x1=max(r["bbox"][0], r["bbox"][2]), y1=max(r["bbox"][1], r["bbox"][3])),
                              level=int(r.get("level") or 0), text=r.get("text") or "",
                              confidence=float(r.get("confidence") or 0.6), alt=r.get("alt") or "", group=r.get("group"))
                       for r in regs]
    for pi in range(n_pages):
        out.setdefault(pi, [])  # tool saw the page but found nothing: all lines stay (unclaimed -> P)
    return out


def _run_isolated(cmd_env: str, default: list[str], script: str, args: list[str], timeout: int,
                  env: Optional[dict[str, str]] = None) -> dict:
    prefix = shlex.split(os.environ[cmd_env]) if os.environ.get(cmd_env) else default
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "regions.json"
        cmd = prefix + [str(HERE / script)] + [args[0], str(out)] + args[1:]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, **env} if env else None)
        if r.returncode != 0 or not out.exists():
            raise RuntimeError(f"{script} failed (rc={r.returncode}): {(r.stderr or r.stdout)[-600:]}")
        return json.loads(out.read_text(encoding="utf-8"))


def _finish(adapter: StageAdapter, ir: DocumentIR, ctx, regions, rp: RegionParams, tool: str, version: str,
            t0: float) -> StageResult:
    prov = Provenance(stage="structure", adapter=adapter.name, method=f"external:{tool}", model=f"{tool} {version}")
    stats = build_from_regions(ir, ctx, regions, rp, prov)
    ir.add_decision(stage="structure", rule=f"{adapter.name}.regions", outcome="applied",
                    reason=f"layout regions from {tool} {version}, grounded on pdfa11y text lines",
                    features={**stats, "tool": tool, "version": version, "seconds": round(time.monotonic() - t0, 2)})
    status = StageStatus.OK if not stats["rejected_unaligned"] and not stats["pages_fallback_rules"] else StageStatus.PARTIAL
    return StageResult(ir=ir, status=status, counts=stats,
                       summary=f"{tool} {version}: " + ", ".join(f"{k}={v}" for k, v in stats.items()))


# ---------------------------------------------------------------------------
# OpenDataLoader
# ---------------------------------------------------------------------------


class OpenDataLoaderParams(AdapterParams):
    use_struct_tree: bool = False      # let OpenDataLoader read existing tags
    include_header_footer: bool = True  # header/footer regions -> artifacts
    use_rule_tables: bool = True
    min_text_similarity: float = 0.55
    timeout_s: int = 900


ODL_ROLE = {"heading": "heading", "paragraph": "paragraph", "caption": "caption", "image": "figure", "picture": "figure",
            "table": "table", "header": "header", "footer": "footer", "formula": "formula", "list item": "list_item",
            "footnote": "footnote", "text block": None, "list": None}


def odl_regions(data: dict, n_pages: int) -> dict[int, Optional[list[Region]]]:
    """OpenDataLoader JSON (kids in reading order; bbox in PDF points, origin bottom-left; pages 1-based)."""
    pages: dict[int, list[Region]] = {}

    def add(el: dict, group: Optional[str]) -> None:
        t = (el.get("type") or "").lower()
        role = ODL_ROLE.get(t, "paragraph")
        bb = el.get("bounding box")
        if role is not None and bb and el.get("page number"):
            lvl = el.get("heading level") or 0
            if t == "heading" and str(el.get("level", "")).lower() in ("doctitle", "title"):
                role = "title"
            alt = el.get("alt") or "" if (el.get("alt_source") or "missing") != "missing" else ""
            pages.setdefault(int(el["page number"]) - 1, []).append(Region(
                role=role, bbox=BBox(x0=bb[0], y0=bb[1], x1=bb[2], y1=bb[3]), level=int(lvl or 0),
                text=el.get("content") or "", confidence=0.7, alt=alt, group=group))
            if role != "list_item":
                return
        for key in ("list items", "kids"):
            for k in el.get(key) or []:
                add(k, f"odl-list-{el.get('id')}" if t == "list" else group)

    for el in data.get("kids") or []:
        add(el, None)
    return {pi: pages.get(pi, []) for pi in range(n_pages)}


class OpenDataLoaderStructure(StageAdapter):
    name = "opendataloader"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = "OpenDataLoader PDF (Apache-2.0, Java): layout, reading order (XY-Cut++), headings, lists -> grounded regions."
    requires = ("opendataloader",)
    Params = OpenDataLoaderParams

    def run(self, ir: Optional[DocumentIR], ctx, params: OpenDataLoaderParams) -> StageResult:  # type: ignore[override]
        import opendataloader_pdf
        from importlib.metadata import version
        assert ir is not None
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory() as td:
            opendataloader_pdf.convert(input_path=[str(ctx.working_pdf)], output_dir=td, format="json", quiet=True,
                                       use_struct_tree=params.use_struct_tree,
                                       include_header_footer=params.include_header_footer, image_output="off")
            js = next(Path(td).glob("*.json"))
            data = json.loads(js.read_text(encoding="utf-8"))
        regions = odl_regions(data, len(ir.pages))
        rp = RegionParams(adapter=self.name, min_text_similarity=params.min_text_similarity,
                          use_rule_tables=params.use_rule_tables)
        return _finish(self, ir, ctx, regions, rp, "opendataloader-pdf", version("opendataloader-pdf"), t0)


# ---------------------------------------------------------------------------
# Docling
# ---------------------------------------------------------------------------


class DoclingParams(AdapterParams):
    use_rule_tables: bool = True
    min_text_similarity: float = 0.55
    timeout_s: int = 1800


class DoclingStructure(StageAdapter):
    name = "docling"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = "Docling (IBM, MIT): layout model + reading order -> grounded regions (isolated environment)."
    requires = ("docling",)
    Params = DoclingParams

    def run(self, ir: Optional[DocumentIR], ctx, params: DoclingParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        t0 = time.monotonic()
        data = _run_isolated("PDFA11Y_DOCLING_CMD", UV_ISOLATED + ["--with", "docling==2.142.0", "python"],
                             "docling_runner.py", [str(ctx.working_pdf)], params.timeout_s)
        regions = _regions_from_json(data, len(ir.pages))
        rp = RegionParams(adapter=self.name, min_text_similarity=params.min_text_similarity,
                          use_rule_tables=params.use_rule_tables)
        return _finish(self, ir, ctx, regions, rp, "docling", data.get("version", "?"), t0)


# ---------------------------------------------------------------------------
# DocLayout-YOLO
# ---------------------------------------------------------------------------


class DocLayoutYoloParams(AdapterParams):
    imgsz: int = 1024
    conf: float = 0.2
    use_rule_tables: bool = True
    timeout_s: int = 1800


def order_regions(regs: list[Region]) -> list[Region]:
    """Reading order for unordered detections: XY-cut over the region boxes (pdfa11y's own algorithm)."""
    if len(regs) < 2:
        return regs
    # a constant em: the height of a region (a whole paragraph) says nothing about the text size
    boxes = [Box(x0=r.bbox.x0, y0=r.bbox.y0, x1=r.bbox.x1, y1=r.bbox.y1, size=10.0, item=r) for r in regs]
    return [b.item for leaf in xycut(boxes) for b in sorted(leaf, key=lambda b: (-b.y1, b.x0))]


class DocLayoutYoloStructure(StageAdapter):
    name = "doclayout_yolo"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = ("DocLayout-YOLO (AGPL-3.0): layout detection on page images -> regions ordered by XY-cut, "
                   "grounded on text lines (no text check: the detector returns no text).")
    requires = ("doclayout_yolo",)
    Params = DocLayoutYoloParams

    def run(self, ir: Optional[DocumentIR], ctx, params: DocLayoutYoloParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        t0 = time.monotonic()
        weights = os.environ["PDFA11Y_DOCLAYOUT_YOLO_WEIGHTS"]
        data = _run_isolated("PDFA11Y_DOCLAYOUT_YOLO_CMD",
                             UV_ISOLATED + ["--with", "doclayout-yolo==0.0.4", "--with", "huggingface_hub",  # imported, not declared
                                            "--with", "pypdfium2", "python"],
                             "doclayout_yolo_runner.py", [str(ctx.working_pdf), weights, str(params.imgsz), str(params.conf)],
                             params.timeout_s)
        regions = {pi: (order_regions(r) if r else r) for pi, r in _regions_from_json(data, len(ir.pages)).items()}
        rp = RegionParams(adapter=self.name, require_text_match=False, use_rule_tables=params.use_rule_tables)
        res = _finish(self, ir, ctx, regions, rp, "doclayout-yolo", data.get("version", "?"), t0)
        ir.add_issue("structure.doclayout_yolo_levels", "DocLayout-YOLO detects headings without levels; levels were "
                     "normalised (all headings start at H2 below the title)", Severity.INFO, stage="structure")
        return res



# ---------------------------------------------------------------------------
# PaddleOCR layout detection (PP-DocLayout)
# ---------------------------------------------------------------------------


class PaddleLayoutParams(AdapterParams):
    model: str = "PP-DocLayout_plus-L"
    conf: float = 0.5
    use_rule_tables: bool = True
    timeout_s: int = 1800


class PaddleLayoutStructure(StageAdapter):
    name = "paddle_layout"
    stage = Stage.STRUCTURE
    version = "1.0"
    description = ("PaddleOCR PP-DocLayout (Apache-2.0): layout detection on page images (titles, headings, text, "
                   "figures, tables, captions, footnotes, headers/footers) -> regions ordered by XY-cut, grounded on "
                   "text lines (isolated environment).")
    requires = ("paddleocr",)
    Params = PaddleLayoutParams

    def run(self, ir: Optional[DocumentIR], ctx, params: PaddleLayoutParams) -> StageResult:  # type: ignore[override]
        from pdfa11y.adapters.ocr.external_ocr import PADDLE_CMD, paddle_env
        assert ir is not None
        t0 = time.monotonic()
        data = _run_isolated("PDFA11Y_PADDLE_CMD", PADDLE_CMD, "paddle_runner.py",
                             [str(ctx.working_pdf), "layout", params.model, str(params.conf)], params.timeout_s,
                             env=paddle_env(ctx))
        regions = {pi: (order_regions(r) if r else r) for pi, r in _regions_from_json(data, len(ir.pages)).items()}
        rp = RegionParams(adapter=self.name, require_text_match=False, use_rule_tables=params.use_rule_tables)
        res = _finish(self, ir, ctx, regions, rp, "paddleocr-layout", data.get("version", "?"), t0)
        ir.add_issue("structure.paddle_layout_levels", "PP-DocLayout detects headings without levels and no lists; "
                     "levels were normalised", Severity.INFO, stage="structure")
        return res


_ = Any
