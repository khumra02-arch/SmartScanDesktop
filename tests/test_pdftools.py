import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image
from pypdf import PdfReader
from smartscan import pdftools as T


def _pdf(path, n, w=300):
    ims = [Image.new("RGB", (w, 400), (255 - 20 * i, 255, 255)) for i in range(n)]
    ims[0].save(path, "PDF", save_all=True, append_images=ims[1:])


def test_merge_split_protect_unlock_export():
    d = tempfile.mkdtemp()
    a, b = os.path.join(d, "a.pdf"), os.path.join(d, "b.pdf")
    _pdf(a, 2); _pdf(b, 3)
    m = os.path.join(d, "m.pdf")
    assert T.merge_pdfs([a, b], m) == 5 and len(PdfReader(m).pages) == 5
    e = os.path.join(d, "e.pdf")
    assert T.extract_pages(m, "1,4-5", e) == 3
    p = os.path.join(d, "p.pdf")
    T.protect_pdf(m, "s3cret", p)
    r = PdfReader(p)
    assert r.is_encrypted
    try:
        T.merge_pdfs([p, a], os.path.join(d, "x.pdf")); assert False
    except T.PdfToolError as ex:
        assert "password" in str(ex)
    try:
        T.unlock_pdf(p, "wrong", os.path.join(d, "u.pdf")); assert False
    except T.PdfToolError as ex:
        assert "not correct" in str(ex)
    u = os.path.join(d, "u.pdf")
    assert T.unlock_pdf(p, "s3cret", u) == 5 and not PdfReader(u).is_encrypted
    assert not os.path.exists(u + ".part")
    imgs = [Image.new("RGB", (50, 60), "white")] * 2
    out = T.export_images(imgs, os.path.join(d, "img"), "My: Scan", "png")
    assert [os.path.basename(x) for x in out] == ["My_ Scan_01.png", "My_ Scan_02.png"]
    assert T.parse_ranges("1-3,9", 5) is None and T.parse_ranges("2,4", 5) == [[1], [3]]


if __name__ == "__main__":
    test_merge_split_protect_unlock_export(); print("PASS pdftools")
