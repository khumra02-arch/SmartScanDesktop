"""PDF generation (img2pdf, pure Python). Black & white pages are stored losslessly as 1-bit images."""
from __future__ import annotations

import io

import img2pdf
import numpy as np
from PIL import Image

from .engine import Result, to_pil

MM_PT = 72.0 / 25.4
PAPERS = {"A4": (210, 297), "A3": (297, 420), "A5": (148, 210), "Letter": (215.9, 279.4)}
PAPER_NAMES = ["A4", "A3", "A5", "Letter", "Custom"]


def paper_mm(name: str, custom_w: int = 210, custom_h: int = 297) -> tuple[float, float]:
    if name in PAPERS:
        return PAPERS[name]
    return float(min(max(custom_w, 50), 1200)), float(min(max(custom_h, 50), 1200))


def _encode(r: Result, jpeg_quality: int) -> bytes:
    buf = io.BytesIO()
    if r.is_bilevel:
        # 0/255 -> true 1-bit image without dithering
        Image.fromarray(r.image).convert("1", dither=Image.Dither.NONE).save(buf, "PNG", optimize=True)
    else:
        to_pil(r.image).save(buf, "JPEG", quality=jpeg_quality, subsampling=0 if jpeg_quality >= 90 else 2)
    return buf.getvalue()


def build_pdf(results: list[Result], paper_w_mm: float, paper_h_mm: float, margin_mm: float,
              jpeg_quality: int = 85) -> bytes:
    """One page per result, in order. Landscape is chosen per page; images are fitted, never stretched."""
    if not results:
        raise ValueError("no pages")
    pw0, ph0 = paper_w_mm * MM_PT, paper_h_mm * MM_PT
    m = margin_mm * MM_PT
    imgs = [_encode(r, jpeg_quality) for r in results]

    def layout(wpx, hpx, ndpi):
        pw, ph = (ph0, pw0) if wpx > hpx else (pw0, ph0)
        bw, bh = max(1.0, pw - 2 * m), max(1.0, ph - 2 * m)
        s = min(bw / wpx, bh / hpx)
        return pw, ph, wpx * s, hpx * s

    return img2pdf.convert(imgs, layout_fun=layout, producer="Smart Scan & Print", creator="Smart Scan & Print")
