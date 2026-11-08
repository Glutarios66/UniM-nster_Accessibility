"""Abgeleitete Korpusdokumente: gescannte Fassungen und PDF-2.0-Fassungen. Deterministisch (Seed 20261107).

uv run python derive_corpus.py <AUSGABEORDNER>
"""
import io
import random
import sys
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[3] / "Test Files"
OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
SEED = 20261107


def scan(src: str, name: str, dpi: int, noisy: bool) -> None:
    """Bild-only-PDF. noisy: 150 dpi, Graustufen, 0,6° Schräglage, Unschärfe, Rauschen, JPEG-Qualität 60."""
    rng = np.random.default_rng(SEED)
    doc = pdfium.PdfDocument(str(ROOT / src))
    pages = []
    for i in range(len(doc)):
        w, h = doc[i].get_size()
        img = doc[i].render(scale=dpi / 72).to_pil().convert("RGB")
        if noisy:
            img = img.convert("L").rotate(0.6, resample=Image.BICUBIC, fillcolor=255).filter(ImageFilter.GaussianBlur(0.5))
            a = np.asarray(img, dtype=np.float32) + rng.normal(0, 6, (img.height, img.width))
            img = Image.fromarray(np.clip(a, 0, 255).astype("uint8"))
        b = io.BytesIO()
        img.save(b, "JPEG", quality=60 if noisy else 85)
        pages.append((b.getvalue(), img.width, img.height, w, h))
    pdf = pikepdf.new()
    for data, iw, ih, w, h in pages:
        im = pikepdf.Stream(pdf, data, Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=iw, Height=ih,
                            ColorSpace=pikepdf.Name.DeviceGray if noisy else pikepdf.Name.DeviceRGB,
                            BitsPerComponent=8, Filter=pikepdf.Name.DCTDecode)
        page = pdf.add_blank_page(page_size=(w, h))
        page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=pdf.make_indirect(im)))
        page.Contents = pdf.make_stream(f"q {w} 0 0 {h} 0 0 cm /Im0 Do Q".encode())
    pdf.save(OUT / f"{name}.pdf", deterministic_id=True)


def v20(src: str, name: str) -> None:
    with pikepdf.open(ROOT / src) as p:
        p.save(OUT / f"{name}.pdf", force_version="2.0", deterministic_id=True)


random.seed(SEED)
scan("gesamtmitdb2518.pdf", "scan_db2518_clean", 300, False)
scan("gesamtmitdb2518.pdf", "scan_db2518_noisy", 150, True)
scan("info_plagiate_prueflinge.pdf", "scan_plagiate_clean", 300, False)
scan("info_plagiate_prueflinge.pdf", "scan_plagiate_noisy", 150, True)
v20("GPT.pdf", "gpt_pdf20")
v20("info_plagiate_prueflinge.pdf", "plagiate_pdf20")
print(sorted(p.name for p in OUT.glob("*.pdf")))
