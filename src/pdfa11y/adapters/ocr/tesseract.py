from __future__ import annotations

import csv
import hashlib
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

import pikepdf

from pdfa11y.adapters.ocr.text_layer import Word, add_text_layer, glyphless_font
from pdfa11y.infrastructure.capabilities import get_capability
from pdfa11y.ir.models import DocumentIR, Severity
from pdfa11y.ports.stage import AdapterParams, AdapterUnavailable, Stage, StageAdapter, StageResult, StageStatus


class OCRParams(AdapterParams):
    dpi: int = 300
    lang: str = "deu+eng"
    psm: int = 3
    timeout_s: int = 300
    min_mean_confidence: float = 60.0


class TesseractOCR(StageAdapter):
    name = "tesseract_ocr"
    stage = Stage.TEXT_RECOVERY
    version = "1.1"
    description = "Adds an invisible OCR text layer (Tesseract) to pages that have no real text."
    requires = ("tesseract",)
    Params = OCRParams

    def run(self, ir: Optional[DocumentIR], ctx, params: OCRParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        cap = get_capability("tesseract")
        installed = cap.info.get("languages", [])
        requested = params.lang.split("+")
        langs = [l for l in requested if l in installed]
        if not langs:
            raise AdapterUnavailable(f"tesseract language data missing: {requested}")
        if len(langs) < len(requested):
            missing = [l for l in requested if l not in langs]
            ir.add_issue("ocr.language_missing", f"tesseract language data missing for {missing}; running with {langs}, "
                         "umlauts and special characters may be lost", Severity.WARNING, stage="text_recovery",
                         requirement_ids=["PER-19"])
        lang = "+".join(langs)
        pages = [p for p in ir.pages if p.features.needs_ocr]
        if not pages:
            return StageResult(ir=ir, status=StageStatus.SKIPPED, summary="no page needs OCR")
        import pypdfium2 as pdfium
        out_path = ctx.path("working_ocr.pdf")
        confs: dict[int, float] = {}
        skipped: list[int] = []
        pending: list[int] = []
        with tempfile.TemporaryDirectory(prefix="pdfa11y-ocr-") as td, pikepdf.open(ctx.working_pdf) as pdf:
            tdp = Path(td)
            doc = pdfium.PdfDocument(str(ctx.working_pdf))
            font = glyphless_font(pdf)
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
                cmd = [ctx.settings.tesseract_bin, str(png), str(base), "-l", lang, "--psm", str(params.psm), "tsv"]
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=params.timeout_s)
                if r.returncode != 0 or not (base.with_suffix(".tsv")).exists():
                    raise RuntimeError(f"tesseract failed on page {p.index}: {r.stderr[-500:]}")
                confs[p.index] = _mean_conf(base.with_suffix(".tsv"))
                replace_ops = ir.stage_state.get("ocr.replace_ops", {}).get(str(p.index))
                written = add_text_layer(pdf, p.index, _tsv_words(base.with_suffix(".tsv"), pdf.pages[p.index], params.dpi),
                                         font, replace_ops, params.min_mean_confidence / 100)
                if replace_ops and not written:
                    pending.append(p.index)
                    ir.add_issue("ocr.replacement_rejected", "No usable replacement OCR; original layer retained",
                                 Severity.WARNING, stage="text_recovery", page=p.index)
            doc.close()
            pdf.save(out_path)
        ctx.working_pdf = out_path
        h = hashlib.sha256(out_path.read_bytes()).hexdigest()
        ir.source.working_pdf_sha256 = h
        ir.source.working_pdf_note = f"invisible OCR text layer added by tesseract {cap.version} ({lang}, {params.dpi} dpi)"
        for p in pages:
            if p.index in confs:
                p.features.needs_ocr = p.index in pending
                if p.index not in pending and ir.stage_state.get("ocr.replace_ops", {}).pop(str(p.index), None):
                    ir.add_decision(stage="text_recovery", rule="ocr.replace_existing", outcome="applied",
                                    reason="corrupt invisible text replaced after usable OCR", features={"page": p.index})
                p.content_digest = None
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
        status = StageStatus.PARTIAL if skipped or pending else StageStatus.OK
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


def _tsv_words(tsv: Path, page: pikepdf.Page, dpi: int) -> list[Word]:
    """Word boxes (pixels, origin top left of the rendered crop box) -> PDF user space."""
    cb = [float(v) for v in page.cropbox]
    k = 72.0 / dpi
    out = []
    with open(tsv, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE):
            text = (row.get("text") or "").strip()
            if row.get("level") != "5" or not text:
                continue
            x, y, w, h = (float(row[c]) * k for c in ("left", "top", "width", "height"))
            out.append(Word(text=text, x0=cb[0] + x, y0=cb[3] - y - h, x1=cb[0] + x + w, y1=cb[3] - y,
                            conf=max(float(row.get("conf") or 0), 0.0) / 100))
    return out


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
