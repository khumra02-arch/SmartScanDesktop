"""Importing files: originals are copied into app storage (never modified); PDFs are split into page images."""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from .store import originals_dir

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
SUPPORTED = IMAGE_EXT | {".pdf"}
MAX_PDF_PAGES = 60


class ImportError_(Exception):
    pass


def is_supported(path: str) -> bool:
    return Path(path).suffix.lower() in SUPPORTED


def _expand_pdf(copy: Path, display: str) -> list[tuple[str, str]]:
    try:
        import fitz  # PyMuPDF (bundled into the EXE, works offline)
    except Exception as e:  # pragma: no cover
        raise ImportError_("PDF support is not available in this build.") from e
    out = []
    with fitz.open(str(copy)) as doc:
        if doc.needs_pass:
            raise ImportError_(f"{display} is password protected.")
        for i in range(min(len(doc), MAX_PDF_PAGES)):
            pix = doc[i].get_pixmap(dpi=200, alpha=False)
            png = f"{copy}_p{i + 1}.png"
            pix.save(png)
            out.append((f"{Path(display).stem} (page {i + 1})", png))
    return out


def _sniff(path: str) -> str:
    """'pdf', 'image' or '' from the file's content, so wrong or missing extensions do not matter."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return ""
    if head.startswith(b"%PDF"):
        return "pdf"
    try:
        from PIL import Image
        with Image.open(path) as im:
            im.verify()
        return "image"
    except Exception:
        return ""


def import_files(paths: list[str]) -> list[tuple[str, str]]:
    """Returns [(display_name, stored_path)]. Raises ImportError_ saying why if nothing could be read."""
    res: list[tuple[str, str]] = []
    problems: list[str] = []
    stamp = time.strftime("%Y%m%d%H%M%S")
    for n, p in enumerate(paths):
        p = p.strip().strip('"')
        if not os.path.isfile(p):
            problems.append(f"File not found or not accessible:\n{p}")
            continue
        kind = _sniff(p)
        if not kind:
            problems.append(f"Not a readable image or PDF:\n{p}")
            continue
        name = os.path.basename(p)
        copy = originals_dir() / f"{stamp}_{n}_{name}"
        try:
            shutil.copyfile(p, copy)
        except OSError as e:
            problems.append(f"Could not copy {p}: {e}")
            continue
        if kind == "pdf":
            res.extend(_expand_pdf(copy, name))
        else:
            res.append((name, str(copy)))
    if not res and problems:
        raise ImportError_("\n\n".join(problems[:3]))
    return res


def render_pdf_pages(path: str, dpi: int = 200, max_pages: int = MAX_PDF_PAGES):
    """PDF -> list of PIL images (for printing a stored PDF)."""
    import fitz
    from PIL import Image
    out = []
    with fitz.open(path) as doc:
        for i in range(min(len(doc), max_pages)):
            pix = doc[i].get_pixmap(dpi=dpi, alpha=False)
            out.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    return out
