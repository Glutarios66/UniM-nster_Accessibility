"""Page rendering and cropping (pypdfium2) for VLM inputs and visual regression tests."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Optional

from pdfa11y.ir.models import BBox


def render_page_png(pdf: Path, page_index: int, max_px: int = 1600, scale: Optional[float] = None) -> tuple[bytes, int, int]:
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(pdf))
    try:
        page = doc[page_index]
        w, h = page.get_size()
        s = scale or min(3.0, max_px / max(w, h))
        img = page.render(scale=s).to_pil().convert("RGB")
    finally:
        doc.close()
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue(), img.width, img.height


def crop_png(png: bytes, nbox: BBox, pad: float = 0.01, min_px: int = 64) -> bytes:
    from PIL import Image
    im = Image.open(io.BytesIO(png))
    W, H = im.size
    x0 = max(0, int((nbox.x0 - pad) * W)); y0 = max(0, int((nbox.y0 - pad) * H))
    x1 = min(W, int((nbox.x1 + pad) * W)); y1 = min(H, int((nbox.y1 + pad) * H))
    if x1 - x0 < min_px or y1 - y0 < min_px:
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        x0, x1 = max(0, cx - min_px), min(W, cx + min_px)
        y0, y1 = max(0, cy - min_px), min(H, cy + min_px)
    out = io.BytesIO()
    im.crop((x0, y0, x1, y1)).save(out, "PNG")
    return out.getvalue()


def page_pixels(pdf: Path, page_index: int, scale: float = 1.0):
    """Grayscale pixel array for visual comparison (tests)."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(pdf))
    try:
        return doc[page_index].render(scale=scale).to_pil().convert("L")
    finally:
        doc.close()
