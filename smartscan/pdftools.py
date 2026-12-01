"""PDF utilities that run fully offline (pypdf): merge, split, password protect / unlock, export pages as pictures."""
from __future__ import annotations

import os
from pathlib import Path

from pypdf import PdfReader, PdfWriter


class PdfToolError(Exception):
    """Message is safe to show to the user."""


def _open(path: str, password: str | None = None) -> PdfReader:
    try:
        r = PdfReader(path)
    except Exception as e:
        raise PdfToolError(f"{Path(path).name} is not a readable PDF.") from e
    if r.is_encrypted:
        if not password or r.decrypt(password) == 0:
            raise PdfToolError(f"{Path(path).name} is password protected." if not password
                               else "That password is not correct.")
    return r


def _save(writer: PdfWriter, out: str) -> None:
    tmp = out + ".part"
    with open(tmp, "wb") as fh:
        writer.write(fh)
    os.replace(tmp, out)  # never leaves a half-written file under the final name


def merge_pdfs(paths: list[str], out: str) -> int:
    """Combines the files in order into `out`. Returns the page count."""
    if len(paths) < 2:
        raise PdfToolError("Choose at least two PDF files to merge.")
    w = PdfWriter()
    for p in paths:
        w.append(_open(p))
    _save(w, out)
    return len(w.pages)


def parse_ranges(text: str, count: int) -> list[list[int]] | None:
    """'1-3,5' -> [[0,1,2],[4]] (zero based). None when the text is invalid or out of range."""
    groups: list[list[int]] = []
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        try:
            a, _, b = part.partition("-")
            lo = int(a)
            hi = int(b) if b else lo
        except ValueError:
            return None
        if lo < 1 or hi < lo or hi > count:
            return None
        groups.append(list(range(lo - 1, hi)))
    return groups or None


def extract_pages(path: str, ranges: str, out: str) -> int:
    r = _open(path)
    groups = parse_ranges(ranges, len(r.pages))
    if not groups:
        raise PdfToolError(f"Enter pages like 1-3,5 (this file has {len(r.pages)} pages).")
    w = PdfWriter()
    for i in dict.fromkeys(i for g in groups for i in g):
        w.add_page(r.pages[i])
    _save(w, out)
    return len(w.pages)


def protect_pdf(path: str, password: str, out: str) -> int:
    """AES-256 encrypted copy: needs the password to open. The original is untouched."""
    if len(password) < 4:
        raise PdfToolError("Use a password of at least 4 characters.")
    r = _open(path)
    w = PdfWriter(clone_from=r)
    w.encrypt(user_password=password, owner_password=password + "#owner", algorithm="AES-256")
    _save(w, out)
    return len(r.pages)


def unlock_pdf(path: str, password: str, out: str) -> int:
    r = _open(path, password)
    w = PdfWriter(clone_from=r)
    _save(w, out)
    return len(r.pages)


def export_images(images, out_dir: str, base: str, fmt: str = "jpg", quality: int = 92) -> list[str]:
    """Saves PIL images as base_01.jpg / .png. Returns the written paths."""
    fmt = fmt.lower().lstrip(".")
    if fmt not in ("jpg", "png"):
        raise PdfToolError("Choose JPG or PNG.")
    os.makedirs(out_dir, exist_ok=True)
    safe = "".join(c if c not in '\\/:*?"<>|' else "_" for c in base).strip() or "Scan"
    paths = []
    for i, im in enumerate(images, 1):
        p = os.path.join(out_dir, f"{safe}_{i:02d}.{fmt}")
        if fmt == "jpg":
            im.convert("RGB").save(p, "JPEG", quality=quality, optimize=True, dpi=(200, 200))
        else:
            im.save(p, "PNG", optimize=True, dpi=(200, 200))
        paths.append(p)
    return paths
