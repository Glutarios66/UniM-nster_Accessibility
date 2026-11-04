"""Text recovery for scanned pages with Tesseract (external process, Apache-2.0).

For each page that needs OCR the page is rendered (pypdfium2), Tesseract
produces a *text-only* PDF page (invisible text, render mode 3, embedded
glyphless font with ToUnicode) plus TSV word confidences.  The text page's
operators are appended to the original page content stream (scaled to the page)
so that the original appearance is untouched and the invisible text is real,
groundable content for the later stages.  The result is a new versioned
working PDF; the source file is never modified.
"""

from __future__ import annotations

import csv
import hashlib
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

import pikepdf

from pdfa11y.infrastructure.capabilities import get_capability
from pdfa11y.ir.models import DocumentIR, Severity
from pdfa11y.ports.stage import AdapterParams, AdapterUnavailable, Stage, StageAdapter, StageResult, StageStatus


class OCRParams(AdapterParams):
    dpi: int = 300
    lang: str = "eng"
    psm: int = 3
    timeout_s: int = 300
    min_mean_confidence: float = 60.0


class TesseractOCR(StageAdapter):
    name = "tesseract_ocr"
    stage = Stage.TEXT_RECOVERY
    version = "1.0"
    description = "Adds an invisible OCR text layer (Tesseract) to pages that have no real text."
    requires = ("tesseract",)
    Params = OCRParams

    def run(self, ir: Optional[DocumentIR], ctx, params: OCRParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        cap = get_capability("tesseract")
        missing_langs = [l for l in params.lang.split("+") if l not in cap.info.get("languages", [])]
        if missing_langs:
            raise AdapterUnavailable(f"tesseract language data missing: {missing_langs}")
        pages = [p for p in ir.pages if p.features.needs_ocr]
        if not pages:
            return StageResult(ir=ir, status=StageStatus.SKIPPED, summary="no page needs OCR")
        import pypdfium2 as pdfium
        out_path = ctx.path("working_ocr.pdf")
        confs: dict[int, float] = {}
        skipped: list[int] = []
        with tempfile.TemporaryDirectory(prefix="pdfa11y-ocr-") as td, pikepdf.open(ctx.working_pdf) as pdf:
            tdp = Path(td)
            doc = pdfium.PdfDocument(str(ctx.working_pdf))
            for p in pages:
                if p.rotation:
                    skipped.append(p.index)
                    ir.add_issue("ocr.rotated_page_skipped", "OCR on rotated scanned pages is not supported",
                                 Severity.ERROR, stage="text_recovery", page=p.index, requirement_ids=["PER-19"])
                    continue
                img = doc[p.index].render(scale=params.dpi / 72).to_pil()
                png = tdp / f"p{p.index}.png"
                img.save(png)
                base = tdp / f"p{p.index}"
                cmd = [ctx.settings.tesseract_bin, str(png), str(base), "-l", params.lang, "--psm", str(params.psm),
                       "-c", "textonly_pdf=1", "pdf", "tsv"]
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=params.timeout_s)
                if r.returncode != 0 or not (base.with_suffix(".pdf")).exists():
                    raise RuntimeError(f"tesseract failed on page {p.index}: {r.stderr[-500:]}")
                confs[p.index] = _mean_conf(base.with_suffix(".tsv"))
                _merge_text_layer(pdf, p.index, base.with_suffix(".pdf"), img.width, img.height, params.dpi)
            doc.close()
            pdf.save(out_path)
        ctx.working_pdf = out_path
        h = hashlib.sha256(out_path.read_bytes()).hexdigest()
        ir.source.working_pdf_sha256 = h
        ir.source.working_pdf_note = f"invisible OCR text layer added by tesseract {cap.version} ({params.lang}, {params.dpi} dpi)"
        for p in pages:
            if p.index in confs:
                p.features.needs_ocr = False
                p.content_digest = None  # content changed; layout stage recomputes
                c = confs[p.index]
                if c < params.min_mean_confidence:
                    ir.add_issue("ocr.low_confidence", f"mean OCR word confidence {c:.1f} on page {p.index}",
                                 Severity.WARNING, stage="text_recovery", page=p.index, requirement_ids=["PER-19"])
        ir.stage_state["ocr.mean_confidence"] = confs
        # refresh invisible text counts for routing / artifact rules
        from pdfa11y.adapters.layout.grounded import iter_page_primitives
        for prims in iter_page_primitives(out_path, pages={p.index for p in pages}):
            ir.pages[prims.index].features.invisible_text_chars = sum(
                1 for g in prims.glyphs if g.render_mode == 3 and g.text.strip())
        status = StageStatus.PARTIAL if skipped else StageStatus.OK
        return StageResult(ir=ir, status=status, artifacts={"working_pdf": out_path},
                           summary=f"OCR on {len(confs)} pages (mean conf {sum(confs.values()) / max(len(confs), 1):.1f}); "
                                   f"skipped {skipped}", counts={"ocr_pages": len(confs), "skipped": len(skipped)})


def _mean_conf(tsv: Path) -> float:
    vals = []
    try:
        with open(tsv, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                try:
                    c = float(row.get("conf", -1))
                except ValueError:
                    continue
                if c >= 0 and (row.get("text") or "").strip():
                    vals.append(c)
    except OSError:
        return 0.0
    return round(sum(vals) / len(vals), 2) if vals else 0.0


def _merge_text_layer(pdf: pikepdf.Pdf, page_index: int, text_pdf: Path, img_w: int, img_h: int, dpi: int) -> None:
    page = pdf.pages[page_index]
    with pikepdf.open(text_pdf) as tp:
        tpage = tp.pages[0]
        tw, th = float(tpage.mediabox[2]) - float(tpage.mediabox[0]), float(tpage.mediabox[3]) - float(tpage.mediabox[1])
        ops = list(pikepdf.parse_content_stream(tpage))
        fonts = tpage.obj.Resources.get("/Font", {})
        rename: dict[str, str] = {}
        res = page.obj.get("/Resources")
        if res is None:
            page.obj.Resources = pikepdf.Dictionary()
            res = page.obj.Resources
        if "/Font" not in res:
            res.Font = pikepdf.Dictionary()
        for k, f in fonts.items():
            new = f"/OCR{page_index}{str(k).lstrip('/').replace('-', '')}"
            res.Font[new] = pdf.copy_foreign(f)
            rename[str(k)] = new
    new_ops = []
    for op in ops:
        if not isinstance(op, pikepdf.ContentStreamInlineImage) and str(op.operator) == "Tf":
            operands = list(op.operands)
            operands[0] = pikepdf.Name(rename.get(str(operands[0]), str(operands[0])))
            op = pikepdf.ContentStreamInstruction(operands, op.operator)
        new_ops.append(op)
    mb = [float(v) for v in page.mediabox]
    sx = (mb[2] - mb[0]) / tw
    sy = (mb[3] - mb[1]) / th
    orig = list(pikepdf.parse_content_stream(page))
    q = pikepdf.ContentStreamInstruction([], pikepdf.Operator("q"))
    Q = pikepdf.ContentStreamInstruction([], pikepdf.Operator("Q"))
    cm = pikepdf.ContentStreamInstruction([sx, 0, 0, sy, mb[0], mb[1]], pikepdf.Operator("cm"))
    combined = [q, *orig, Q, q, cm, *new_ops, Q]
    page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(combined))
    _ = (img_w, img_h, dpi)


class NoTextRecoveryParams(AdapterParams):
    pass


class NoTextRecovery(StageAdapter):
    name = "none"
    stage = Stage.TEXT_RECOVERY
    version = "1.0"
    description = "No OCR; pages without text are reported (PER-19)."
    Params = NoTextRecoveryParams

    def run(self, ir, ctx, params) -> StageResult:  # type: ignore[override]
        assert ir is not None
        pages = [p.index for p in ir.pages if p.features.needs_ocr]
        for pi in pages:
            ir.add_issue("ocr.not_performed", "page has no text layer and OCR is disabled", Severity.ERROR,
                         stage="text_recovery", page=pi, requirement_ids=["PER-19"])
        return StageResult(ir=ir, status=StageStatus.SKIPPED if not pages else StageStatus.PARTIAL,
                           summary=f"OCR disabled; {len(pages)} pages without text")
