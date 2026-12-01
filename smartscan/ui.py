"""Tk widgets that show the 3D images from render.py: buttons, cards, tile grid, sidebar, page strip."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from . import render as R

CUR = {"name": "light"}
FONT = "Segoe UI"


def theme_name() -> str:
    return CUR["name"]


def T() -> dict:
    return R.LIGHT if CUR["name"] == "light" else R.DARK


def set_theme(name: str) -> None:
    CUR["name"] = "dark" if name == "dark" else "light"


def font(size: int, bold: bool = False):
    return (FONT, size, "bold") if bold else (FONT, size)


def style_ttk(root: tk.Misc) -> None:
    """Colours for the few native widgets we keep (combobox, tree, scrollbar, progress). 'clam' obeys colours."""
    t = T()
    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    st.configure(".", background=t["surface"], foreground=t["text"], font=font(10), fieldbackground=t["surface2"])
    st.configure("TCombobox", fieldbackground=t["surface2"], background=t["surface2"], foreground=t["text"],
                 arrowcolor=t["accent"], bordercolor=t["line"], lightcolor=t["surface2"], darkcolor=t["surface2"], padding=5)
    st.map("TCombobox", fieldbackground=[("readonly", t["surface2"])], foreground=[("readonly", t["text"])],
           selectbackground=[("readonly", t["surface2"])], selectforeground=[("readonly", t["text"])])
    st.configure("TSpinbox", fieldbackground=t["surface2"], foreground=t["text"], arrowcolor=t["accent"], bordercolor=t["line"], padding=4)
    st.configure("TEntry", fieldbackground=t["surface2"], foreground=t["text"], bordercolor=t["line"], padding=4)
    st.configure("Treeview", background=t["surface"], fieldbackground=t["surface"], foreground=t["text"], rowheight=36,
                 borderwidth=0, font=font(10))
    st.configure("Treeview.Heading", background=t["surface2"], foreground=t["muted"], font=font(10, True), relief="flat", padding=8)
    st.map("Treeview", background=[("selected", t["sel"])], foreground=[("selected", t["text"])])
    st.configure("Vertical.TScrollbar", background=t["surface2"], troughcolor=t["bg"], bordercolor=t["bg"], arrowcolor=t["muted"],
                 lightcolor=t["surface2"], darkcolor=t["surface2"])
    st.configure("Horizontal.TScrollbar", background=t["surface2"], troughcolor=t["bg"], bordercolor=t["bg"], arrowcolor=t["muted"],
                 lightcolor=t["surface2"], darkcolor=t["surface2"])
    st.configure("Teal.Horizontal.TProgressbar", troughcolor=t["line"], background=t["accent"], bordercolor=t["line"],
                 lightcolor=t["accent_hi"], darkcolor=t["accent_lo"], thickness=8)
    st.configure("TCheckbutton", background=t["surface"], foreground=t["text"], font=font(10))
    st.configure("TRadiobutton", background=t["surface"], foreground=t["text"], font=font(10))
    st.map("TCheckbutton", background=[("active", t["surface"])])
    st.map("TRadiobutton", background=[("active", t["surface"])])
    root.option_add("*TCombobox*Listbox.background", t["surface2"])
    root.option_add("*TCombobox*Listbox.foreground", t["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", t["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")


def _bg_of(w: tk.Misc) -> str:
    try:
        return w.cget("bg")
    except tk.TclError:
        return T()["bg"]


# ------------------------------------------------------------------ button
class Btn3D(tk.Label):
    """Glossy raised button (image based). kind: primary | secondary | danger."""

    def __init__(self, parent, text: str, command, kind: str = "secondary", icon: str = "", w: int | None = None,
                 h: int = 40, size: int = 12):
        self._text, self._cmd, self._kind, self._icon, self._bh, self._size = text, command, kind, icon, h, size
        f = R.font(size, True)
        self._bw = w or max(84, int(f.getlength(text) / R.SS) + (28 if icon else 0) + 36)
        super().__init__(parent, bd=0, highlightthickness=0, bg=_bg_of(parent), cursor="hand2")
        self._imgs: dict[str, ImageTk.PhotoImage] = {}
        self._enabled = True
        self._inside = False
        self._show("normal")
        self.bind("<Enter>", lambda e: self._on_enter())
        self.bind("<Leave>", lambda e: self._on_leave())
        self.bind("<ButtonPress-1>", lambda e: self._enabled and self._show("pressed"))
        self.bind("<ButtonRelease-1>", self._release)

    def _img(self, state: str):
        if state not in self._imgs:
            self._imgs[state] = ImageTk.PhotoImage(R.button(self._text, self._bw, self._bh, theme_name(), self._kind, state, self._icon, self._size))
        return self._imgs[state]

    def _show(self, state: str):
        self.configure(image=self._img(state))

    def _on_enter(self):
        self._inside = True
        if self._enabled:
            self._show("hover")

    def _on_leave(self):
        self._inside = False
        if self._enabled:
            self._show("normal")

    def _release(self, _e):
        if not self._enabled:
            return
        self._show("hover" if self._inside else "normal")
        if self._inside:
            self._cmd()

    def set_enabled(self, on: bool):
        if on == self._enabled:
            return
        self._enabled = on
        self.configure(cursor="hand2" if on else "arrow")
        self._show("normal" if on else "disabled")


# ------------------------------------------------------------------ card
class Card(tk.Canvas):
    """Raised panel. Put widgets into `.body`. The 3D background is redrawn when the size changes."""

    def __init__(self, parent, elev: int = 5, radius: int = 16, pad: int = 14, tint: str = ""):
        super().__init__(parent, bg=_bg_of(parent), highlightthickness=0, bd=0)
        self.elev, self.radius, self.pad, self.tint = elev, radius, pad, tint
        self.body = tk.Frame(self, bg=T()["surface"])
        self._photo = None
        self._after = None
        self._size = (0, 0)
        self.bind("<Configure>", self._cfg)

    def _cfg(self, e):
        if (e.width, e.height) == self._size:
            return
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(25, lambda: self._draw(e.width, e.height))

    def _draw(self, w: int, h: int):
        self._after = None
        self._size = (w, h)
        m = R.card_margin(self.elev)
        cw, ch = max(40, w - 2 * m), max(40, h - 2 * m)
        self._photo = ImageTk.PhotoImage(R.card(cw, ch, self.radius, theme_name(), self.elev, self.tint))
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)
        self.create_window(m + self.pad, m + self.pad, anchor="nw", window=self.body,
                           width=max(10, cw - 2 * self.pad), height=max(10, ch - 2 * self.pad))


# ------------------------------------------------------------------ tile grid
class TileGrid(tk.Canvas):
    """Grid of big 3D tiles: hover lights up, press sinks in, release runs the command."""

    OFF = 20  # keeps the shadow of the first row / column inside the canvas

    def __init__(self, parent, items, tile_h: int = 150, min_w: int = 200, gap: int = 22):
        super().__init__(parent, bg=_bg_of(parent), highlightthickness=0, bd=0)
        self.items, self.tile_h, self.min_w, self.gap = items, tile_h, min_w, gap
        self.rects: list[tuple[int, int, int, int]] = []
        self._ids: list[int] = []
        self._photos: dict[tuple[int, str], ImageTk.PhotoImage] = {}
        self._hover = -1
        self._down = -1
        self._after = None
        self._cw = 0
        self.bind("<Configure>", self._cfg)
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._set_hover(-1))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    def _cfg(self, e):
        if e.width == self._cw:
            return
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(25, lambda: self._layout(e.width))

    def _layout(self, W: int):
        self._after = None
        self._cw = W
        self._photos.clear()
        self.delete("all")
        self.rects, self._ids = [], []
        avail = max(self.min_w, W - 2 * self.OFF)
        cols = max(1, min(4, (avail + self.gap) // (self.min_w + self.gap)))
        tw = (avail - (cols - 1) * self.gap) // cols
        m = R.card_margin(6)
        for i, (_t, _s, _ic, _tone, _cmd) in enumerate(self.items):
            x = self.OFF + (i % cols) * (tw + self.gap)
            y = self.OFF + (i // cols) * (self.tile_h + self.gap)
            self.rects.append((x, y, x + tw, y + self.tile_h))
            self._ids.append(self.create_image(x - m, y - m, anchor="nw", image=self._photo(i, "normal", tw)))
        rows = (len(self.items) + cols - 1) // cols
        self.configure(scrollregion=(0, 0, W, self.OFF * 2 + rows * (self.tile_h + self.gap)))
        self._tw = tw

    def _photo(self, i: int, state: str, tw: int | None = None):
        key = (i, state)
        if key not in self._photos:
            t, s, ic, tone, _c = self.items[i]
            tw = tw or self._tw
            self._photos[key] = ImageTk.PhotoImage(R.tile(t, s, ic, tw, self.tile_h, theme_name(), tone, state))
        return self._photos[key]

    def _hit(self, x: int, y: int) -> int:
        for i, (a, b, c, d) in enumerate(self.rects):
            if a <= x <= c and b <= y <= d:
                return i
        return -1

    def _set_state(self, i: int, state: str):
        if 0 <= i < len(self._ids):
            self.itemconfigure(self._ids[i], image=self._photo(i, state))

    def _set_hover(self, i: int):
        if i == self._hover:
            return
        self._set_state(self._hover, "normal")
        self._hover = i
        self._set_state(i, "hover")
        self.configure(cursor="hand2" if i >= 0 else "")

    def _motion(self, e):
        self._set_hover(self._hit(e.x, e.y))

    def _press(self, e):
        self._down = self._hit(e.x, e.y)
        self._set_state(self._down, "pressed")

    def _release(self, e):
        i = self._hit(e.x, e.y)
        self._set_state(self._down, "hover" if self._down == i else "normal")
        if i >= 0 and i == self._down:
            self.items[i][4]()
        self._down = -1


# ------------------------------------------------------------------ chips (mode selector)
class Chips(tk.Frame):
    def __init__(self, parent, options: list[tuple[str, int]], variable: tk.IntVar, command, w: int = 98, h: int = 34):
        super().__init__(parent, bg=_bg_of(parent))
        self.var, self.command = variable, command
        self.chips: list[tuple[tk.Label, str, int]] = []
        self._imgs: dict[tuple, ImageTk.PhotoImage] = {}
        self._cw, self._ch = w, h
        for text, val in options:
            lab = tk.Label(self, bd=0, highlightthickness=0, bg=_bg_of(parent), cursor="hand2")
            lab.pack(side="left", padx=0)
            lab.bind("<ButtonRelease-1>", lambda e, v=val: self._pick(v))
            lab.bind("<Enter>", lambda e, l=lab, t=text, v=val: self._hover(l, t, v, True))
            lab.bind("<Leave>", lambda e, l=lab, t=text, v=val: self._hover(l, t, v, False))
            self.chips.append((lab, text, val))
        self.refresh()

    def _im(self, text: str, selected: bool, hover: bool):
        k = (text, selected, hover)
        if k not in self._imgs:
            self._imgs[k] = ImageTk.PhotoImage(R.segment(text, self._cw, self._ch, selected, theme_name(), hover))
        return self._imgs[k]

    def _hover(self, lab, text, val, on):
        sel = self.var.get() == val
        lab.configure(image=self._im(text, sel, on and not sel))

    def _pick(self, val: int):
        self.command(val)

    def refresh(self):
        for lab, text, val in self.chips:
            lab.configure(image=self._im(text, self.var.get() == val, False))


# ------------------------------------------------------------------ page strip
class PageStrip(tk.Frame):
    """Horizontal strip of page thumbnails (3D cards). Click selects a page."""

    W, H = 96, 128

    def __init__(self, parent, on_select):
        super().__init__(parent, bg=_bg_of(parent))
        self.on_select = on_select
        self.canvas = tk.Canvas(self, bg=_bg_of(parent), highlightthickness=0, height=self.H + 40)
        self.sb = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=self.sb.set)
        self.canvas.pack(fill="both", expand=True)
        self.sb.pack(fill="x")
        self._photos: list[ImageTk.PhotoImage] = []
        self.canvas.bind("<ButtonRelease-1>", self._click)
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.xview_scroll(-1 if e.delta > 0 else 1, "units"))

    def _click(self, e):
        m = R.card_margin(4)
        cx = self.canvas.canvasx(e.x)
        i = int((cx - 4 - m) // (self.W + 14))
        left = 4 + m + i * (self.W + 14)
        if 0 <= i < len(self._photos) and left <= cx <= left + self.W:
            self.on_select(i)

    def set_pages(self, thumbs: list[Image.Image | None], current: int):
        c = self.canvas
        c.delete("all")
        self._photos = []
        m = R.card_margin(4)
        x = 4
        for i, th in enumerate(thumbs):
            img = th if th is not None else Image.new("RGB", (60, 80), "#E5E7EB")
            ph = ImageTk.PhotoImage(R.page_thumb(img, self.W, self.H, theme_name(), i == current, f"Page {i + 1}"))
            self._photos.append(ph)
            c.create_image(x, 0, anchor="nw", image=ph)
            x += self.W + 14
        c.configure(scrollregion=(0, 0, max(x, 10), self.H + 2 * m))
        if thumbs and 0 <= current < len(thumbs):
            frac = max(0.0, (4 + current * (self.W + 14) - 120) / max(1, x))
            c.xview_moveto(frac)
