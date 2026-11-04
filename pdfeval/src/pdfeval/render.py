"""Seitenrendering (pypdfium2) mit Cache; Koordinatenumrechnung PDF -> Bild."""

from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

import numpy as np


class Renderer:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._cache: dict[tuple[int, float], np.ndarray] = {}

    def page_array(self, index: int, scale: float = 2.0) -> np.ndarray:
        key = (index, scale)
        if key not in self._cache:
            import pypdfium2 as pdfium
            doc = pdfium.PdfDocument(str(self.path))
            try:
                img = doc[index].render(scale=scale).to_pil().convert("RGB")
            finally:
                doc.close()
            if len(self._cache) > 8:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = np.asarray(img)
        return self._cache[key]

    def png(self, index: int, scale: float = 1.5, bbox=None, page_height: float | None = None, pad: float = 4.0,
            max_px: int = 1600) -> bytes:
        from PIL import Image
        arr = self.page_array(index, scale)
        if bbox is not None and page_height is not None:
            arr = arr[self.region(arr, bbox, page_height, scale, pad)]
        img = Image.fromarray(arr)
        if max(img.size) > max_px:
            f = max_px / max(img.size)
            img = img.resize((max(1, int(img.width * f)), max(1, int(img.height * f))))
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        return buf.getvalue()

    @staticmethod
    def region(arr: np.ndarray, bbox, page_height: float, scale: float, pad: float = 0.0):
        h, w = arr.shape[:2]
        x0 = int(max(0, (bbox[0] - pad) * scale)); x1 = int(min(w, (bbox[2] + pad) * scale))
        y0 = int(max(0, (page_height - bbox[3] - pad) * scale)); y1 = int(min(h, (page_height - bbox[1] + pad) * scale))
        if x1 <= x0:
            x1 = min(w, x0 + 1)
        if y1 <= y0:
            y1 = min(h, y0 + 1)
        return (slice(y0, y1), slice(x0, x1))


def rel_luminance(rgb) -> float:
    def ch(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (float(x) for x in rgb)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(a, b) -> float:
    la, lb = rel_luminance(a), rel_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def dominant_color(pixels: np.ndarray) -> tuple[float, float, float]:
    """Most frequent colour after quantisation to 32 levels per channel (deterministic)."""
    raw = pixels.reshape(-1, 3).astype(np.int32)
    flat = raw // 8
    keys = flat[:, 0] * 1024 + flat[:, 1] * 32 + flat[:, 2]
    vals, counts = np.unique(keys, return_counts=True)
    k = int(vals[np.argmax(counts)])
    m = raw[keys == k].mean(axis=0) / 255.0  # Mittel der echten Pixel des dominanten Bins (keine Bin-Mitte)
    return (float(m[0]), float(m[1]), float(m[2]))


def extreme_color(pixels: np.ndarray, bg) -> tuple[float, float, float]:
    """Pixel colour farthest (in luminance) from the background: robust foreground estimate for raster text."""
    flat = pixels.reshape(-1, 3).astype(np.float64) / 255.0
    lum = 0.2126 * flat[:, 0] + 0.7152 * flat[:, 1] + 0.0722 * flat[:, 2]
    bl = 0.2126 * bg[0] + 0.7152 * bg[1] + 0.0722 * bg[2]
    d = np.abs(lum - bl)
    thr = np.quantile(d, 0.95)
    sel = flat[d >= thr]
    m = sel.mean(axis=0)
    return (float(m[0]), float(m[1]), float(m[2]))


@lru_cache(maxsize=1)
def pdfium_version() -> str:
    try:
        import pypdfium2
        return str(pypdfium2.V_PYPDFIUM2)
    except Exception:
        return "unknown"
