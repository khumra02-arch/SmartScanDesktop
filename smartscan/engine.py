"""Smart Scan image engine (OpenCV). Pure local processing; never modifies the input file."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageOps

MODE_AUTO, MODE_ORIGINAL, MODE_BW, MODE_SAVER, MODE_MAGIC, MODE_GRAY = 0, 1, 2, 3, 4, 5
MODE_NAMES = {MODE_AUTO: "Auto", MODE_ORIGINAL: "Original", MODE_BW: "Smart Black & White", MODE_SAVER: "Toner Saver",
              MODE_MAGIC: "Magic Color", MODE_GRAY: "Grayscale"}
MAX_SIDE = 2480  # working resolution cap (A4 long edge at ~212 dpi)


@dataclass
class Result:
    image: np.ndarray  # uint8; 2-D (values 0/255) for B&W modes, BGR for Original
    mode: int          # mode actually applied (never AUTO)
    recommended: int
    found_page: bool

    @property
    def is_bilevel(self) -> bool:
        return self.image.ndim == 2 and self.mode in (MODE_BW, MODE_SAVER)


def load_image(path: str, rotate: int = 0, max_side: int = MAX_SIDE) -> np.ndarray:
    """Decode with Pillow (EXIF orientation, unicode paths, webp/tiff) -> BGR uint8."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            bg.alpha_composite(im)
            im = bg
        im = im.convert("RGB")
        if max(im.size) > max_side:
            s = max_side / max(im.size)
            im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
        arr = np.asarray(im)[:, :, ::-1].copy()
    return rotate_image(arr, rotate)


def rotate_image(img: np.ndarray, deg: int) -> np.ndarray:
    deg %= 360
    if deg == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def _order_quad(pts) -> np.ndarray:
    pts = np.array(pts, dtype=np.float32).reshape(4, 2)
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], np.float32)


def _odd(v: float, lo: int) -> int:
    k = max(int(v + 0.5), lo)
    return k + 1 if k % 2 == 0 else k


def _quad_of(hull: np.ndarray) -> np.ndarray:
    ap = cv2.approxPolyDP(hull, 0.02 * cv2.arcLength(hull, True), True)
    if len(ap) == 4:
        return ap[:, 0, :].astype(np.float32)
    return cv2.boxPoints(cv2.minAreaRect(hull)).astype(np.float32)


def _paper_score(g: np.ndarray, q: np.ndarray, hull_area: float) -> float:
    """How much a candidate looks like ONE sheet of paper (higher is better, < 0 = not a page).
    Rectangular hull, brighter than its surroundings, uniform inside, not glued to the frame border."""
    H, W = g.shape
    qa = cv2.contourArea(q)
    a = qa / float(W * H)
    if a < 0.10 or a > 0.92:
        return -1.0
    r = min(1.0, hull_area / max(qa, 1.0))
    m = 0.012 * max(W, H)
    touch = sum(1 for x, y in q if x < m or y < m or x > W - m or y > H - m)
    inner = np.zeros(g.shape, np.uint8)
    cv2.fillConvexPoly(inner, q.astype(np.int32), 255)
    k = _odd(0.04 * max(W, H), 5)
    er = cv2.erode(inner, np.ones((k, k), np.uint8))
    ring = cv2.dilate(inner, np.ones((2 * k + 1, 2 * k + 1), np.uint8)) - inner
    if not er.any() or not ring.any():
        return -1.0
    mi, mo = float(g[er > 0].mean()), float(g[ring > 0].mean())
    c = float(np.clip((mi - mo) / 70.0, -0.5, 1.0))
    dark = float((g[er > 0] < mi * 0.55).mean())
    return (r ** 4) * (0.4 + c) * (a ** 0.4) * (1 - 0.12 * touch) * (1 - 1.5 * dark)


def detect_document_scored(img: np.ndarray, work: int = 640):
    """(ordered quad in full-resolution coordinates, confidence) or (None, -1).
    Candidates come from several brightness masks and each is judged as a whole, so a pad, desk, clothes or a
    second sheet underneath loses against the front page."""
    h0, w0 = img.shape[:2]
    sc = min(1.0, work / float(max(h0, w0)))
    sm = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA) if sc < 1 else img
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY) if sm.ndim == 3 else sm
    H, W = g.shape
    f = max(H, W) / 900.0
    gb = cv2.GaussianBlur(g, (_odd(7 * f, 3), _odd(7 * f, 3)), 0)
    masks = []
    t1, m1 = cv2.threshold(gb, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    masks.append(m1)
    up = gb[gb > t1]
    if up.size > 0.08 * W * H:  # second Otsu inside the bright class: white sheet vs light table
        t2, _ = cv2.threshold(up.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        masks.append((gb > t2).astype(np.uint8) * 255)
    kk = _odd(0.25 * max(H, W), 31)
    bg = cv2.GaussianBlur(gb, (kk, kk), 0)
    masks.append(((gb.astype(np.int16) - bg.astype(np.int16)) > 8).astype(np.uint8) * 255)
    best_s, best_q = -1.0, None
    k = _odd(11 * f, 5)
    ker = cv2.getStructuringElement(cv2.MORPH_RECT, (k, k))
    for m in masks:
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, ker)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, ker)
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for ct in sorted(cs, key=cv2.contourArea, reverse=True)[:6]:
            hull = cv2.convexHull(ct)
            if cv2.contourArea(hull) < 0.10 * W * H:
                continue
            q = _quad_of(hull)
            s = _paper_score(gb, q, cv2.contourArea(hull))
            if s > best_s:
                best_s, best_q = s, q
    if best_q is None or best_s <= 0:
        return None, -1.0
    q = _order_quad(best_q / sc)
    c = q.mean(axis=0)
    q = c + (q - c) * 1.015  # grow 1.5 % so edge letters and lines are never clipped
    q[:, 0] = np.clip(q[:, 0], 0, w0 - 1)
    q[:, 1] = np.clip(q[:, 1], 0, h0 - 1)
    return q.astype(np.float32), best_s


def detect_document(img: np.ndarray):
    """Ordered quad (tl, tr, br, bl) in full-resolution coordinates, or None."""
    q, _ = detect_document_scored(img)
    return q


def warp_quad(img: np.ndarray, q: np.ndarray) -> np.ndarray:
    tl, tr, br, bl = q
    W = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    H = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    if W < 50 or H < 50:
        return img.copy()
    dst = np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], np.float32)
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(q, dst), (W, H),
                               flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def deskew(img: np.ndarray) -> np.ndarray:
    """Fine rotation (|angle| <= 10 deg) from the horizontal ink projection (coarse, then fine search)."""
    g = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    bw = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 21, 12)
    cache: dict[float, float] = {}

    def score(a: float) -> float:
        if a not in cache:
            M = cv2.getRotationMatrix2D((bw.shape[1] / 2, bw.shape[0] / 2), a, 1)
            r = cv2.warpAffine(bw, M, (bw.shape[1], bw.shape[0]))
            cache[a] = float(np.var(r.sum(axis=1).astype(np.float64)))
        return cache[a]

    best = max((float(a) for a in np.arange(-10, 10.01, 1.0)), key=score)
    best = max((best + d for d in np.arange(-0.75, 0.76, 0.25)), key=score)
    if abs(best) < 0.4:
        return img
    M = cv2.getRotationMatrix2D((img.shape[1] / 2, img.shape[0] / 2), best, 1)
    return cv2.warpAffine(img, M, (img.shape[1], img.shape[0]), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def flatten(img: np.ndarray) -> np.ndarray:
    """Shadow and background removal: divide each channel by its estimated paper illumination.
    The illumination is smooth, so it is estimated on a quarter-size copy (about 10x faster, same result)."""
    sc = 0.25 if max(img.shape[:2]) > 1200 else 1.0
    small = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA) if sc < 1 else img
    k = max(9, (min(small.shape[:2]) // 30) | 1)
    if k % 2 == 0:
        k += 1
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    out = []
    for c, sc_ch in zip(cv2.split(img), cv2.split(small)):
        bg = cv2.morphologyEx(sc_ch, cv2.MORPH_CLOSE, ker)
        bg = cv2.medianBlur(bg, k)
        bg = cv2.GaussianBlur(bg, (0, 0), k / 2)
        if sc < 1:
            bg = cv2.resize(bg, (c.shape[1], c.shape[0]), interpolation=cv2.INTER_LINEAR)
        out.append(cv2.divide(c, bg, scale=255))
    return cv2.merge(out)


def sharpen(img: np.ndarray, amt: float) -> np.ndarray:
    bl = cv2.GaussianBlur(img, (0, 0), 1.2)
    return cv2.addWeighted(img, 1 + amt, bl, -amt, 0)


def to_bw(flat: np.ndarray, mode: int) -> np.ndarray:
    """Clean black & white (uint8 0/255). min-channel keeps coloured stamps and ink dark."""
    mn = cv2.GaussianBlur(np.min(flat, axis=2), (3, 3), 0)
    bs = max(31, (min(mn.shape) // 20) | 1)
    if bs % 2 == 0:
        bs += 1
    C = 8 if mode == MODE_BW else 20
    bw = cv2.adaptiveThreshold(mn, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, bs, C)
    bw[mn < 105] = 0
    bw[mn > 215] = 255
    # Remove noise specks only: tiny AND not truly dark. Real dots, diacritics and strokes are dark.
    inv = 255 - bw
    n, lab, st, _ = cv2.connectedComponentsWithStats(inv, connectivity=8)
    minv = np.full(n, 255, np.uint8)
    np.minimum.at(minv, lab.ravel(), mn.ravel())
    area = st[:, cv2.CC_STAT_AREA]
    small, dark = (6, 165) if mode == MODE_SAVER else (3, 185)
    drop = (area < small) | ((area < 40) & (minv > dark))
    keep = (~drop).astype(np.uint8) * 255
    keep[0] = 0
    return (255 - keep[lab]).astype(np.uint8)


def magic_color(flat: np.ndarray) -> np.ndarray:
    """CamScanner-like clean colour: white paper, rich ink. Input is the flattened (shadow-free) page."""
    g = cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(g, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    lo = float(np.percentile(small, 1.5))
    lo = min(lo, 90.0)
    lut = np.clip((np.arange(256) - lo) * 255.0 / max(1.0, 232.0 - lo), 0, 255)
    lut = 255.0 * (lut / 255.0) ** 1.15  # slightly deeper ink
    return sharpen(cv2.LUT(flat, lut.astype(np.uint8)), 0.6)


def clean_edge_noise(bw: np.ndarray, band: float = 0.12, block: int = 16, dens: float = 0.22) -> np.ndarray:
    """Black & white only: wipe dense speckle left along the page edges (table, shadow, torn edge).
    A side is cleaned only when its edge band holds many tiny specks (clean margins hold < 50)."""
    H, W = bw.shape
    bh, bwid = max(1, int(band * H)), max(1, int(band * W))
    n, lab, st, _ = cv2.connectedComponentsWithStats((bw == 0).astype(np.uint8), connectivity=8)
    tiny = st[:, cv2.CC_STAT_AREA] < 60
    tiny[0] = False

    def specks(sl) -> int:
        ids = np.unique(lab[sl])
        return int(tiny[ids].sum())

    mask = np.zeros(bw.shape, bool)
    if specks((slice(0, bh), slice(None))) > 150: mask[:bh, :] = True
    if specks((slice(-bh, None), slice(None))) > 150: mask[-bh:, :] = True
    if specks((slice(None), slice(0, bwid))) > 150: mask[:, :bwid] = True
    if specks((slice(None), slice(-bwid, None))) > 150: mask[:, -bwid:] = True
    if not mask.any():
        return bw
    d = cv2.blur((bw == 0).astype(np.float32), (block, block))
    noisy = cv2.dilate(((d > dens) & mask).astype(np.uint8), np.ones((block, block), np.uint8)) > 0
    out = bw.copy()
    out[noisy & mask] = 255
    n, lab, st, _ = cv2.connectedComponentsWithStats((out == 0).astype(np.uint8), connectivity=8)
    small = st[:, cv2.CC_STAT_AREA] < 40
    small[0] = False
    out[small[lab] & mask] = 255
    return out


def paper_mask(doc: np.ndarray) -> np.ndarray | None:
    """Bool mask (full size) of the paper, slightly shrunk. None when the paper cannot be told apart
    from its surroundings (then nothing is cleaned). Used to whiten the dark table around the page."""
    h, w = doc.shape[:2]
    s = 500.0 / max(h, w)
    sm = cv2.resize(doc, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else doc.copy()
    g = cv2.GaussianBlur(cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY), (9, 9), 0)
    # paper is the large bright region: ink is thin, so a heavy close removes it
    # paper level = bright percentile; surroundings are clearly darker than a shadowed paper (< 45% of it)
    level = float(np.percentile(g, 90))
    if level < 80:
        return None
    _, th = cv2.threshold(g, 0.45 * level, 255, cv2.THRESH_BINARY)
    if np.count_nonzero(th == 0) < 0.02 * th.size:  # no real dark surroundings: nothing to clean
        return None
    pad = 12  # dark margin so the paper may touch the picture edge; also stops the close from bridging the edge strip
    th = cv2.copyMakeBorder(th, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
    cs, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea)
    filled = np.zeros(th.shape, np.uint8)
    cv2.drawContours(filled, [cv2.convexHull(c)], -1, 255, -1)
    filled = filled[pad:-pad, pad:-pad]
    frac = float(np.count_nonzero(filled)) / filled.size
    if frac < 0.4 or frac > 0.995:
        return None
    k = max(3, int(0.012 * max(filled.shape)) | 1)
    filled = cv2.erode(filled, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    return cv2.resize(filled, (w, h), interpolation=cv2.INTER_NEAREST) > 0


def recommend_mode(doc: np.ndarray) -> int:
    """Original for colourful content, Toner Saver for dark/dense pages, otherwise Smart B&W."""
    s = 640.0 / max(doc.shape[:2])
    small = cv2.resize(doc, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else doc
    flat = flatten(small)
    hsv = cv2.cvtColor(flat, cv2.COLOR_BGR2HSV)
    colour_frac = float(np.mean((hsv[..., 1] > 70) & (hsv[..., 2] > 60)))
    dark_frac = float(np.mean(np.min(flat, axis=2) < 110))
    if colour_frac > 0.25:
        return MODE_MAGIC
    if dark_frac > 0.12:
        return MODE_SAVER
    return MODE_BW


def process_array(img: np.ndarray, mode: int = MODE_AUTO, crop: bool = True) -> Result:
    q = detect_document(img) if crop else None
    doc = warp_quad(img, q) if q is not None else img
    doc = deskew(doc)
    rec = recommend_mode(doc)
    use = rec if mode == MODE_AUTO else mode
    if use not in (MODE_ORIGINAL, MODE_BW, MODE_SAVER, MODE_MAGIC, MODE_GRAY):
        use = MODE_BW
    if use == MODE_ORIGINAL:
        out = sharpen(doc, 0.3)
    else:
        flat = flatten(doc)
        if use == MODE_MAGIC:
            out = magic_color(flat)
        elif use == MODE_GRAY:
            out = cv2.cvtColor(magic_color(flat), cv2.COLOR_BGR2GRAY)
        else:
            out = to_bw(sharpen(flat, 0.5), use)
    pm = paper_mask(doc)
    if pm is not None:
        out[~pm] = 255
    if use in (MODE_BW, MODE_SAVER):
        out = clean_edge_noise(out)
        # the crop is grown by 1.5 %, so the outermost sliver is only table / paper edge: never content
        e = max(3, int(0.012 * max(out.shape[:2])))
        out[:e, :] = 255
        out[-e:, :] = 255
        out[:, :e] = 255
        out[:, -e:] = 255
    return Result(out, use, rec, q is not None)


def process_file(path: str, mode: int = MODE_AUTO, crop: bool = True, rotate: int = 0) -> Result:
    return process_array(load_image(path, rotate), mode, crop)


def to_pil(img: np.ndarray) -> Image.Image:
    if img.ndim == 2:
        return Image.fromarray(img)
    return Image.fromarray(img[:, :, ::-1])


def thumbnail(img: np.ndarray, max_side: int) -> Image.Image:
    im = to_pil(img)
    im.thumbnail((max_side, max_side), Image.LANCZOS)
    return im
