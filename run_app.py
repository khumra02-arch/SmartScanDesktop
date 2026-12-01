"""Entry point: SmartScanPrint.exe [files...]. Single instance; later launches hand their files to the open window."""
import os
import sys
import time

from smartscan.store import inbox_dir


def _forward(paths):
    inbox_dir().mkdir(parents=True, exist_ok=True)
    f = inbox_dir() / f"{int(time.time() * 1000)}.txt"
    f.write_text("\n".join(os.path.abspath(p) for p in paths), encoding="utf-8")


def _already_running() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    ctypes.windll.kernel32.CreateMutexW(None, False, "SmartScanPrint.SingleInstance")
    return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def main():
    files = [a for a in sys.argv[1:] if not a.startswith("-") and os.path.exists(a)]
    if _already_running():
        if files:
            _forward(files)
        return
    import tkinter as tk
    from smartscan.app import App
    root = tk.Tk()
    app = App(root)
    if files:
        root.after(300, lambda: app.open_files([os.path.abspath(f) for f in files]))
    root.mainloop()


if __name__ == "__main__":
    main()
