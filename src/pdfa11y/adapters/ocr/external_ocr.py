"""OCR with EasyOCR or PaddleOCR (alternatives to Tesseract for the Text Recovery stage).

Both tools run in their own isolated environment (``uv run --no-project --with ...``, like Docling) and return
recognised text with boxes; ``text_layer.add_text_layer`` turns them into an invisible, embedded, Unicode-mapped
text layer. The working-PDF bookkeeping is the same as for Tesseract: only pages with ``needs_ocr`` are touched,
rotated pages are skipped, the source file is never modified.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Literal, Optional

import pikepdf

from pdfa11y.adapters.ocr.text_layer import Word, add_text_layer, glyphless_font
from pdfa11y.adapters.structure.external import UV_ISOLATED, _run_isolated
from pdfa11y.ir.models import DocumentIR, Severity
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus

EASYOCR_VERSION = "1.7.2"
PADDLEOCR_VERSION = "3.7.0"
PADDLE_VERSION = "3.3.1"
# EasyOCR / PaddleOCR language codes for the Tesseract-style "deu+eng"
EASY_LANG = {"deu": "de", "eng": "en", "fra": "fr", "ita": "it", "spa": "es", "tur": "tr"}
PADDLE_LANG = {"deu": "de", "eng": "en", "fra": "fr", "ita": "it", "spa": "es", "tur": "tr"}


def model_dir(ctx, tool: str) -> Path:
    base = Path(os.environ.get("PDFA11Y_MODEL_DIR", ctx.settings.cache_dir.parent / "models"))
    d = (base / tool).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


class ExternalOCRParams(AdapterParams):
    dpi: int = 300
    lang: str = "deu+eng"
    min_mean_confidence: float = 60.0  # 0..100, as for Tesseract
    timeout_s: int = 1800


class _ExternalOCR(StageAdapter):
    stage = Stage.TEXT_RECOVERY
    version = "1.0"
    Params = ExternalOCRParams
    tool = ""

    def _recognise(self, ctx, pages: list[int], params: ExternalOCRParams) -> dict:  # pragma: no cover - abstract
        raise NotImplementedError

    def run(self, ir: Optional[DocumentIR], ctx, params: ExternalOCRParams) -> StageResult:  # type: ignore[override]
        assert ir is not None
        pages, skipped = [], []
        for p in ir.pages:
            if not p.features.needs_ocr:
                continue
            if p.rotation:
                skipped.append(p.index)
                ir.add_issue("ocr.rotated_page_skipped", "OCR on rotated scanned pages is not supported",
                             Severity.ERROR, stage="text_recovery", page=p.index, requirement_ids=["PER-19"])
            else:
                pages.append(p.index)
        if not pages:
            return StageResult(ir=ir, status=StageStatus.SKIPPED if not skipped else StageStatus.PARTIAL,
                               summary="no page needs OCR")
        data = self._recognise(ctx, pages, params)
        out_path = ctx.path("working_ocr.pdf")
        confs: dict[int, float] = {}
        n_words = 0
        with pikepdf.open(ctx.working_pdf) as pdf:
            font = glyphless_font(pdf)
            for pi in pages:
                entry = (data.get("pages") or {}).get(str(pi)) or {"words": []}
                cb = [float(v) for v in pdf.pages[pi].cropbox]  # the runner renders the crop box
                words = [Word(text=w["text"], x0=w["bbox"][0] + cb[0], y0=w["bbox"][1] + cb[1],
                              x1=w["bbox"][2] + cb[0], y1=w["bbox"][3] + cb[1], conf=float(w.get("conf", 1.0)))
                         for w in entry["words"]]
                n_words += add_text_layer(pdf, pi, words, font)
                confs[pi] = round(100 * sum(w.conf for w in words) / len(words), 2) if words else 0.0
            pdf.save(out_path)
        ctx.working_pdf = out_path
        ir.source.working_pdf_sha256 = hashlib.sha256(out_path.read_bytes()).hexdigest()
        ir.source.working_pdf_note = (f"invisible OCR text layer added by {self.tool} {data.get('version', '?')} "
                                      f"({params.lang}, {params.dpi} dpi)")
        for pi in pages:
            p = ir.pages[pi]
            p.features.needs_ocr = False
            p.content_digest = None
            if confs[pi] < params.min_mean_confidence:
                ir.add_issue("ocr.low_confidence", f"mean OCR confidence {confs[pi]:.1f} on page {pi}",
                             Severity.WARNING, stage="text_recovery", page=pi, requirement_ids=["PER-19"])
        ir.stage_state["ocr.mean_confidence"] = confs
        from pdfa11y.adapters.layout.grounded import iter_page_primitives
        for prims in iter_page_primitives(out_path, pages=set(pages)):
            ir.pages[prims.index].features.invisible_text_chars = sum(
                1 for g in prims.glyphs if g.render_mode == 3 and g.text.strip())
        ir.add_decision(stage="text_recovery", rule=f"{self.name}.text_layer", outcome="applied",
                        reason=f"{self.tool} text with boxes -> invisible glyphless text layer",
                        features={"pages": pages, "words": n_words, "mean_confidence": confs})
        return StageResult(ir=ir, status=StageStatus.PARTIAL if skipped else StageStatus.OK,
                           artifacts={"working_pdf": out_path}, counts={"ocr_pages": len(pages), "words": n_words,
                                                                       "skipped": len(skipped)},
                           summary=f"{self.tool}: OCR on {len(pages)} pages, {n_words} words; skipped {skipped}")


class EasyOCRText(_ExternalOCR):
    name = "easyocr"
    tool = "easyocr"
    description = "EasyOCR (Apache-2.0, PyTorch): invisible OCR text layer for pages without real text (isolated env)."
    requires = ("easyocr",)

    def _recognise(self, ctx, pages, params):
        langs = ",".join(EASY_LANG.get(l, l) for l in params.lang.split("+"))
        return _run_isolated("PDFA11Y_EASYOCR_CMD", UV_ISOLATED + ["--with", f"easyocr=={EASYOCR_VERSION}",
                                                                   "--with", "pypdfium2", "python"],
                             "easyocr_runner.py", [str(ctx.working_pdf), ",".join(map(str, pages)), str(params.dpi),
                                                   langs, str(model_dir(ctx, "easyocr"))], params.timeout_s)


RAPIDOCR_VERSION = "3.10.0"
ONNXRUNTIME_VERSION = "1.31.0"
RAPIDOCR_CMD = UV_ISOLATED + ["--with", f"rapidocr=={RAPIDOCR_VERSION}", "--with", f"onnxruntime=={ONNXRUNTIME_VERSION}",
                              "--with", "pypdfium2", "python"]


class RapidOCRParams(ExternalOCRParams):
    # PP-OCRv6 size; medium = the models PaddleOCR 3.7.0 loads for German (D47)
    model_size: Literal["tiny", "small", "medium"] = "tiny"  # 2026-11-21 author: tiny (medium = D47)


class RapidOCRText(_ExternalOCR):
    """The PP-OCRv6 models of PaddleOCR, run with ONNX Runtime: on the university VM (no oneDNN, R-24) 9 s (tiny) or
    63 s (medium) instead of 453 s per 4-page scan at about equal word F1 (E8, technology-benchmark.md section 15)."""
    name = "rapidocr"
    tool = "rapidocr"
    description = ("RapidOCR / PP-OCRv6 on ONNX Runtime (Apache-2.0): invisible OCR text layer for pages without "
                   "real text (isolated env).")
    requires = ("rapidocr",)
    Params = RapidOCRParams

    def _recognise(self, ctx, pages, params):
        # the multilingual PP-OCRv6 models are routed by language code; German covers English as well
        lang = PADDLE_LANG.get(params.lang.split("+")[0], params.lang.split("+")[0])
        return _run_isolated("PDFA11Y_RAPIDOCR_CMD", RAPIDOCR_CMD, "rapidocr_runner.py",
                             [str(ctx.working_pdf), ",".join(map(str, pages)), str(params.dpi), lang,
                              str(model_dir(ctx, "rapidocr")), params.model_size], params.timeout_s)


PADDLE_CMD = UV_ISOLATED +["--with", f"paddleocr=={PADDLEOCR_VERSION}", "--with", f"paddlepaddle=={PADDLE_VERSION}",
                            "--with", "pypdfium2", "python"]


def paddle_env(ctx) -> dict[str, str]:
    return {"PADDLE_PDX_CACHE_HOME": str(model_dir(ctx, "paddle"))}


class PaddleOCRText(_ExternalOCR):
    name = "paddleocr"
    tool = "paddleocr"
    description = "PaddleOCR 3 / PP-OCRv5 (Apache-2.0): invisible OCR text layer for pages without real text (isolated env)."
    requires = ("paddleocr",)

    def _recognise(self, ctx, pages, params):
        # PaddleOCR takes one language; the latin model of the first language also covers English
        lang = PADDLE_LANG.get(params.lang.split("+")[0], params.lang.split("+")[0])
        return _run_isolated("PDFA11Y_PADDLE_CMD", PADDLE_CMD, "paddle_runner.py",
                             [str(ctx.working_pdf), "ocr", ",".join(map(str, pages)), str(params.dpi), lang],
                             params.timeout_s, env=paddle_env(ctx))
