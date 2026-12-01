"""Run:  python -m pytest -q   (or: python tests/test_engine.py)"""
import os, sys, io, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cv2, numpy as np
from pypdf import PdfReader
from smartscan import engine as E
from smartscan.pdfgen import build_pdf

D = os.path.join(os.path.dirname(__file__), "data")
CLEAN = cv2.imread(os.path.join(D, "clean_page.png"), 0)
GT = CLEAN < 128
CASES = [("normal", .93), ("rot_shadow", .80), ("poor", .85), ("light", .93), ("tight", .90)]


def _ink_crop(g, thr=128):
    ys, xs = np.where(g < thr)
    return g[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def recall(res):
    """Share of the true ink found in the result. Both pages are first cut to their ink bounding box, so the
    metric does not depend on how much margin the crop keeps (the detector grows the page by 1.5 %)."""
    g = res.image if res.image.ndim == 2 else cv2.cvtColor(res.image, cv2.COLOR_BGR2GRAY)
    gt = _ink_crop(CLEAN)
    g = cv2.resize(_ink_crop(g), (gt.shape[1], gt.shape[0]), interpolation=cv2.INTER_AREA)
    od = cv2.dilate((g < 128).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    return float(((gt < 128) & od).sum() / (gt < 128).sum())


def test_ink_preserved_and_page_found():
    for name, lim in CASES:
        for mode in (E.MODE_BW, E.MODE_SAVER):
            r = E.process_file(os.path.join(D, f"photo_{name}.jpg"), mode)
            assert r.found_page, name
            assert r.mode == mode and r.is_bilevel
            assert recall(r) >= lim - (0.05 if mode == E.MODE_SAVER else 0), (name, mode, recall(r))


def test_original_mode_keeps_colour_and_never_touches_input():
    p = os.path.join(D, "photo_normal.jpg")
    before = open(p, "rb").read()
    r = E.process_file(p, E.MODE_ORIGINAL)
    assert r.image.ndim == 3 and r.mode == E.MODE_ORIGINAL
    assert open(p, "rb").read() == before


def test_auto_recommends_a_valid_mode_and_rotation_changes_shape():
    p = os.path.join(D, "photo_normal.jpg")
    r = E.process_file(p, E.MODE_AUTO)
    assert r.recommended in (1, 2, 3) and r.mode == r.recommended
    a = E.load_image(p, 0); b = E.load_image(p, 90)
    assert a.shape[:2] == b.shape[:2][::-1]


def test_saver_uses_no_more_ink_than_bw():
    p = os.path.join(D, "photo_rot_shadow.jpg")
    b = E.process_file(p, E.MODE_BW).image; c = E.process_file(p, E.MODE_SAVER).image
    assert (c < 128).sum() <= (b < 128).sum()


def test_pdf_a4_multi_page_order_and_orientation():
    rs = [E.process_file(os.path.join(D, "photo_normal.jpg"), E.MODE_BW),
          E.process_file(os.path.join(D, "photo_light.jpg"), E.MODE_ORIGINAL)]
    wide = E.Result(np.full((300, 600), 255, np.uint8), E.MODE_BW, E.MODE_BW, False)
    pdf = build_pdf(rs + [wide], 210, 297, 5, 85)
    rd = PdfReader(io.BytesIO(pdf))
    assert len(rd.pages) == 3
    sizes = [(round(float(p.mediabox.width)), round(float(p.mediabox.height))) for p in rd.pages]
    assert sizes[0] == (595, 842) and sizes[2] == (842, 595), sizes
    img0 = rd.pages[0].images[0].image
    assert img0.mode in ("1", "L")           # bilevel page stays 1-bit
    assert rd.pages[1].images[0].image.mode == "RGB"
    assert pdf.startswith(b"%PDF")


def test_dark_surroundings_are_whitened():
    """Paper partly framed by a dark textured table, no page detection: the border must come out white."""
    im = cv2.imread(os.path.join(D, "clean_page.png"))
    h, w = im.shape[:2]
    rng = np.random.default_rng(1)
    canvas = np.clip(np.full((h + 120, w + 120, 3), 40) + rng.normal(0, 18, (h + 120, w + 120, 3)), 0, 255).astype(np.uint8)
    canvas[60:60 + h, 60:60 + w] = im
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "ss_dark_border.jpg")
    cv2.imwrite(path, canvas[20:, 25:-5])
    r = E.process_file(path, E.MODE_BW, crop=False)
    H, W = r.image.shape
    m = int(0.03 * min(H, W))
    band = np.ones(r.image.shape, bool)
    band[m:-m, m:-m] = False
    assert np.mean(r.image[band] == 0) < 0.01


def test_unreadable_input_raises():
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
        f.write(b"not an image")
    try:
        E.process_file(f.name)
        assert False
    except Exception:
        pass
    finally:
        os.unlink(f.name)


def test_two_overlapping_sheets_pick_one_and_floor_is_not_a_page():
    bg = np.full((900, 700, 3), 70, np.uint8)
    rng = np.random.default_rng(1)
    bg = np.clip(bg + rng.normal(0, 6, bg.shape), 0, 255).astype(np.uint8)
    cv2.rectangle(bg, (60, 90), (430, 700), (225, 225, 225), -1)     # back sheet
    cv2.rectangle(bg, (210, 160), (640, 840), (245, 245, 245), -1)   # front sheet, overlaps the back one
    for y in range(200, 800, 40):
        cv2.line(bg, (240, y), (600, y), (60, 60, 60), 3)
    q, conf = E.detect_document_scored(bg)
    assert q is not None and conf > 0.4
    xs, ys = q[:, 0], q[:, 1]
    assert xs.min() > 150 and ys.min() > 110, (xs.min(), ys.min())    # not the union of both sheets
    floor = np.clip(np.full((900, 700, 3), 110, np.uint8) + rng.normal(0, 12, (900, 700, 3)), 0, 255).astype(np.uint8)
    q2, c2 = E.detect_document_scored(floor)
    assert q2 is None or c2 < 0.45


if __name__ == "__main__":
    import time
    for name in [k for k in dir() if k.startswith("test_")]:
        t = time.time(); globals()[name](); print("PASS", name, f"{time.time()-t:.1f}s")
