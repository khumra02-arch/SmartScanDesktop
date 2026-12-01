"""Windows printing through the native spooler (pywin32). Works with any installed printer:
USB, Wi-Fi and network printers all appear as Windows printers."""
from __future__ import annotations

import sys

from PIL import Image

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    import win32con
    import win32gui
    import win32print
    import win32ui
    from PIL import ImageWin

DMPAPER = {"A4": 9, "A3": 8, "A5": 11, "Letter": 1}
HORZRES, VERTRES, LOGPIXELSX, LOGPIXELSY, PHYSICALWIDTH, PHYSICALHEIGHT, PHYSICALOFFSETX, PHYSICALOFFSETY = (
    8, 10, 88, 90, 110, 111, 112, 113)
DC_DUPLEX, DC_COLORDEVICE = 7, 32


def fit_rect(img_w: int, img_h: int, area_w: float, area_h: float, margin: float) -> tuple[int, int, int, int]:
    """Largest rectangle with the image's aspect ratio inside the area minus margins, centred."""
    bw, bh = max(1.0, area_w - 2 * margin), max(1.0, area_h - 2 * margin)
    s = min(bw / img_w, bh / img_h)
    w, h = img_w * s, img_h * s
    x, y = (area_w - w) / 2, (area_h - h) / 2
    return int(x), int(y), int(x + w), int(y + h)


def list_printers() -> tuple[list[str], str | None]:
    if not IS_WINDOWS:
        return [], None
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    names = sorted({p[2] for p in win32print.EnumPrinters(flags, None, 1)})
    try:
        default = win32print.GetDefaultPrinter()
    except Exception:
        default = None
    return names, default if default in names else (names[0] if names else None)


def printer_caps(name: str) -> dict:
    """What the selected printer reports: duplex and colour support."""
    caps = {"duplex": False, "color": True}
    if not IS_WINDOWS:
        return caps
    try:
        port = win32print.GetPrinter(win32print.OpenPrinter(name), 2)["pPortName"]
        caps["duplex"] = bool(win32print.DeviceCapabilities(name, port, DC_DUPLEX))
        caps["color"] = bool(win32print.DeviceCapabilities(name, port, DC_COLORDEVICE))
    except Exception:
        pass
    return caps


def print_images(printer: str, images: list[Image.Image], job_name: str, *, paper: str = "A4",
                 landscape: bool = False, duplex: int = 0, mono: bool = True, copies: int = 1,
                 margin_mm: float = 5, fit: bool = True) -> None:
    """duplex: 0 single-sided, 1 long edge, 2 short edge. Copies are printed as repeated collated sets."""
    if not IS_WINDOWS:
        raise RuntimeError("Printing is only available on Windows.")
    handle = win32print.OpenPrinter(printer)
    try:
        info = win32print.GetPrinter(handle, 2)
        dm = info["pDevMode"]
        if dm is None:
            dm = win32print.DocumentProperties(0, handle, printer, None, None, 0)
        dm.Orientation = 2 if landscape else 1
        fields = win32con.DM_ORIENTATION | win32con.DM_COPIES | win32con.DM_DUPLEX | win32con.DM_COLOR
        dm.Copies = 1
        dm.Duplex = {0: 1, 1: 2, 2: 3}.get(duplex, 1)
        dm.Color = 1 if mono else 2
        if paper in DMPAPER:
            dm.PaperSize = DMPAPER[paper]
            fields |= win32con.DM_PAPERSIZE
        dm.Fields = (dm.Fields or 0) | fields
    finally:
        win32print.ClosePrinter(handle)

    hdc_handle = win32gui.CreateDC("WINSPOOL", printer, dm)
    dc = win32ui.CreateDCFromHandle(hdc_handle)
    try:
        dc.StartDoc(job_name)
        px_x, px_y = dc.GetDeviceCaps(LOGPIXELSX), dc.GetDeviceCaps(LOGPIXELSY)
        area_w, area_h = dc.GetDeviceCaps(HORZRES), dc.GetDeviceCaps(VERTRES)
        margin = margin_mm / 25.4 * px_x
        for _ in range(max(1, copies)):
            for im in images:
                dc.StartPage()
                if fit:
                    x0, y0, x1, y1 = fit_rect(im.width, im.height, area_w, area_h, margin)
                else:  # actual size: images are processed at ~200 dpi
                    w, h = int(im.width * px_x / 200), int(im.height * px_y / 200)
                    x0, y0, x1, y1 = int(margin), int(margin), int(margin) + w, int(margin) + h
                tw, th = max(1, x1 - x0), max(1, y1 - y0)
                src = im.convert("L" if mono or im.mode in ("1", "L") else "RGB")
                if (tw, th) != src.size:
                    src = src.resize((tw, th), Image.LANCZOS if tw < src.width else Image.BICUBIC)
                ImageWin.Dib(src).draw(dc.GetHandleOutput(), (x0, y0, x1, y1))
                dc.EndPage()
        dc.EndDoc()
    except Exception:
        try:
            dc.AbortDoc()
        except Exception:
            pass
        raise
    finally:
        dc.DeleteDC()
