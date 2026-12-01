"""Pure-Pillow drawing of the 3D look: raised cards, glossy buttons, icon bubbles. No Tk here, so it can be tested
and previewed anywhere. Everything is drawn 2x larger and scaled down for smooth edges."""
from __future__ import annotations

import os
import sys
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

SS = 2  # supersampling factor

LIGHT = dict(
    name="light", bg="#E9EEF4", surface="#FFFFFF", surface2="#F3F6FA", text="#0F172A", muted="#5B6B7F",
    line="#D5DDE7", accent="#0D9488", accent_hi="#2DD4BF", accent_lo="#0B6F66", danger="#DC2626",
    side_top="#12394A", side_bot="#0A1F2B", side_text="#E6F4F1", side_muted="#8FB3B8", shadow=(15, 40, 70),
    sel="#CCFBF1",
)
DARK = dict(
    name="dark", bg="#0C1319", surface="#17222C", surface2="#1E2B37", text="#E8EEF4", muted="#93A4B5",
    line="#2B3A48", accent="#14B8A6", accent_hi="#5EEAD4", accent_lo="#0F766E", danger="#F87171",
    side_top="#0F2B38", side_bot="#071720", side_text="#E6F4F1", side_muted="#7FA3A8", shadow=(0, 0, 0),
    sel="#134E4A",
)


def rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a, b, t: float):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


@lru_cache(maxsize=64)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    names = (["segoeuib.ttf", "arialbd.ttf"] if bold else ["segoeui.ttf", "arial.ttf"])
    names += ["DejaVuSans-Bold.ttf"] if bold else ["DejaVuSans.ttf"]
    folders = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"), "/usr/share/fonts/truetype/dejavu", ""]
    for n in names:
        for d in folders:
            try:
                return ImageFont.truetype(os.path.join(d, n) if d else n, size * SS)
            except OSError:
                continue
    return ImageFont.load_default()


def _vgrad(w: int, h: int, top, bot) -> Image.Image:
    col = Image.new("RGB", (1, h))
    px = col.load()
    for y in range(h):
        px[0, y] = mix(top, bot, y / max(1, h - 1))
    return col.resize((w, h))


def _rr_mask(w: int, h: int, r: int) -> Image.Image:
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), r, fill=255)
    return m


def _down(im: Image.Image) -> Image.Image:
    return im.resize((im.width // SS, im.height // SS), Image.LANCZOS)


# ------------------------------------------------------------------ cards
@lru_cache(maxsize=128)
def card(w: int, h: int, r: int = 16, theme: str = "light", elev: int = 6, tint: str = "", pressed: bool = False) -> Image.Image:
    """RGBA image of a raised card. Size includes the shadow margin (`elev*3` on each side)."""
    t = LIGHT if theme == "light" else DARK
    pad = elev * 5
    W, H = (w + 2 * pad) * SS, (h + 2 * pad) * SS
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bw, bh = w * SS, h * SS
    off = (1 if pressed else elev) * SS
    # soft shadow (a wide faint one plus a tight darker one: looks lifted off the surface)
    for blur, dy, alpha in ((elev * 1.6, off * 0.9, 70 if theme == "light" else 120), (elev * 0.7, off * 0.35, 55 if theme == "light" else 110)):
        sh = Image.new("L", (W, H), 0)
        ImageDraw.Draw(sh).rounded_rectangle((pad * SS, pad * SS + dy, pad * SS + bw, pad * SS + dy + bh), r * SS, fill=alpha)
        sh = sh.filter(ImageFilter.GaussianBlur(blur * SS))
        layer = Image.new("RGBA", (W, H), t["shadow"] + (0,))
        layer.putalpha(sh)
        out = Image.alpha_composite(out, layer)
    base = rgb(tint or t["surface"])
    top = mix(base, (255, 255, 255), 0.35 if theme == "light" else 0.06)
    bot = mix(base, (0, 0, 0), 0.05 if theme == "light" else 0.18)
    body = _vgrad(bw, bh, top, bot) if not pressed else _vgrad(bw, bh, bot, top)
    mask = _rr_mask(bw, bh, r * SS)
    body_rgba = body.convert("RGBA")
    body_rgba.putalpha(mask)
    # bevel: bright rim on top, darker rim at bottom
    rim = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(rim)
    d.rounded_rectangle((0, 0, bw - 1, bh - 1), r * SS, outline=(255, 255, 255, 190 if theme == "light" else 40), width=SS)
    d.rounded_rectangle((0, SS, bw - 1, bh - 1), r * SS, outline=(0, 0, 0, 22 if theme == "light" else 90), width=SS)
    rim_mask = ImageChops.multiply(rim.split()[3], mask)
    rim.putalpha(rim_mask)
    out.alpha_composite(Image.alpha_composite(body_rgba, rim), (pad * SS, pad * SS))
    return _down(out)


def card_margin(elev: int = 6) -> int:
    return elev * 5


# ------------------------------------------------------------------ buttons
def _glow(t, kind):
    if kind == "primary":
        return rgb(t["accent_hi"]), rgb(t["accent"]), rgb(t["accent_lo"])
    if kind == "danger":
        d = rgb(t["danger"])
        return mix(d, (255, 255, 255), 0.25), d, mix(d, (0, 0, 0), 0.3)
    return None


@lru_cache(maxsize=256)
def button(text: str, w: int, h: int, theme: str = "light", kind: str = "secondary", state: str = "normal",
           icon: str = "", size: int = 13) -> Image.Image:
    """state: normal | hover | pressed | disabled"""
    t = LIGHT if theme == "light" else DARK
    elev = 3 if state != "pressed" else 1
    pad = 9
    W, H = (w + 2 * pad) * SS, (h + 2 * pad) * SS
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bw, bh = w * SS, h * SS
    r = min(14, h // 2) * SS
    dy = (1 if state == "pressed" else 3) * SS
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).rounded_rectangle((pad * SS, pad * SS + dy, pad * SS + bw, pad * SS + dy + bh), r, fill=90 if state != "disabled" else 25)
    sh = sh.filter(ImageFilter.GaussianBlur((elev + 1) * SS))
    layer = Image.new("RGBA", (W, H), t["shadow"] + (0,))
    layer.putalpha(sh)
    out = Image.alpha_composite(out, layer)

    g = _glow(t, kind)
    if g:
        hi, mid, lo = g
        if state == "hover":
            hi, mid = mix(hi, (255, 255, 255), 0.18), mix(mid, (255, 255, 255), 0.12)
        top, bot = (mix(mid, lo, 0.4), lo) if state == "pressed" else (hi, mid)
        txt = (255, 255, 255)
        rim_a = 120
    else:
        base = rgb(t["surface"])
        top = mix(base, (255, 255, 255), 0.4 if theme == "light" else 0.08)
        bot = mix(base, (0, 0, 0), 0.07 if theme == "light" else 0.25)
        if state == "hover":
            top, bot = mix(top, rgb(t["accent_hi"]), 0.10), mix(bot, rgb(t["accent_hi"]), 0.10)
        if state == "pressed":
            top, bot = bot, mix(bot, (0, 0, 0), 0.06)
        txt = rgb(t["text"])
        rim_a = 180 if theme == "light" else 40
    if state == "disabled":
        top, bot = mix(top, rgb(t["bg"]), 0.6), mix(bot, rgb(t["bg"]), 0.6)
        txt = rgb(t["muted"])
    body = _vgrad(bw, bh, top, bot).convert("RGBA")
    mask = _rr_mask(bw, bh, r)
    body.putalpha(mask)
    # glossy highlight on the upper half
    gloss = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gloss)
    gd.rounded_rectangle((2 * SS, SS, bw - 2 * SS, bh // 2), r, fill=(255, 255, 255, 46 if g else 30))
    gloss.putalpha(ImageChops.multiply(gloss.split()[3], mask))
    body = Image.alpha_composite(body, gloss)
    rim = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    ImageDraw.Draw(rim).rounded_rectangle((0, 0, bw - 1, bh - 1), r, outline=(255, 255, 255, rim_a), width=SS)
    rim.putalpha(ImageChops.multiply(rim.split()[3], mask))
    body = Image.alpha_composite(body, rim)
    out.alpha_composite(body, (pad * SS, pad * SS + (SS if state == "pressed" else 0)))

    d = ImageDraw.Draw(out)
    f = font(size, True)
    tw = d.textlength(text, font=f) if text else 0
    isz = 18 * SS if icon else 0
    gap = 8 * SS if (icon and text) else 0
    x0 = pad * SS + (bw - (isz + gap + tw)) / 2
    cy = pad * SS + bh / 2 + (SS if state == "pressed" else 0)
    if icon:
        ic = icon_image(icon, 18, txt)
        out.alpha_composite(ic.resize((isz, isz), Image.LANCZOS), (int(x0), int(cy - isz / 2)))
    if text:
        bbox = d.textbbox((0, 0), text, font=f)
        d.text((x0 + isz + gap, cy - (bbox[1] + bbox[3]) / 2), text, font=f, fill=txt + (255,))
    return _down(out)


BUTTON_PAD = 9


# ------------------------------------------------------------------ icons
def _ic(name: str, size: int, color) -> Image.Image:
    """White-style glyph, drawn on a 96 grid. Rounded caps, 7 px stroke."""
    S = 96
    im = Image.new("RGBA", (S * 2, S * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = tuple(color) + (255,)
    k = 2
    w = 7 * k

    def L(pts, width=w):
        pts = [(x * k, y * k) for x, y in pts]
        d.line(pts, fill=c, width=width, joint="curve")
        for p in (pts[0], pts[-1]):
            d.ellipse((p[0] - width / 2, p[1] - width / 2, p[0] + width / 2, p[1] + width / 2), fill=c)

    def R(x0, y0, x1, y1, r=8, fill=False, width=w):
        d.rounded_rectangle((x0 * k, y0 * k, x1 * k, y1 * k), r * k, outline=None if fill else c, fill=c if fill else None, width=width)

    def E(x0, y0, x1, y1, fill=False, width=w):
        d.ellipse((x0 * k, y0 * k, x1 * k, y1 * k), outline=None if fill else c, fill=c if fill else None, width=width)

    if name == "scan":
        for (ax, ay, bx, by, cx, cy) in [(14, 34, 14, 14, 34, 14), (62, 14, 82, 14, 82, 34), (82, 62, 82, 82, 62, 82), (34, 82, 14, 82, 14, 62)]:
            L([(ax, ay), (bx, by), (cx, cy)])
        L([(26, 48), (70, 48)])
    elif name == "image":
        R(12, 18, 84, 78, 10)
        E(56, 28, 70, 42, fill=True, width=0)
        L([(16, 70), (36, 48), (50, 62), (62, 52), (80, 70)], 6 * k)
    elif name == "pdf":
        L([(26, 12), (54, 12), (72, 30), (72, 84), (26, 84), (26, 12)])
        L([(54, 12), (54, 30), (72, 30)])
        L([(38, 52), (60, 52)], 6 * k)
        L([(38, 66), (60, 66)], 6 * k)
    elif name == "bw":
        E(14, 14, 82, 82)
        d.pieslice((14 * k, 14 * k, 82 * k, 82 * k), 90, 270, fill=c)
    elif name == "drop":
        d.polygon([(48 * k, 10 * k), (74 * k, 48 * k), (74 * k, 60 * k), (48 * k, 86 * k), (22 * k, 60 * k), (22 * k, 48 * k)], outline=c, width=w)
        L([(36, 60), (48, 72)])
    elif name == "print":
        R(24, 12, 72, 38, 6)
        R(10, 34, 86, 68, 10)
        R(24, 56, 72, 86, 6)
        E(68, 44, 76, 52, fill=True, width=0)
    elif name == "clock":
        E(12, 12, 84, 84)
        L([(48, 28), (48, 50), (64, 60)])
    elif name == "gear":
        import math
        cx = cy = 48
        pts = []
        for i in range(16):
            a0 = math.pi * 2 * i / 16
            rr = 38 if (i % 2 == 0) else 30
            pts += [(cx + rr * math.cos(a0 - 0.12), cy + rr * math.sin(a0 - 0.12)), (cx + rr * math.cos(a0 + 0.12), cy + rr * math.sin(a0 + 0.12))]
        d.polygon([(x * k, y * k) for x, y in pts], fill=c)
        E(34, 34, 62, 62, fill=True)
        d.ellipse((38 * k, 38 * k, 58 * k, 58 * k), fill=(0, 0, 0, 0))
    elif name == "merge":
        R(10, 14, 50, 58, 7)
        R(46, 38, 86, 84, 7)
        L([(30, 36), (66, 62)], 5 * k)
    elif name == "lock":
        R(18, 42, 78, 86, 10)
        L([(30, 42), (30, 28), (36, 16), (60, 16), (66, 28), (66, 42)])
        E(42, 56, 54, 68, fill=True, width=0)
    elif name == "export":
        L([(48, 60), (48, 12)])
        L([(30, 28), (48, 10), (66, 28)])
        L([(16, 54), (16, 84), (80, 84), (80, 54)])
    elif name == "plus":
        L([(48, 16), (48, 80)])
        L([(16, 48), (80, 48)])
    elif name == "home":
        L([(10, 46), (48, 14), (86, 46)])
        L([(20, 40), (20, 84), (76, 84), (76, 40)])
    elif name == "back":
        L([(60, 16), (28, 48), (60, 80)])
    elif name == "left":
        L([(62, 16), (30, 48), (62, 80)])
    elif name == "right":
        L([(34, 16), (66, 48), (34, 80)])
    elif name == "rotate":
        d.arc((14 * k, 14 * k, 82 * k, 82 * k), 300, 230, fill=c, width=w)
        L([(70, 8), (72, 24), (56, 24)])
    elif name == "trash":
        L([(14, 24), (82, 24)])
        L([(36, 24), (36, 12), (60, 12), (60, 24)])
        L([(22, 24), (28, 84), (68, 84), (74, 24)])
    elif name == "save":
        R(14, 14, 82, 82, 10)
        R(30, 14, 66, 38, 3)
        R(28, 54, 68, 82, 3)
    elif name == "tools":
        for y, x in ((24, 62), (48, 34), (72, 56)):
            L([(12, y), (84, y)], 5 * k)
            E(x - 9, y - 9, x + 9, y + 9, fill=True, width=0)
    elif name == "unlock":
        R(18, 42, 78, 86, 10)
        L([(30, 42), (30, 26), (40, 14), (62, 14), (72, 26)])
    elif name == "check":
        L([(18, 50), (40, 72), (80, 24)])
    elif name == "folder":
        L([(10, 26), (10, 80), (86, 80), (86, 34), (46, 34), (38, 22), (10, 22), (10, 26)])
    elif name == "sun":
        E(30, 30, 66, 66)
        import math
        for i in range(8):
            a = math.pi * i / 4
            L([(48 + 28 * math.cos(a), 48 + 28 * math.sin(a)), (48 + 40 * math.cos(a), 48 + 40 * math.sin(a))], 5 * k)
    else:
        E(20, 20, 76, 76)
    return im.resize((size * SS, size * SS), Image.LANCZOS)


@lru_cache(maxsize=256)
def icon_image(name: str, size: int, color: tuple = (255, 255, 255)) -> Image.Image:
    return _ic(name, size, color)


# ------------------------------------------------------------------ tiles & bubbles
@lru_cache(maxsize=128)
def bubble(icon: str, d: int, theme: str = "light", tone: str = "accent") -> Image.Image:
    """Glossy round icon button (the 3D 'gem' used on the home tiles)."""
    t = LIGHT if theme == "light" else DARK
    pad = 6
    W = (d + 2 * pad) * SS
    out = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    sh = Image.new("L", (W, W), 0)
    ImageDraw.Draw(sh).ellipse((pad * SS, pad * SS + 4 * SS, (pad + d) * SS, (pad + d) * SS + 4 * SS), fill=110)
    sh = sh.filter(ImageFilter.GaussianBlur(4 * SS))
    layer = Image.new("RGBA", (W, W), (10, 40, 50, 0))
    layer.putalpha(sh)
    out = Image.alpha_composite(out, layer)
    hi, mid, lo = rgb(t["accent_hi"]), rgb(t["accent"]), rgb(t["accent_lo"])
    if tone == "navy":
        hi, mid, lo = (96, 140, 190), (44, 88, 140), (22, 52, 92)
    elif tone == "amber":
        hi, mid, lo = (252, 211, 77), (245, 158, 11), (180, 83, 9)
    elif tone == "violet":
        hi, mid, lo = (196, 181, 253), (139, 92, 246), (91, 33, 182)
    elif tone == "rose":
        hi, mid, lo = (253, 164, 175), (244, 63, 94), (159, 18, 57)
    elif tone == "sky":
        hi, mid, lo = (125, 211, 252), (14, 165, 233), (3, 105, 161)
    body = _vgrad(d * SS, d * SS, hi, lo).convert("RGBA")
    m = Image.new("L", (d * SS, d * SS), 0)
    ImageDraw.Draw(m).ellipse((0, 0, d * SS - 1, d * SS - 1), fill=255)
    body.putalpha(m)
    gl = Image.new("RGBA", (d * SS, d * SS), (0, 0, 0, 0))
    ImageDraw.Draw(gl).ellipse((d * SS * 0.12, d * SS * 0.05, d * SS * 0.88, d * SS * 0.55), fill=(255, 255, 255, 70))
    gl.putalpha(ImageChops.multiply(gl.split()[3], m))
    body = Image.alpha_composite(body, gl)
    rim = Image.new("RGBA", (d * SS, d * SS), (0, 0, 0, 0))
    ImageDraw.Draw(rim).ellipse((0, 0, d * SS - 1, d * SS - 1), outline=(255, 255, 255, 120), width=SS)
    body = Image.alpha_composite(body, rim)
    out.alpha_composite(body, (pad * SS, pad * SS))
    isz = int(d * 0.5)
    ic = icon_image(icon, isz, (255, 255, 255))
    out.alpha_composite(ic, (int((W - isz * SS) / 2), int((W - isz * SS) / 2)))
    return _down(out)


BUBBLE_PAD = 6


@lru_cache(maxsize=64)
def tile(title: str, sub: str, icon: str, w: int, h: int, theme: str = "light", tone: str = "accent", state: str = "normal") -> Image.Image:
    t = LIGHT if theme == "light" else DARK
    pressed = state == "pressed"
    tint = ""
    if state == "hover":
        tint = "#F2FBFA" if theme == "light" else "#1B2C38"
    c = card(w, h, 18, theme, 6, tint, pressed).copy()
    m = card_margin(6)
    b = bubble(icon, 52, theme, tone)
    c.alpha_composite(b, (m + 16 - BUBBLE_PAD, m + 16 - BUBBLE_PAD + (1 if pressed else 0)))
    big = Image.new("RGBA", (c.width * SS, c.height * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    f1, f2 = font(15, True), font(11)
    y = (m + 16 + 52 + 12 + (1 if pressed else 0)) * SS
    d.text(((m + 18) * SS, y), title, font=f1, fill=rgb(t["text"]) + (255,))
    # wrap the subtitle on two lines
    words, lines, cur = sub.split(), [], ""
    for wd in words:
        trial = (cur + " " + wd).strip()
        if d.textlength(trial, font=f2) > (w - 36) * SS and cur:
            lines.append(cur)
            cur = wd
        else:
            cur = trial
    if cur:
        lines.append(cur)
    for i, ln in enumerate(lines[:2]):
        d.text(((m + 18) * SS, y + (24 + i * 16) * SS), ln, font=f2, fill=rgb(t["muted"]) + (255,))
    c.alpha_composite(_down(big))
    return c


@lru_cache(maxsize=16)
def sidebar(w: int, h: int, theme: str = "light") -> Image.Image:
    t = LIGHT if theme == "light" else DARK
    top, bot = rgb(t["side_top"]), rgb(t["side_bot"])
    im = _vgrad(w, h, top, bot).convert("RGBA")
    d = ImageDraw.Draw(im)
    d.line((w - 1, 0, w - 1, h), fill=(255, 255, 255, 28), width=1)
    # soft light glow in the upper-left corner for depth
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((-w * 0.6, -w * 0.5, w * 0.9, w * 0.7), fill=(45, 212, 191, 38))
    glow = glow.filter(ImageFilter.GaussianBlur(40))
    return Image.alpha_composite(im, glow)


@lru_cache(maxsize=64)
def nav_item(text: str, icon: str, w: int, h: int, active: bool, hover: bool, theme: str = "light") -> Image.Image:
    t = LIGHT if theme == "light" else DARK
    W, H = w * SS, h * SS
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if active:
        body = _vgrad(W, H, rgb(t["accent_hi"]), rgb(t["accent"])).convert("RGBA")
        m = _rr_mask(W, H, 12 * SS)
        body.putalpha(m)
        gl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(gl).rounded_rectangle((SS * 2, SS, W - 2 * SS, H // 2), 12 * SS, fill=(255, 255, 255, 50))
        gl.putalpha(ImageChops.multiply(gl.split()[3], m))
        im = Image.alpha_composite(body, gl)
        d = ImageDraw.Draw(im)
        txt = (255, 255, 255)
    else:
        if hover:
            d.rounded_rectangle((0, 0, W - 1, H - 1), 12 * SS, fill=(255, 255, 255, 22))
        txt = rgb(t["side_text"])
    ic = icon_image(icon, 20, txt)
    im.alpha_composite(ic, (14 * SS, (H - 20 * SS) // 2))
    f = font(13, True)
    bb = d.textbbox((0, 0), text, font=f)
    d.text((46 * SS, (H - (bb[1] + bb[3])) / 2), text, font=f, fill=txt + (255,))
    return _down(im)


@lru_cache(maxsize=32)
def logo(size: int, theme: str = "light") -> Image.Image:
    return bubble("scan", size, theme, "accent")


@lru_cache(maxsize=64)
def segment(text: str, w: int, h: int, selected: bool, theme: str = "light", hover: bool = False) -> Image.Image:
    """Mode chip: raised when idle, pressed-in teal when selected."""
    t = LIGHT if theme == "light" else DARK
    if selected:
        return button(text, w, h, theme, "primary", "pressed", "", 12)
    return button(text, w, h, theme, "secondary", "hover" if hover else "normal", "", 12)


@lru_cache(maxsize=64)
def thumb_card(img_key: int, w: int, h: int, theme: str, selected: bool) -> Image.Image:  # pragma: no cover
    raise NotImplementedError


def page_thumb(pil: Image.Image, w: int, h: int, theme: str, selected: bool, label: str) -> Image.Image:
    """A page thumbnail as a small raised card, teal-ringed when selected. Not cached (image content varies)."""
    t = LIGHT if theme == "light" else DARK
    c = card(w, h, 12, theme, 4, t["sel"] if selected else "", False).copy()
    m = card_margin(4)
    im = pil.convert("RGB")
    im.thumbnail((w - 20, h - 34), Image.LANCZOS)
    c.paste(im, (m + (w - im.width) // 2, m + 8))
    if selected:
        ring = Image.new("RGBA", (c.width * SS, c.height * SS), (0, 0, 0, 0))
        ImageDraw.Draw(ring).rounded_rectangle((m * SS, m * SS, (m + w) * SS, (m + h) * SS), 12 * SS, outline=rgb(t["accent"]) + (255,), width=3 * SS)
        c.alpha_composite(_down(ring))
    big = Image.new("RGBA", (c.width * SS, c.height * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    f = font(11, True)
    tw = d.textlength(label, font=f)
    d.text(((m + w / 2) * SS - tw / 2, (m + h - 20) * SS), label, font=f, fill=rgb(t["muted"]) + (255,))
    c.alpha_composite(_down(big))
    return c
