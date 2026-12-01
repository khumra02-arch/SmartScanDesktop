"""Local storage: settings and document history in SQLite under %LOCALAPPDATA%\\SmartScanPrint."""
from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path


def data_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    p = Path(base) / "SmartScanPrint"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _sub(name: str) -> Path:
    p = data_root() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


docs_dir = lambda: _sub("docs")
originals_dir = lambda: _sub("originals")
inbox_dir = lambda: _sub("inbox")


@dataclass
class DocEntry:
    id: int
    name: str
    pdf: str
    pages: int
    mode: int
    created: float


class Store:
    def __init__(self, path: str | None = None):
        self.path = path or str(data_root() / "history.db")
        with self._c() as c:
            c.execute("CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                      "pdf TEXT NOT NULL, pages INTEGER NOT NULL, mode INTEGER NOT NULL, created REAL NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT NOT NULL)")

    def _c(self):
        return sqlite3.connect(self.path)

    def get(self, key: str, default: str) -> str:
        with self._c() as c:
            r = c.execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
        return r[0] if r else default

    def get_int(self, key: str, default: int) -> int:
        try:
            return int(self.get(key, str(default)))
        except ValueError:
            return default

    def set(self, key: str, value) -> None:
        with self._c() as c:
            c.execute("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, str(value)))

    def upsert_doc(self, doc_id: int, name: str, pdf: str, pages: int, mode: int) -> int:
        with self._c() as c:
            if doc_id >= 0:
                c.execute("UPDATE docs SET name=?,pdf=?,pages=?,mode=? WHERE id=?", (name, pdf, pages, mode, doc_id))
                return doc_id
            cur = c.execute("INSERT INTO docs(name,pdf,pages,mode,created) VALUES(?,?,?,?,?)",
                            (name, pdf, pages, mode, time.time()))
            return int(cur.lastrowid)

    def list_docs(self) -> list[DocEntry]:
        with self._c() as c:
            rows = c.execute("SELECT id,name,pdf,pages,mode,created FROM docs ORDER BY id DESC LIMIT 200").fetchall()
        return [DocEntry(*r) for r in rows]

    def delete_doc(self, e: DocEntry) -> None:
        try:
            os.remove(e.pdf)
        except OSError:
            pass
        with self._c() as c:
            c.execute("DELETE FROM docs WHERE id=?", (e.id,))

    def clear_everything(self) -> None:
        """Deletes history, generated PDFs and stored copies of the originals."""
        with self._c() as c:
            c.execute("DELETE FROM docs")
        for d in (docs_dir(), originals_dir()):
            for f in d.iterdir():
                try:
                    f.unlink()
                except OSError:
                    pass
