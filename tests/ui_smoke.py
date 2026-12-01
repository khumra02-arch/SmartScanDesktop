"""Headless smoke test of the UI code: replaces tkinter/ImageTk with permissive stubs so every screen is built and the
main flows (open image, change look, move page, export, protect, tools) run end to end. It checks the wiring
(names, arguments, geometry-manager conflicts are NOT detected); it cannot judge how the window looks.
Run on a machine without a display:  python tests/ui_smoke.py"""
import os, sys, types, tempfile, time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()


class W:
    """Accepts any construction, attribute and call."""
    _vars = {}

    def __init__(self, *a, **k):
        # real tkinter keeps the widget path in self._w / the name in self._name: user code must not use them
        for reserved in ("_w", "_name", "tk", "children", "widgetName"):
            assert reserved not in self.__dict__, f"{type(self).__name__} set reserved tkinter attribute {reserved} before __init__"
        object.__setattr__(self, "_w", ".w")
        self._kw = dict(k)
        self.master = a[0] if a else None

    def __getattr__(self, n):
        if n.startswith("__"):
            raise AttributeError(n)
        return lambda *a, **k: ([] if n in ("winfo_children", "get_children", "selection") else (100 if n.startswith("winfo_") else None))

    def __setattr__(self, n, v):
        if n in ("_w", "_name", "tk", "children", "widgetName") and n in self.__dict__:
            raise AssertionError(f"{type(self).__name__} overwrote reserved tkinter attribute {n}")
        object.__setattr__(self, n, v)

    def cget(self, k):
        return "#ffffff"

    def after(self, ms, fn=None, *a):
        return "id"

    def configure(self, *a, **k):
        self._kw.update(k)

    config = configure


class Var:
    def __init__(self, master=None, value=None):
        self.v = value

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


tk = types.ModuleType("tkinter")
for n in ("Tk", "Frame", "Label", "Canvas", "Misc", "Toplevel", "Entry", "Button"):
    setattr(tk, n, type(n, (W,), {}))
tk.StringVar = tk.IntVar = tk.BooleanVar = Var
tk.TclError = type("TclError", (Exception,), {})
ttk = types.ModuleType("tkinter.ttk")
for n in ("Style", "Combobox", "Scrollbar", "Progressbar", "Treeview", "Spinbox", "Entry", "Checkbutton", "Radiobutton", "Frame", "Label"):
    setattr(ttk, n, type(n, (W,), {}))
msgs = []
mb = types.ModuleType("tkinter.messagebox")
mb.showinfo = lambda *a, **k: msgs.append(a[1] if len(a) > 1 else "")
mb.askokcancel = lambda *a, **k: True
mb.askyesnocancel = lambda *a, **k: True
fd = types.ModuleType("tkinter.filedialog")
sd = types.ModuleType("tkinter.simpledialog")
tk.ttk, tk.messagebox, tk.filedialog, tk.simpledialog = ttk, mb, fd, sd
for name, m in (("tkinter", tk), ("tkinter.ttk", ttk), ("tkinter.messagebox", mb), ("tkinter.filedialog", fd), ("tkinter.simpledialog", sd)):
    sys.modules[name] = m
import PIL.ImageTk as _it
_it.PhotoImage = lambda *a, **k: W()

from smartscan import app as A, pdftools
from smartscan import engine as E

D = os.path.join(os.path.dirname(__file__), "data")
root = tk.Tk()
app = A.App(root)
app.post = lambda fn: fn()                      # run UI callbacks inline
app.run_bg = lambda work, done=None: (lambda r: done(*r) if done else None)((lambda: (work(), None))())


def waitq():
    for _ in range(400):
        while not app._q.empty():
            app._q.get_nowait()()
        if not app.busy:
            return
        time.sleep(0.05)
    raise AssertionError("still busy")


# 1. every screen built, theme switch rebuilds
for scr in ("home", "review", "print", "recents", "tools", "settings"):
    app.show(scr)
app._theme_choice(1); app._theme_choice(0)

# 2. open two photos, pages and thumbnails are produced
app.run_bg = A.App.run_bg.__get__(app)           # real background threads for the processing path
app.open_files([os.path.join(D, "photo_normal.jpg"), os.path.join(D, "photo_rot_shadow.jpg")])
waitq()
assert len(app.pages) == 2 and all(p.result is not None for p in app.pages), app.pages
assert app.pdf_path and os.path.exists(app.pdf_path)

# 3. change look, rotate, move page, remove
app.mode_var.set(E.MODE_BW); app.on_chip(E.MODE_BW); waitq()
app.rotate(); waitq()
first = app.pages[0].name
app.move_page(1); waitq()
assert app.pages[1].name == first and app.current == 1
app.select_page(0)
app.open_print_screen()
assert app.print_images
app.remove(); waitq()
assert len(app.pages) == 1

# 4. export pictures + protect (dialogs answered by stubs)
out = tempfile.mkdtemp()
fd.askdirectory = lambda **k: out
app.run_bg = lambda work, done=None: (lambda r: done(*r) if done else None)((lambda: (work(), None))())
app.export_pictures()
assert any(f.endswith(".jpg") for f in os.listdir(out)), os.listdir(out)
sd.askstring = lambda *a, **k: "s3cret"
dest = os.path.join(out, "p.pdf")
fd.asksaveasfilename = lambda **k: dest
app.protect_current()
from pypdf import PdfReader
assert PdfReader(dest).is_encrypted, msgs

# 5. tools
fd.askopenfilename = lambda **k: app.pdf_path
fd.askopenfilenames = lambda **k: [app.pdf_path, app.pdf_path]
m = os.path.join(out, "m.pdf")
fd.asksaveasfilename = lambda **k: m
app.tool_merge()
assert len(PdfReader(m).pages) == 2
sd.askstring = lambda *a, **k: "1"
fd.asksaveasfilename = lambda **k: os.path.join(out, "x.pdf")
app.tool_extract()
assert os.path.exists(os.path.join(out, "x.pdf"))
print("PASS ui_smoke (wiring only; layout needs a real Windows run)")
