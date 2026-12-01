"""Smart Scan & Print: Tk desktop UI with a 3D look. All processing is local; the app makes no network connections.
Developed by Saeed Ullah."""
from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk

from . import engine as E
from . import pdftools
from . import printing
from . import render as R
from . import ui
from .importer import IMAGE_EXT, ImportError_, import_files, render_pdf_pages
from .pdfgen import PAPER_NAMES, build_pdf, paper_mm
from .store import DocEntry, Store, docs_dir, inbox_dir

APP_NAME = "Smart Scan & Print"
AUTHOR = "Saeed Ullah"
VERSION = "1.1.0"
MARGINS = [0, 5, 10, 15]
QUALITIES = [("Small file", 70), ("Balanced", 85), ("High", 95)]
FILETYPES_ALL = [("Images and PDF", "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff *.pdf"), ("All files", "*.*")]
FILETYPES_IMG = [("Images", "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff"), ("All files", "*.*")]
FILETYPES_PDF = [("PDF", "*.pdf")]
NAV = [("home", "Home", "home"), ("recents", "Documents", "folder"), ("tools", "PDF tools", "tools"), ("settings", "Settings", "gear")]
SIDE_W = 230


@dataclass
class Page:
    name: str
    path: str
    rotate: int = 0
    result: E.Result | None = None
    before: Image.Image | None = None
    after: Image.Image | None = None
    failed: bool = False
    _before_rot: int = -1


class ImageView(tk.Frame):
    """Shows a PIL image scaled to fit, keeping its aspect ratio."""

    def __init__(self, parent):
        super().__init__(parent, bg=ui.T()["surface2"])
        self.pack_propagate(False)
        self.label = tk.Label(self, bg=ui.T()["surface2"], bd=0)
        self.label.pack(fill="both", expand=True)
        self._img: Image.Image | None = None
        self._photo = None
        self.bind("<Configure>", lambda e: self._render())

    def set(self, img: Image.Image | None):
        self._img = img
        self._render()

    def _render(self):
        w, h = self.winfo_width(), self.winfo_height()
        if self._img is None or w < 30 or h < 30:
            self.label.configure(image="")
            self._photo = None
            return
        im = self._img.copy()
        im.thumbnail((w - 10, h - 10), Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(im)
        self.label.configure(image=self._photo)


def paper_preview(img: Image.Image, pw_mm: float, ph_mm: float, margin_mm: float, width: int = 300) -> Image.Image:
    """White sheet of the chosen paper with the image fitted inside the margins."""
    sheet = Image.new("RGB", (width, max(1, int(width * ph_mm / pw_mm))), "white")
    m = margin_mm / pw_mm * width
    x0, y0, x1, y1 = printing.fit_rect(img.width, img.height, sheet.width, sheet.height, m)
    thumb = img.convert("RGB").resize((max(1, x1 - x0), max(1, y1 - y0)), Image.LANCZOS)
    sheet.paste(thumb, (x0, y0))
    return sheet


class Sidebar(tk.Canvas):
    """Dark gradient navigation rail with the brand and the author's name."""

    def __init__(self, parent, on_nav):
        super().__init__(parent, width=SIDE_W, highlightthickness=0, bd=0, bg=ui.T()["side_bot"])
        self.on_nav = on_nav
        self.active = "home"
        self.hover = ""
        self._ph: list = []
        self._h = 0
        self._after = None
        self.bind("<Configure>", self._cfg)

    def _cfg(self, e):
        if e.height == self._h:
            return
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(25, lambda: self.redraw(e.height))

    def set_active(self, name: str):
        self.active = name
        if self._h:
            self.redraw(self._h)

    def redraw(self, h: int):
        self._after = None
        self._h = h
        t, th = ui.T(), ui.theme_name()
        self.delete("all")
        self._ph = []
        bgp = ImageTk.PhotoImage(R.sidebar(SIDE_W, max(h, 10), th))
        self._ph.append(bgp)
        self.create_image(0, 0, anchor="nw", image=bgp)
        logo = ImageTk.PhotoImage(R.logo(46, th))
        self._ph.append(logo)
        self.create_image(14, 16, anchor="nw", image=logo)
        self.create_text(72, 26, anchor="w", text="Smart Scan", fill=t["side_text"], font=ui.font(15, True))
        self.create_text(72, 48, anchor="w", text="& Print", fill=t["accent_hi"], font=ui.font(12, True))
        for i, (key, text, icon) in enumerate(NAV):
            img = ImageTk.PhotoImage(R.nav_item(text, icon, SIDE_W - 32, 42, key == self.active, key == self.hover, th))
            self._ph.append(img)
            y = 100 + i * 50
            item = self.create_image(16, y, anchor="nw", image=img, tags=("nav",))
            self.tag_bind(item, "<Button-1>", lambda e, k=key: self.on_nav(k))
            self.tag_bind(item, "<Enter>", lambda e, k=key: self._hov(k))
            self.tag_bind(item, "<Leave>", lambda e: self._hov(""))
        self.create_line(20, h - 84, SIDE_W - 20, h - 84, fill=t["side_muted"], stipple="gray25")
        self.create_text(22, h - 66, anchor="w", text="Developed by", fill=t["side_muted"], font=ui.font(9))
        self.create_text(22, h - 46, anchor="w", text=AUTHOR, fill=t["side_text"], font=ui.font(13, True))
        self.create_text(22, h - 22, anchor="w", text=f"v{VERSION}  |  Private & offline", fill=t["side_muted"], font=ui.font(8))

    def _hov(self, key: str):
        if key != self.hover:
            self.hover = key
            self.configure(cursor="hand2" if key else "")
            self.redraw(self._h)


class App:
    def __init__(self, root: tk.Tk, store: Store | None = None):
        self.root = root
        self.store = store or Store()
        self.pages: list[Page] = []
        self.current = 0
        self.busy = False
        self.mode_choice = E.MODE_AUTO
        self.forced_mode = E.MODE_AUTO
        self.print_when_ready = False
        self.doc_id = -1
        self.doc_name = "Scan"
        self.pdf_path: str | None = None
        self.pdf_pages = 0
        self.pdf_mono = True
        self.print_images: list[Image.Image] = []
        self._q: queue.Queue = queue.Queue()
        self._photos: list = []
        self._screen = "home"

        root.title(f"{APP_NAME}  -  {AUTHOR}")
        root.geometry("1220x800")
        root.minsize(1000, 700)
        try:
            root.iconbitmap(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.ico"))
        except Exception:
            pass
        ui.set_theme("dark" if self.store.get_int("dark", 0) == 1 else "light")

        # variables that must survive a theme switch (screens are rebuilt, the state is not)
        self.status = tk.StringVar(value="")
        self.rec_text = tk.StringVar(value="")
        self.page_label = tk.StringVar(value="")
        self.title_var = tk.StringVar(value="")
        self.mode_var = tk.IntVar(value=E.MODE_AUTO)
        self.theme_var = tk.IntVar(value=self.store.get_int("dark", 0))
        self.paper_var = tk.StringVar(value=PAPER_NAMES[self.store.get_int("paper", 0)])
        self.crop_var = tk.BooleanVar(value=self.store.get_int("crop", 1) == 1)
        self.set_paper_var = tk.StringVar(value=PAPER_NAMES[self.store.get_int("paper", 0)])
        self.set_margin_var = tk.StringVar(value=f"{self._margin_mm()} mm")
        self.set_q_var = tk.StringVar(value=QUALITIES[max(0, min(2, self.store.get_int("quality", 1)))][0])
        self.cw_var = tk.StringVar(value=str(self.store.get_int("cw", 210)))
        self.ch_var = tk.StringVar(value=str(self.store.get_int("ch", 297)))
        self.pr_printer = tk.StringVar()
        self.pr_paper = tk.StringVar()
        self.pr_copies = tk.StringVar(value="1")
        self.pr_land = tk.BooleanVar(value=False)
        self.pr_margin = tk.StringVar()
        self.pr_fit = tk.BooleanVar(value=True)
        self.pr_duplex = tk.StringVar()
        self.pr_color = tk.StringVar()
        self.pr_note = tk.StringVar()

        self._build_all("home")
        self._hook_dnd()
        root.after(100, self._poll)
        root.after(700, self._poll_inbox)

    # ---------- infrastructure ----------
    def _build_all(self, keep: str = "home"):
        for w in self.root.winfo_children():
            w.destroy()
        ui.style_ttk(self.root)
        t = ui.T()
        self.root.configure(bg=t["bg"])
        self.side = Sidebar(self.root, self.show)
        self.side.pack(side="left", fill="y")
        self.content = tk.Frame(self.root, bg=t["bg"])
        self.content.pack(side="left", fill="both", expand=True)
        self.frames: dict[str, tk.Frame] = {}
        for name in ("home", "review", "print", "recents", "tools", "settings"):
            f = tk.Frame(self.content, bg=t["bg"])
            f.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.frames[name] = f
        self.act: dict[str, tuple[ui.Btn3D, str]] = {}
        self._build_home()
        self._build_review()
        self._build_print()
        self._build_recents()
        self._build_tools()
        self._build_settings()
        self.show(keep)
        if self.pages:
            self._refresh_page()
        self._refresh_buttons()

    def _body(self, name: str) -> tk.Frame:
        b = tk.Frame(self.frames[name], bg=ui.T()["bg"])
        b.pack(fill="both", expand=True, padx=28, pady=20)
        return b

    def _title(self, parent, text: str, sub: str = "", back: str | None = None, pack: bool = True):
        t = ui.T()
        row = tk.Frame(parent, bg=t["bg"])
        if pack:
            row.pack(fill="x", pady=(0, 10))
        if back:
            ui.Btn3D(row, "Back", lambda: self.show(back), "secondary", "back", h=36, size=11).pack(side="left", padx=(0, 10))
        box = tk.Frame(row, bg=t["bg"])
        box.pack(side="left")
        tk.Label(box, text=text, font=ui.font(22, True), fg=t["text"], bg=t["bg"]).pack(anchor="w")
        if sub:
            tk.Label(box, text=sub, font=ui.font(10), fg=t["muted"], bg=t["bg"]).pack(anchor="w")
        return row

    def show(self, name: str):
        self._screen = name
        self.frames[name].tkraise()
        self.side.set_active(name if name in dict((k, 1) for k, _, _ in NAV) else "home")

    def post(self, fn):
        """Run fn on the UI thread (safe to call from worker threads)."""
        self._q.put(fn)

    def _poll(self):
        try:
            while True:
                self._q.get_nowait()()
        except queue.Empty:
            pass
        except Exception:  # never let a UI callback kill the poll loop
            import traceback
            traceback.print_exc()
        self.root.after(100, self._poll)

    def _poll_inbox(self):
        """Files sent by a second 'Open with' launch arrive as small text files in the inbox folder."""
        try:
            files: list[str] = []
            for f in sorted(inbox_dir().glob("*.txt")):
                try:
                    files += [l.strip() for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
                    f.unlink()
                except OSError:
                    pass
            if files:
                self.root.deiconify()
                self.root.lift()
                self.open_files(files)
        except Exception:
            pass
        self.root.after(700, self._poll_inbox)

    def _hook_dnd(self):
        try:
            import windnd

            def dropped(paths):
                self.open_files([p.decode("utf-8", "ignore") if isinstance(p, bytes) else str(p) for p in paths])

            windnd.hook_dropfiles(self.root, func=dropped)
        except Exception:
            pass  # drag and drop is a convenience; Open Image always works

    def info(self, text: str):
        messagebox.showinfo(APP_NAME, text, parent=self.root)

    def set_busy(self, busy: bool, status: str | None = None):
        self.busy = busy
        if status is not None:
            self.status.set(status)
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()
        self._refresh_buttons()

    def run_bg(self, work, done=None):
        def target():
            try:
                res, err = work(), None
            except Exception as e:  # reported on the UI thread
                res, err = None, e
            self.post(lambda: done(res, err) if done else None)

        threading.Thread(target=target, daemon=True).start()

    # ---------- home ----------
    def _build_home(self):
        t = ui.T()
        b = self._body("home")
        self._title(b, APP_NAME, "Scan, clean and print documents. Private, offline, free.")
        items = [
            ("Scan with scanner", "Use a connected scanner", "scan", "accent", self.scan_scanner),
            ("Open image", "Photo from WhatsApp or camera", "image", "sky", lambda: self._pick(FILETYPES_IMG)),
            ("Open PDF", "Clean up and rebuild a PDF", "pdf", "rose", lambda: self._pick(FILETYPES_PDF)),
            ("Smart Black & White", "Crisp text on white paper", "bw", "navy", lambda: self._pick(FILETYPES_ALL, forced=E.MODE_BW)),
            ("Toner saver", "Light ink, ideal for drafts", "drop", "amber", lambda: self._pick(FILETYPES_ALL, forced=E.MODE_SAVER)),
            ("Print document", "Preview, then print", "print", "violet", lambda: self._pick(FILETYPES_ALL, print_now=True)),
            ("Recent documents", "Open, print or share again", "clock", "accent", self.show_recents),
            ("PDF tools", "Merge, split, password, export", "tools", "sky", lambda: self.show("tools")),
        ]
        TileGridCls = ui.TileGrid
        grid = TileGridCls(b, items)
        grid.pack(fill="both", expand=True)
        tk.Label(b, text="No account  |  No ads  |  Nothing leaves this computer  |  Drop files here to scan them",
                 font=ui.font(9), fg=t["muted"], bg=t["bg"]).pack(anchor="w", pady=(6, 0))

    def _pick(self, filetypes, forced=E.MODE_AUTO, print_now=False):
        paths = filedialog.askopenfilenames(parent=self.root, filetypes=filetypes)
        if paths:
            self.forced_mode = forced
            self.print_when_ready = print_now
            self.open_files(list(paths))

    def scan_scanner(self):
        """Scan with a connected scanner through Windows Image Acquisition (WIA)."""
        try:
            import win32com.client
            dlg = win32com.client.Dispatch("WIA.CommonDialog")
            # scanner, colour intent, maximise quality, PNG
            img = dlg.ShowAcquireImage(1, 1, 0x20000, "{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}", False, True, False)
            if img is None:
                return
            path = os.path.join(tempfile.gettempdir(), f"scan_{int(time.time() * 1000)}.png")
            img.SaveFile(path)
            self.open_files([path])
        except Exception:
            self.info("No scanner was found or scanning is not available. Connect a scanner, or use Open Image "
                      "for a photo you already have (for example one received on WhatsApp).")

    # ---------- opening / processing ----------
    def open_files(self, paths: list[str], append: bool = False):
        paths = [p for p in paths if p]
        if not paths:
            return
        if self.busy:
            self.info("Please wait until the current document has finished processing.")
            return
        if not append:
            self.pages.clear()
            self.pdf_path, self.pdf_pages, self.doc_id, self.current = None, 0, -1, 0
            self.doc_name = "Scan_" + time.strftime("%Y%m%d_%H%M%S")
            self.mode_choice = self.forced_mode
            self.mode_var.set(self.mode_choice)
        self.forced_mode = E.MODE_AUTO
        self.show("review")
        self.set_busy(True, "Reading files...")
        crop = self.crop_var.get()
        mode = self.mode_choice
        print_now = self.print_when_ready
        self.print_when_ready = False

        def work():
            imported = import_files(paths)
            new = [Page(n, p) for n, p in imported]
            if not new:
                return new, False
            self.post(lambda: self.pages.extend(new))
            for i, pg in enumerate(new):
                self.post(lambda i=i: self.status.set(f"Processing {i + 1} of {len(new)}..."))
                self._process_page(pg, mode, crop)
                if i == 0:
                    self.post(lambda pg=pg: self._show_page(pg))
            return new, True

        def done(res, err):
            if err is not None:
                self.set_busy(False)
                self.info(str(err) if isinstance(err, ImportError_) else f"Something went wrong: {err}")
                if not self.pages:
                    self.show("home")
                return
            new, ok = res
            if not ok:
                self.set_busy(False)
                self.info("Could not read the selected file. Supported: JPG, PNG, WEBP, BMP, TIFF and PDF.")
                if not self.pages:
                    self.show("home")
                return
            if any(p.failed for p in new):
                self.info("Some images could not be processed and were skipped.")
            self._rebuild_pdf(then=lambda: self._after_ingest(print_now))

        self.run_bg(work, done)

    def _after_ingest(self, print_now: bool):
        self._refresh_page()
        if print_now and self.pdf_path:
            self.open_print_screen()

    def _process_page(self, pg: Page, mode: int, crop: bool):
        """Worker thread: run the engine and refresh previews."""
        try:
            r = E.process_file(pg.path, mode, crop, pg.rotate)
        except Exception:
            pg.failed = True
            pg.result = None
            return
        pg.result, pg.failed = r, False
        pg.after = E.thumbnail(r.image, 1100)
        if pg.before is None or pg._before_rot != pg.rotate:
            pg.before = E.thumbnail(E.load_image(pg.path, pg.rotate, 1000), 1000)
            pg._before_rot = pg.rotate

    def _show_page(self, pg: Page):
        if self.pages and self.pages[min(self.current, len(self.pages) - 1)] is pg:
            self.view_before.set(pg.before)
            self.view_after.set(pg.after)

    def _rebuild_pdf(self, then=None):
        """Builds the PDF from the processed pages on a worker thread."""
        results = [p.result for p in self.pages if p.result is not None]
        if not results:
            self.set_busy(False, "Nothing could be processed.")
            self._refresh_page()
            return
        self.status.set("Creating PDF...")
        name, doc_id = self.doc_name, self.doc_id
        w, h = self._paper_mm()
        margin, q = self._margin_mm(), self._jpeg_quality()

        def work():
            data = build_pdf(results, w, h, margin, q)
            path = str(docs_dir() / f"{name}.pdf")
            with open(path, "wb") as fh:
                fh.write(data)
            new_id = self.store.upsert_doc(doc_id, name, path, len(results), results[0].mode)
            return path, len(data), len(results), new_id

        def done(res, err):
            self.set_busy(False)
            if err is not None:
                self.status.set("PDF creation failed.")
                self.info(f"PDF creation failed: {err}")
                return
            path, size, n, new_id = res
            self.pdf_path, self.pdf_pages, self.doc_id = path, n, new_id
            self.pdf_mono = all(r.mode in (E.MODE_BW, E.MODE_SAVER, E.MODE_GRAY) for r in results)
            self.status.set(f"PDF ready: {n} page(s), {size // 1024} KB")
            self._refresh_page()
            if then:
                then()

        self.run_bg(work, done)

    def _relaunch(self, work, status: str):
        """Run page processing off-thread, then rebuild the PDF."""
        if self.busy:
            return
        self.set_busy(True, status)

        def done(res, err):
            if err is not None:
                self.set_busy(False)
                self.info(f"Something went wrong: {err}")
                return
            self._rebuild_pdf()

        self.run_bg(work, done)

    # ---------- review screen ----------
    def _build_review(self):
        t = ui.T()
        b = self._body("review")
        b.rowconfigure(1, weight=1)
        b.columnconfigure(0, weight=1)
        b.columnconfigure(1, weight=1)
        top = tk.Frame(b, bg=t["bg"])
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ui.Btn3D(top, "Back", lambda: self.show("home"), "secondary", "back", h=36, size=11).pack(side="left")
        tk.Label(top, textvariable=self.title_var, font=ui.font(15, True), fg=t["text"], bg=t["bg"]).pack(side="left", padx=12)
        self.progress = ttk.Progressbar(top, mode="indeterminate", length=170, style="Teal.Horizontal.TProgressbar")
        self.progress.pack(side="right", padx=(10, 0))
        tk.Label(top, textvariable=self.status, font=ui.font(10, True), fg=t["muted"], bg=t["bg"]).pack(side="right")

        self.view_before, self.view_after = None, None
        for col, cap in ((0, "Original"), (1, "Processed")):
            card = ui.Card(b, elev=5, radius=16, pad=12)
            card.grid(row=1, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
            tk.Label(card.body, text=cap, font=ui.font(10, True), fg=t["muted"], bg=t["surface"]).pack(anchor="w", pady=(0, 6))
            v = ImageView(card.body)
            v.pack(fill="both", expand=True)
            if col == 0:
                self.view_before = v
            else:
                self.view_after = v

        self.strip = ui.PageStrip(b, self.select_page)
        self.strip.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))

        row = tk.Frame(b, bg=t["bg"])
        row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        tk.Label(row, text="Look", font=ui.font(10, True), fg=t["muted"], bg=t["bg"]).pack(side="left", padx=(0, 10))
        self.chips = ui.Chips(row, [("Auto", E.MODE_AUTO), ("Original", E.MODE_ORIGINAL), ("Magic Color", E.MODE_MAGIC),
                                    ("Grayscale", E.MODE_GRAY), ("Smart B&W", E.MODE_BW), ("Toner saver", E.MODE_SAVER)],
                              self.mode_var, self.on_chip, w=100)
        self.chips.pack(side="left")
        self.paper_box = ttk.Combobox(row, textvariable=self.paper_var, values=PAPER_NAMES, width=9, state="readonly")
        self.paper_box.pack(side="right")
        self.paper_box.bind("<<ComboboxSelected>>", lambda e: self.on_paper(self.paper_var.get()))
        tk.Label(row, text="Paper", font=ui.font(10, True), fg=t["muted"], bg=t["bg"]).pack(side="right", padx=(0, 8))

        tk.Label(b, textvariable=self.rec_text, font=ui.font(9), fg=t["muted"], bg=t["bg"]).grid(row=4, column=0, columnspan=2, sticky="w")

        acts = tk.Frame(b, bg=t["bg"])
        acts.grid(row=5, column=0, columnspan=2, sticky="ew")
        left = tk.Frame(acts, bg=t["bg"])
        left.pack(side="left")
        right = tk.Frame(acts, bg=t["bg"])
        right.pack(side="right")

        def add(parent, key, text, cmd, kind="secondary", icon="", w=None, group="edit"):
            bt = ui.Btn3D(parent, text, cmd, kind, icon, w=w, h=38, size=11)
            bt.pack(side="left")
            self.act[key] = (bt, group)

        add(left, "rotate", "Rotate", self.rotate, icon="rotate")
        add(left, "prev", "", lambda: self.move_page(-1), icon="left", w=46)
        add(left, "next", "", lambda: self.move_page(1), icon="right", w=46)
        tk.Label(left, textvariable=self.page_label, font=ui.font(10, True), fg=t["muted"], bg=t["bg"]).pack(side="left", padx=4)
        add(left, "remove", "Remove", self.remove, icon="trash")
        add(left, "add", "Add pages", self.add_pages, icon="plus")
        add(right, "export", "Pictures", self.export_pictures, icon="export", group="out")
        add(right, "protect", "Password", self.protect_current, icon="lock", group="out")
        add(right, "save", "Save PDF", self.save_pdf, icon="save", group="out")
        add(right, "print", "Print", self.open_print_screen, "primary", "print", group="out")

    def on_chip(self, val: int):
        if self.busy:
            return
        self.mode_var.set(val)
        self.chips.refresh()
        self.on_mode()

    def _refresh_buttons(self):
        for key, (bt, group) in getattr(self, "act", {}).items():
            if group == "out":
                bt.set_enabled(not self.busy and bool(self.pdf_path))
            elif key == "prev":
                bt.set_enabled(not self.busy and self.current > 0)
            elif key == "next":
                bt.set_enabled(not self.busy and self.current < len(self.pages) - 1)
            else:
                bt.set_enabled(not self.busy)

    def _refresh_page(self):
        self.chips.refresh()
        if not self.pages:
            self.view_before.set(None)
            self.view_after.set(None)
            self.page_label.set("")
            self.rec_text.set("")
            self.title_var.set("")
            self.strip.set_pages([], 0)
            self._refresh_buttons()
            return
        self.current = max(0, min(self.current, len(self.pages) - 1))
        pg = self.pages[self.current]
        self.title_var.set(self.doc_name)
        self.view_before.set(pg.before)
        self.view_after.set(None if pg.failed else pg.after)
        self.page_label.set(f"{self.current + 1} / {len(self.pages)}")
        self.strip.set_pages([p.after for p in self.pages], self.current)
        if pg.failed or pg.result is None:
            self.rec_text.set("This image could not be processed.")
        else:
            r = pg.result
            self.rec_text.set(f"Recommended: {E.MODE_NAMES[r.recommended]}.   Applied: {E.MODE_NAMES[r.mode]}."
                              + ("" if r.found_page else "   (No page edges found: the whole picture is used.)"))
        self._refresh_buttons()

    def select_page(self, i: int):
        if 0 <= i < len(self.pages) and i != self.current:
            self.current = i
            self._refresh_page()

    def move(self, d: int):
        self.select_page(self.current + d)

    def move_page(self, d: int):
        """Moves the current page earlier (-1) or later (+1) in the document and rebuilds the PDF."""
        n = self.current + d
        if self.busy or not (0 <= n < len(self.pages)):
            return
        self.pages[self.current], self.pages[n] = self.pages[n], self.pages[self.current]
        self.current = n
        self._refresh_page()
        self._relaunch(lambda: None, "Creating PDF...")

    def on_mode(self):
        if self.busy:
            self.mode_var.set(self.mode_choice)
            self.chips.refresh()
            return
        m = self.mode_choice = self.mode_var.get()
        crop = self.crop_var.get()
        pages = list(self.pages)

        def work():
            for i, pg in enumerate(pages):
                self.post(lambda i=i: self.status.set(f"Processing {i + 1} of {len(pages)}..."))
                self._process_page(pg, m, crop)

        self._relaunch(work, "Processing...")

    def on_paper(self, name: str):
        self.store.set("paper", PAPER_NAMES.index(name))
        self.set_paper_var.set(name)
        if self.pages and not self.busy:
            self._relaunch(lambda: None, "Creating PDF...")

    def rotate(self):
        if self.busy or not self.pages:
            return
        pg = self.pages[self.current]
        pg.rotate = (pg.rotate + 90) % 360
        m, crop = self.mode_choice, self.crop_var.get()
        self._relaunch(lambda: self._process_page(pg, m, crop), "Rotating...")

    def remove(self):
        if self.busy or not self.pages:
            return
        del self.pages[self.current]
        if not self.pages:
            self.pdf_path = None
            self.show("home")
            self._refresh_page()
            return
        self.current = min(self.current, len(self.pages) - 1)
        self._refresh_page()
        self._relaunch(lambda: None, "Creating PDF...")

    def add_pages(self):
        paths = filedialog.askopenfilenames(parent=self.root, filetypes=FILETYPES_ALL)
        if paths:
            self.open_files(list(paths), append=True)

    def save_pdf(self):
        if self.pdf_path:
            self._save_copy(self.pdf_path, self.doc_name + ".pdf")

    def _save_copy(self, src: str, suggested: str):
        dest = filedialog.asksaveasfilename(parent=self.root, defaultextension=".pdf", initialfile=suggested,
                                            filetypes=FILETYPES_PDF)
        if not dest:
            return
        try:
            shutil.copyfile(src, dest)
            self.info("PDF saved.")
        except OSError as e:
            self.info(f"Could not save the PDF: {e}")

    def export_pictures(self):
        """Saves the processed pages as JPG or PNG pictures (one file per page)."""
        imgs = [E.to_pil(p.result.image) for p in self.pages if p.result is not None]
        if not imgs:
            return
        ans = messagebox.askyesnocancel("Save pictures", "Save the pages as JPG (Yes) or PNG (No)?", parent=self.root)
        if ans is None:
            return
        folder = filedialog.askdirectory(parent=self.root, title="Choose a folder for the pictures")
        if not folder:
            return
        fmt, name = ("jpg" if ans else "png"), self.doc_name
        self.run_bg(lambda: pdftools.export_images(imgs, folder, name, fmt),
                    lambda res, err: self.info(f"Could not save the pictures: {err}") if err else
                    self.info(f"Saved {len(res)} picture(s) in:\n{folder}"))

    def _ask_password(self, confirm: bool) -> str | None:
        pw = simpledialog.askstring(APP_NAME, "Password (at least 4 characters):", show="*", parent=self.root)
        if pw is None:
            return None
        if confirm and simpledialog.askstring(APP_NAME, "Type the password again:", show="*", parent=self.root) != pw:
            self.info("The two passwords were different. Nothing was saved.")
            return None
        return pw

    def protect_current(self):
        if not self.pdf_path:
            return
        self._protect_file(self.pdf_path, self.doc_name)

    def _protect_file(self, src: str, name: str):
        pw = self._ask_password(True)
        if not pw:
            return
        dest = filedialog.asksaveasfilename(parent=self.root, defaultextension=".pdf", initialfile=f"{name}_protected.pdf",
                                            filetypes=FILETYPES_PDF)
        if not dest:
            return
        self.run_bg(lambda: pdftools.protect_pdf(src, pw, dest),
                    lambda res, err: self.info(str(err) if isinstance(err, pdftools.PdfToolError) else f"Failed: {err}") if err else
                    self.info("Protected copy saved. Keep the password safe: it cannot be recovered.\n\n" + dest))

    # ---------- settings helpers ----------
    def _paper_mm(self):
        return paper_mm(PAPER_NAMES[self.store.get_int("paper", 0)], self.store.get_int("cw", 210), self.store.get_int("ch", 297))

    def _margin_mm(self) -> int:
        m = self.store.get_int("margin", 5)
        return m if m in MARGINS else 5

    def _jpeg_quality(self) -> int:
        return QUALITIES[max(0, min(2, self.store.get_int("quality", 1)))][1]

    # ---------- print screen ----------
    def _build_print(self):
        t = ui.T()
        b = self._body("print")
        b.rowconfigure(1, weight=1)
        b.columnconfigure(0, weight=1)
        top = self._title(b, "Print", "Check the preview, choose the printer, then print.", back="review", pack=False)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        prev = ui.Card(b, elev=5, radius=16, pad=10)
        prev.grid(row=1, column=0, sticky="nsew", padx=(0, 14))
        self.pv_canvas = tk.Canvas(prev.body, bg=t["surface2"], highlightthickness=0)
        sb = ttk.Scrollbar(prev.body, orient="vertical", command=self.pv_canvas.yview)
        self.pv_canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.pv_canvas.pack(side="left", fill="both", expand=True)
        self.pv_inner = tk.Frame(self.pv_canvas, bg=t["surface2"])
        self.pv_win = self.pv_canvas.create_window((0, 0), window=self.pv_inner, anchor="n")
        self.pv_inner.bind("<Configure>", lambda e: self.pv_canvas.configure(scrollregion=self.pv_canvas.bbox("all")))
        self.pv_canvas.bind("<Configure>", lambda e: self.pv_canvas.coords(self.pv_win, e.width // 2, 0))
        self.pv_canvas.bind("<MouseWheel>", lambda e: self.pv_canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))

        opts = ui.Card(b, elev=5, radius=16, pad=16)
        opts.configure(width=360)
        opts.grid(row=1, column=1, sticky="ns")
        side = opts.body

        def lab(text):
            tk.Label(side, text=text, font=ui.font(10, True), fg=t["muted"], bg=t["surface"]).pack(anchor="w", pady=(8, 2))

        lab("Printer")
        self.cb_printer = ttk.Combobox(side, textvariable=self.pr_printer, state="readonly", width=40)
        self.cb_printer.pack(anchor="w")
        self.cb_printer.bind("<<ComboboxSelected>>", lambda e: self._printer_changed())
        row = tk.Frame(side, bg=t["surface"])
        row.pack(anchor="w", fill="x")
        c1 = tk.Frame(row, bg=t["surface"])
        c1.pack(side="left")
        c2 = tk.Frame(row, bg=t["surface"])
        c2.pack(side="left", padx=18)
        tk.Label(c1, text="Paper size", font=ui.font(10, True), fg=t["muted"], bg=t["surface"]).pack(anchor="w", pady=(8, 2))
        cb = ttk.Combobox(c1, textvariable=self.pr_paper, values=PAPER_NAMES, state="readonly", width=12)
        cb.pack(anchor="w")
        cb.bind("<<ComboboxSelected>>", lambda e: self._refresh_preview())
        tk.Label(c2, text="Copies", font=ui.font(10, True), fg=t["muted"], bg=t["surface"]).pack(anchor="w", pady=(8, 2))
        ttk.Spinbox(c2, from_=1, to=99, textvariable=self.pr_copies, width=6).pack(anchor="w")
        lab("Orientation")
        r2 = tk.Frame(side, bg=t["surface"])
        r2.pack(anchor="w")
        ttk.Radiobutton(r2, text="Portrait", value=False, variable=self.pr_land, command=self._refresh_preview).pack(side="left")
        ttk.Radiobutton(r2, text="Landscape", value=True, variable=self.pr_land, command=self._refresh_preview).pack(side="left", padx=12)
        lab("Margins")
        cb2 = ttk.Combobox(side, textvariable=self.pr_margin, values=[f"{m} mm" for m in MARGINS], state="readonly", width=10)
        cb2.pack(anchor="w")
        cb2.bind("<<ComboboxSelected>>", lambda e: self._refresh_preview())
        ttk.Checkbutton(side, text="Fit to page (no stretching)", variable=self.pr_fit).pack(anchor="w", pady=(10, 0))
        lab("Sides")
        self.cb_duplex = ttk.Combobox(side, textvariable=self.pr_duplex, state="readonly", width=26)
        self.cb_duplex.pack(anchor="w")
        lab("Colour")
        self.cb_color = ttk.Combobox(side, textvariable=self.pr_color, state="readonly", width=18, values=["Black & white", "Colour"])
        self.cb_color.pack(anchor="w")
        ui.Btn3D(side, "Print", self.do_print, "primary", "print", w=220, h=44, size=13).pack(anchor="w", pady=(16, 0))
        tk.Label(side, textvariable=self.pr_note, font=ui.font(9), fg=t["muted"], bg=t["surface"], wraplength=290, justify="left").pack(anchor="w", pady=(4, 0))

    def print_back(self):
        self.show("review" if self.pages else "home")

    def open_print_screen(self):
        if self.pdf_path is None:
            return
        if self.pages:
            self.print_images = [E.to_pil(p.result.image) for p in self.pages if p.result is not None]
        self._setup_print()
        self.show("print")

    def _setup_print(self):
        names, default = printing.list_printers()
        self.cb_printer.configure(values=names)
        self.pr_printer.set(default or "")
        self.pr_paper.set(PAPER_NAMES[self.store.get_int("paper", 0)])
        self.pr_margin.set(f"{self._margin_mm()} mm")
        self.pr_copies.set("1")
        self.pr_fit.set(True)
        first = self.print_images[0] if self.print_images else None
        self.pr_land.set(bool(first and first.width > first.height))
        self.pr_color.set("Black & white" if self.pdf_mono else "Colour")
        self._printer_changed()
        self._refresh_preview()
        self.pr_note.set("Nothing to print." if not self.print_images else
                         "Orientation applies to the whole print job. Duplex and colour options depend on what the "
                         "selected printer supports." + ("" if names else "\n\nNo printer was found. Install or connect a printer in Windows settings."))

    def _printer_changed(self):
        caps = printing.printer_caps(self.pr_printer.get()) if self.pr_printer.get() else {"duplex": False, "color": True}
        opts = ["Single-sided"] + (["Duplex (long edge)", "Duplex (short edge)"] if caps["duplex"] else [])
        self.cb_duplex.configure(values=opts)
        self.pr_duplex.set(opts[0])
        self.cb_color.configure(values=["Black & white", "Colour"] if caps["color"] else ["Black & white"])
        if not caps["color"]:
            self.pr_color.set("Black & white")

    def _refresh_preview(self):
        for w in self.pv_inner.winfo_children():
            w.destroy()
        self._photos = []
        name = self.pr_paper.get() or "A4"
        w_mm, h_mm = paper_mm(name, self.store.get_int("cw", 210), self.store.get_int("ch", 297))
        if self.pr_land.get():
            w_mm, h_mm = h_mm, w_mm
        try:
            margin = int(self.pr_margin.get().split()[0])
        except (ValueError, IndexError):
            margin = 5
        for i, im in enumerate(self.print_images):
            ph = ImageTk.PhotoImage(paper_preview(im, w_mm, h_mm, margin, 340 if not self.pr_land.get() else 480))
            self._photos.append(ph)
            holder = tk.Frame(self.pv_inner, bg=ui.T()["line"])  # thin edge around the sheet
            holder.pack(padx=14, pady=(12, 2))
            tk.Label(holder, image=ph, bd=0).pack(padx=1, pady=1)
            tk.Label(self.pv_inner, text=f"Page {i + 1}", font=ui.font(9), fg=ui.T()["muted"], bg=ui.T()["surface2"]).pack(pady=(0, 6))

    def do_print(self):
        if not self.print_images:
            self.info("Nothing to print.")
            return
        printer = self.pr_printer.get()
        if not printer:
            self.info("No printer was found. Install or connect a printer in Windows settings first.")
            return
        try:
            copies = int(self.pr_copies.get())
            if not 1 <= copies <= 99:
                raise ValueError
        except ValueError:
            self.info("Enter a number of copies between 1 and 99.")
            return
        try:
            margin = int(self.pr_margin.get().split()[0])
        except (ValueError, IndexError):
            margin = 5
        duplex = {"Single-sided": 0, "Duplex (long edge)": 1, "Duplex (short edge)": 2}.get(self.pr_duplex.get(), 0)
        imgs, name = list(self.print_images), self.doc_name
        kw = dict(paper=self.pr_paper.get(), landscape=self.pr_land.get(), duplex=duplex,
                  mono=self.pr_color.get() != "Colour", copies=copies, margin_mm=margin, fit=self.pr_fit.get())
        self.pr_note.set("Sending to printer...")

        def done(_res, err):
            if err is not None:
                self.pr_note.set("")
                self.info(f"Printing failed: {err}")
            else:
                self.pr_note.set(f"Sent {len(imgs)} page(s) x {copies} copy(ies) to {printer}.")

        self.run_bg(lambda: printing.print_images(printer, imgs, name, **kw), done)

    # ---------- recents ----------
    def _build_recents(self):
        t = ui.T()
        b = self._body("recents")
        b.rowconfigure(1, weight=1)
        b.columnconfigure(0, weight=1)
        self._title(b, "Documents", "Everything you scanned, newest first.", pack=False).grid(row=0, column=0, sticky="ew")
        card = ui.Card(b, elev=5, radius=16, pad=10)
        card.grid(row=1, column=0, sticky="nsew")
        cols = ("name", "date", "pages", "mode")
        self.tree = ttk.Treeview(card.body, columns=cols, show="headings", selectmode="browse")
        for c, tx, w in [("name", "Name", 300), ("date", "Date", 170), ("pages", "Pages", 70), ("mode", "Look", 170)]:
            self.tree.heading(c, text=tx)
            self.tree.column(c, width=w)
        sb = ttk.Scrollbar(card.body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.recent_open())
        btns = tk.Frame(b, bg=t["bg"])
        btns.grid(row=2, column=0, sticky="w", pady=(10, 0))
        for text, cmd, kind, icon in [("Print", self.recent_print, "primary", "print"), ("Open", self.recent_open, "secondary", "pdf"),
                                      ("Save as...", self.recent_save, "secondary", "save"), ("Password", self.recent_protect, "secondary", "lock"),
                                      ("Delete", self.recent_delete, "danger", "trash")]:
            ui.Btn3D(btns, text, cmd, kind, icon, h=38, size=11).pack(side="left")
        self._recent_rows: dict[str, DocEntry] = {}

    def show_recents(self):
        self._load_recents()
        self.show("recents")

    def _load_recents(self):
        self.tree.delete(*self.tree.get_children())
        self._recent_rows = {}
        for e in self.store.list_docs():
            iid = self.tree.insert("", "end", values=(e.name, time.strftime("%Y-%m-%d  %H:%M", time.localtime(e.created)),
                                                      e.pages, E.MODE_NAMES.get(e.mode, "")))
            self._recent_rows[iid] = e

    def _selected(self) -> DocEntry | None:
        sel = self.tree.selection()
        if not sel:
            self.info("Select a document in the list first.")
            return None
        e = self._recent_rows.get(sel[0])
        if e and not os.path.exists(e.pdf):
            self.info("This file no longer exists.")
            return None
        return e

    def recent_print(self):
        e = self._selected()
        if not e:
            return

        def done(imgs, err):
            if err is not None:
                self.info(f"Could not open the document: {err}")
                return
            self.pages.clear()
            self.print_images = imgs
            self.pdf_path, self.pdf_pages, self.pdf_mono, self.doc_name = e.pdf, e.pages, e.mode in (E.MODE_BW, E.MODE_SAVER, E.MODE_GRAY), e.name
            self._setup_print()
            self.show("print")

        self.run_bg(lambda: render_pdf_pages(e.pdf), done)

    def recent_open(self):
        e = self._selected()
        if not e:
            return
        try:
            if sys.platform == "win32":
                os.startfile(e.pdf)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", e.pdf])
        except Exception as ex:
            self.info(f"Could not open the PDF: {ex}")

    def recent_save(self):
        e = self._selected()
        if e:
            self._save_copy(e.pdf, e.name + ".pdf")

    def recent_protect(self):
        e = self._selected()
        if e:
            self._protect_file(e.pdf, e.name)

    def recent_delete(self):
        e = self._selected()
        if e and messagebox.askokcancel(APP_NAME, f"Delete '{e.name}' from this app?", parent=self.root):
            self.store.delete_doc(e)
            self._load_recents()

    # ---------- PDF tools ----------
    def _build_tools(self):
        t = ui.T()
        b = self._body("tools")
        self._title(b, "PDF tools", "Work on any PDF. Your original files are never changed.")
        items = [
            ("Merge PDFs", "Join several files into one", "merge", "accent", self.tool_merge),
            ("Extract pages", "Keep only the pages you pick", "pdf", "rose", self.tool_extract),
            ("Add password", "Encrypt a PDF (AES-256)", "lock", "navy", self.tool_protect),
            ("Remove password", "Make an unlocked copy", "unlock", "amber", self.tool_unlock),
            ("PDF to pictures", "Save every page as JPG or PNG", "export", "violet", self.tool_to_pictures),
            ("Pictures to PDF", "Scan and join photos", "image", "sky", lambda: self._pick(FILETYPES_IMG)),
        ]
        ui.TileGrid(b, items).pack(fill="both", expand=True)

    def _pick_pdf(self, multiple: bool = False):
        if multiple:
            return list(filedialog.askopenfilenames(parent=self.root, filetypes=FILETYPES_PDF, title="Choose PDF files"))
        p = filedialog.askopenfilename(parent=self.root, filetypes=FILETYPES_PDF, title="Choose a PDF")
        return p or None

    def _tool_run(self, work, ok_text):
        def done(res, err):
            if err is not None:
                self.info(str(err) if isinstance(err, pdftools.PdfToolError) else f"Failed: {err}")
            else:
                self.info(ok_text(res))

        self.run_bg(work, done)

    def tool_merge(self):
        paths = self._pick_pdf(True)
        if not paths:
            return
        if len(paths) < 2:
            self.info("Choose at least two PDF files (hold Ctrl to select several).")
            return
        out = filedialog.asksaveasfilename(parent=self.root, defaultextension=".pdf", initialfile="Merged.pdf", filetypes=FILETYPES_PDF)
        if out:
            self._tool_run(lambda: pdftools.merge_pdfs(paths, out), lambda n: f"Merged into one PDF with {n} pages.\n\n{out}")

    def tool_extract(self):
        p = self._pick_pdf()
        if not p:
            return
        rng = simpledialog.askstring(APP_NAME, "Pages to keep, for example 1-3,5:", parent=self.root)
        if not rng:
            return
        out = filedialog.asksaveasfilename(parent=self.root, defaultextension=".pdf", initialfile="Extract.pdf", filetypes=FILETYPES_PDF)
        if out:
            self._tool_run(lambda: pdftools.extract_pages(p, rng, out), lambda n: f"Saved {n} page(s).\n\n{out}")

    def tool_protect(self):
        p = self._pick_pdf()
        if p:
            self._protect_file(p, os.path.splitext(os.path.basename(p))[0])

    def tool_unlock(self):
        p = self._pick_pdf()
        if not p:
            return
        pw = simpledialog.askstring(APP_NAME, "Current password of this PDF:", show="*", parent=self.root)
        if not pw:
            return
        out = filedialog.asksaveasfilename(parent=self.root, defaultextension=".pdf", initialfile="Unlocked.pdf", filetypes=FILETYPES_PDF)
        if out:
            self._tool_run(lambda: pdftools.unlock_pdf(p, pw, out), lambda n: f"Unlocked copy saved ({n} pages).\n\n{out}")

    def tool_to_pictures(self):
        p = self._pick_pdf()
        if not p:
            return
        ans = messagebox.askyesnocancel("Save pictures", "Save the pages as JPG (Yes) or PNG (No)?", parent=self.root)
        if ans is None:
            return
        folder = filedialog.askdirectory(parent=self.root, title="Choose a folder for the pictures")
        if not folder:
            return
        base, fmt = os.path.splitext(os.path.basename(p))[0], ("jpg" if ans else "png")
        self._tool_run(lambda: pdftools.export_images(render_pdf_pages(p), folder, base, fmt),
                       lambda res: f"Saved {len(res)} picture(s) in:\n{folder}")

    # ---------- settings ----------
    def _build_settings(self):
        t = ui.T()
        b = self._body("settings")
        b.columnconfigure(0, weight=1)
        b.columnconfigure(1, weight=1)
        b.rowconfigure(1, weight=1)
        self._title(b, "Settings", "Make the app yours.", pack=False).grid(row=0, column=0, columnspan=2, sticky="ew")

        left = ui.Card(b, elev=5, radius=16, pad=18)
        left.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        right = ui.Card(b, elev=5, radius=16, pad=18)
        right.grid(row=1, column=1, sticky="nsew", padx=(10, 0))
        lf, rf = left.body, right.body

        def lab(parent, text):
            tk.Label(parent, text=text, font=ui.font(10, True), fg=t["muted"], bg=t["surface"]).pack(anchor="w", pady=(12, 3))

        lab(lf, "Appearance")
        ui.Chips(lf, [("Light", 0), ("Dark", 1)], self.theme_var, self._theme_choice, w=110).pack(anchor="w")
        lab(lf, "Default paper size")
        cb = ttk.Combobox(lf, textvariable=self.set_paper_var, values=PAPER_NAMES, state="readonly", width=12)
        cb.pack(anchor="w")
        cb.bind("<<ComboboxSelected>>", lambda e: self._settings_paper())
        row = tk.Frame(lf, bg=t["surface"])
        row.pack(anchor="w", pady=6)
        tk.Label(row, text="Custom width mm", fg=t["text"], bg=t["surface"], font=ui.font(10)).pack(side="left")
        ttk.Entry(row, textvariable=self.cw_var, width=6).pack(side="left", padx=(4, 14))
        tk.Label(row, text="height mm", fg=t["text"], bg=t["surface"], font=ui.font(10)).pack(side="left")
        ttk.Entry(row, textvariable=self.ch_var, width=6).pack(side="left", padx=4)
        ui.Btn3D(row, "Apply", self._settings_custom, "secondary", h=32, size=10, w=70).pack(side="left", padx=4)
        lab(lf, "Page margin")
        cb2 = ttk.Combobox(lf, textvariable=self.set_margin_var, values=[f"{m} mm" for m in MARGINS], state="readonly", width=8)
        cb2.pack(anchor="w")
        cb2.bind("<<ComboboxSelected>>", lambda e: self.store.set("margin", int(self.set_margin_var.get().split()[0])))
        lab(lf, "PDF quality (colour pages)")
        cb3 = ttk.Combobox(lf, textvariable=self.set_q_var, values=[q[0] for q in QUALITIES], state="readonly", width=12)
        cb3.pack(anchor="w")
        cb3.bind("<<ComboboxSelected>>", lambda e: self.store.set("quality", [q[0] for q in QUALITIES].index(self.set_q_var.get())))
        ttk.Checkbutton(lf, text="Detect and crop the page automatically", variable=self.crop_var,
                        command=lambda: self.store.set("crop", int(self.crop_var.get()))).pack(anchor="w", pady=(16, 0))

        lab(rf, "Privacy")
        tk.Label(rf, fg=t["text"], bg=t["surface"], font=ui.font(10), wraplength=380, justify="left",
                 text="All scanning happens on this computer. The app makes no network connections, has no ads and "
                      "needs no account. Your original files are never changed; processed PDFs are stored separately "
                      "in your user profile (AppData\\Local\\SmartScanPrint).").pack(anchor="w")
        ui.Btn3D(rf, "Delete history and stored files", self.clear_all, "danger", "trash", h=38, size=11).pack(anchor="w", pady=(12, 0))
        lab(rf, "About")
        tk.Label(rf, text=f"{APP_NAME}  {VERSION}", fg=t["text"], bg=t["surface"], font=ui.font(12, True)).pack(anchor="w")
        tk.Label(rf, text=f"Developed by {AUTHOR}", fg=t["accent"], bg=t["surface"], font=ui.font(12, True)).pack(anchor="w", pady=(2, 0))
        tk.Label(rf, text="Image engine: OpenCV.  PDF: pypdf and PyMuPDF.  All open source.", fg=t["muted"], bg=t["surface"],
                 font=ui.font(9), wraplength=380, justify="left").pack(anchor="w", pady=(8, 0))

    def _theme_choice(self, val: int):
        self.theme_var.set(val)
        self.store.set("dark", val)
        ui.set_theme("dark" if val else "light")
        self._build_all("settings")

    def _settings_paper(self):
        name = self.set_paper_var.get()
        self.store.set("paper", PAPER_NAMES.index(name))
        self.paper_var.set(name)

    def _settings_custom(self):
        try:
            self.store.set("cw", max(50, min(1200, int(self.cw_var.get()))))
            self.store.set("ch", max(50, min(1200, int(self.ch_var.get()))))
            self.info("Custom size saved. Choose 'Custom' as the paper size to use it.")
        except ValueError:
            self.info("Enter the width and height in millimetres, for example 210 and 297.")

    def clear_all(self):
        if not messagebox.askokcancel("Delete everything?", "This removes the document history, generated PDFs and "
                                      "stored copies of scanned images from this app. Files you saved elsewhere are "
                                      "not affected.", parent=self.root):
            return
        self.pages.clear()
        self.pdf_path = None
        self.store.clear_everything()
        self._refresh_page()
        self.info("History and all stored files were deleted.")
