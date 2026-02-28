"""SQLite schema and CRUD operations."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional


SCHEMA = """
CREATE TABLE IF NOT EXISTS municipalities (
    obec_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY,
    municipality_id INTEGER NOT NULL REFERENCES municipalities(obec_id),
    signature TEXT NOT NULL,
    book_type TEXT,  -- N, O, Z, mixed, index
    year_from INTEGER,
    year_to INTEGER,
    parish TEXT,
    page_count INTEGER DEFAULT 0,
    villages_count INTEGER DEFAULT 1,
    detail_url TEXT NOT NULL,
    UNIQUE(detail_url)
);

CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id),
    page_number INTEGER NOT NULL,
    jp2_path TEXT NOT NULL,
    dzi_url TEXT,
    status TEXT NOT NULL DEFAULT 'pending',  -- pending, downloading, done, error
    file_path TEXT,
    sha256 TEXT,
    width INTEGER,
    height INTEGER,
    error_msg TEXT,
    UNIQUE(book_id, page_number)
);

CREATE TABLE IF NOT EXISTS sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL DEFAULT (datetime('now')),
    municipality_id INTEGER,
    action TEXT NOT NULL,
    details TEXT
);

CREATE INDEX IF NOT EXISTS idx_pages_status ON pages(status);
CREATE INDEX IF NOT EXISTS idx_pages_book ON pages(book_id);
CREATE INDEX IF NOT EXISTS idx_books_municipality ON books(municipality_id);
"""


@dataclass
class BookRow:
    id: int
    municipality_id: int
    signature: str
    book_type: Optional[str]
    year_from: Optional[int]
    year_to: Optional[int]
    parish: Optional[str]
    page_count: int
    villages_count: int
    detail_url: str


@dataclass
class PageRow:
    id: int
    book_id: int
    page_number: int
    jp2_path: str
    dzi_url: Optional[str]
    status: str
    file_path: Optional[str]
    sha256: Optional[str]
    width: Optional[int]
    height: Optional[int]
    error_msg: Optional[str]


class Database:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self):
        """Add columns that may be missing from older DBs."""
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(pages)").fetchall()}
        if "dzi_url" not in cols:
            self.conn.execute("ALTER TABLE pages ADD COLUMN dzi_url TEXT")
        book_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(books)").fetchall()}
        if "villages_count" not in book_cols:
            self.conn.execute("ALTER TABLE books ADD COLUMN villages_count INTEGER DEFAULT 1")

    def close(self):
        self.conn.close()

    # --- Municipalities ---

    def upsert_municipality(self, obec_id: int, name: str):
        self.conn.execute(
            "INSERT INTO municipalities (obec_id, name) VALUES (?, ?) "
            "ON CONFLICT(obec_id) DO UPDATE SET name=excluded.name",
            (obec_id, name),
        )
        self.conn.commit()

    def get_municipalities(self) -> List[tuple]:
        return self.conn.execute(
            "SELECT obec_id, name FROM municipalities ORDER BY name"
        ).fetchall()

    # --- Books ---

    def upsert_book(
        self,
        book_id: int,
        municipality_id: int,
        signature: str,
        book_type: Optional[str],
        year_from: Optional[int],
        year_to: Optional[int],
        parish: Optional[str],
        page_count: int,
        villages_count: int,
        detail_url: str,
    ) -> bool:
        """Insert or update a book. Returns True if this was a new book."""
        cur = self.conn.execute("SELECT id FROM books WHERE id=?", (book_id,))
        existing = cur.fetchone()
        self.conn.execute(
            """INSERT INTO books (id, municipality_id, signature, book_type,
               year_from, year_to, parish, page_count, villages_count, detail_url)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
               signature=excluded.signature,
               book_type=excluded.book_type,
               year_from=excluded.year_from,
               year_to=excluded.year_to,
               parish=excluded.parish,
               page_count=excluded.page_count,
               villages_count=excluded.villages_count,
               detail_url=excluded.detail_url""",
            (book_id, municipality_id, signature, book_type, year_from, year_to,
             parish, page_count, villages_count, detail_url),
        )
        self.conn.commit()
        return existing is None

    def get_books(self, municipality_id: Optional[int] = None) -> List[BookRow]:
        if municipality_id is not None:
            rows = self.conn.execute(
                "SELECT id, municipality_id, signature, book_type, year_from, year_to, "
                "parish, page_count, villages_count, detail_url FROM books WHERE municipality_id=? ORDER BY signature",
                (municipality_id,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT id, municipality_id, signature, book_type, year_from, year_to, "
                "parish, page_count, villages_count, detail_url FROM books ORDER BY municipality_id, signature"
            ).fetchall()
        return [BookRow(*r) for r in rows]

    def get_book(self, book_id: int) -> Optional[BookRow]:
        row = self.conn.execute(
            "SELECT id, municipality_id, signature, book_type, year_from, year_to, "
            "parish, page_count, villages_count, detail_url FROM books WHERE id=?",
            (book_id,),
        ).fetchone()
        return BookRow(*row) if row else None

    # --- Pages ---

    def upsert_page(self, book_id: int, page_number: int, jp2_path: str,
                    dzi_url: Optional[str] = None) -> bool:
        """Insert page if not exists. Returns True if new."""
        cur = self.conn.execute(
            "SELECT id FROM pages WHERE book_id=? AND page_number=?",
            (book_id, page_number),
        )
        existing = cur.fetchone()
        if existing:
            # Update dzi_url if we have it now but didn't before
            if dzi_url:
                self.conn.execute(
                    "UPDATE pages SET dzi_url=? WHERE book_id=? AND page_number=? AND dzi_url IS NULL",
                    (dzi_url, book_id, page_number),
                )
                self.conn.commit()
            return False
        self.conn.execute(
            "INSERT INTO pages (book_id, page_number, jp2_path, dzi_url) VALUES (?, ?, ?, ?)",
            (book_id, page_number, jp2_path, dzi_url),
        )
        self.conn.commit()
        return True

    def update_page_status(
        self,
        book_id: int,
        page_number: int,
        status: str,
        file_path: Optional[str] = None,
        sha256: Optional[str] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        error_msg: Optional[str] = None,
    ):
        self.conn.execute(
            """UPDATE pages SET status=?, file_path=?, sha256=?, width=?, height=?, error_msg=?
               WHERE book_id=? AND page_number=?""",
            (status, file_path, sha256, width, height, error_msg, book_id, page_number),
        )
        self.conn.commit()

    def get_pending_pages(self, book_id: Optional[int] = None, limit: Optional[int] = None) -> List[PageRow]:
        sql = (
            "SELECT p.id, p.book_id, p.page_number, p.jp2_path, p.dzi_url, p.status, "
            "p.file_path, p.sha256, p.width, p.height, p.error_msg "
            "FROM pages p WHERE p.status IN ('pending', 'error')"
        )
        params: list = []
        if book_id is not None:
            sql += " AND p.book_id=?"
            params.append(book_id)
        sql += " ORDER BY p.book_id, p.page_number"
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return [PageRow(*r) for r in self.conn.execute(sql, params).fetchall()]

    def get_page(self, book_id: int, page_number: int) -> Optional[PageRow]:
        """Get a single page by book_id and page_number."""
        row = self.conn.execute(
            "SELECT id, book_id, page_number, jp2_path, dzi_url, status, "
            "file_path, sha256, width, height, error_msg "
            "FROM pages WHERE book_id=? AND page_number=?",
            (book_id, page_number),
        ).fetchone()
        return PageRow(*row) if row else None

    def get_error_pages(self, limit: Optional[int] = None) -> List[PageRow]:
        sql = (
            "SELECT id, book_id, page_number, jp2_path, dzi_url, status, "
            "file_path, sha256, width, height, error_msg "
            "FROM pages WHERE status='error' ORDER BY book_id, page_number"
        )
        params: list = []
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return [PageRow(*r) for r in self.conn.execute(sql, params).fetchall()]

    def get_page_stats(self, municipality_id: Optional[int] = None) -> dict:
        """Return page count stats by status."""
        sql = """
            SELECT p.status, COUNT(*)
            FROM pages p
            JOIN books b ON p.book_id = b.id
        """
        params: list = []
        if municipality_id is not None:
            sql += " WHERE b.municipality_id=?"
            params.append(municipality_id)
        sql += " GROUP BY p.status"
        result = {"pending": 0, "downloading": 0, "done": 0, "error": 0, "total": 0}
        for status, count in self.conn.execute(sql, params).fetchall():
            result[status] = count
            result["total"] += count
        return result

    def get_book_stats(self, municipality_id: Optional[int] = None) -> List[dict]:
        """Return per-book stats."""
        sql = """
            SELECT b.id, b.signature, b.book_type, b.year_from, b.year_to,
                   b.page_count, b.villages_count,
                   SUM(CASE WHEN p.status='done' THEN 1 ELSE 0 END) as done,
                   SUM(CASE WHEN p.status='pending' THEN 1 ELSE 0 END) as pending,
                   SUM(CASE WHEN p.status='error' THEN 1 ELSE 0 END) as errors,
                   COUNT(p.id) as total_pages,
                   m.name as municipality_name
            FROM books b
            LEFT JOIN pages p ON p.book_id = b.id
            JOIN municipalities m ON b.municipality_id = m.obec_id
        """
        params: list = []
        if municipality_id is not None:
            sql += " WHERE b.municipality_id=?"
            params.append(municipality_id)
        sql += " GROUP BY b.id ORDER BY m.name, b.signature"
        rows = self.conn.execute(sql, params).fetchall()
        return [
            {
                "book_id": r[0], "signature": r[1], "book_type": r[2],
                "year_from": r[3], "year_to": r[4], "page_count": r[5],
                "villages_count": r[6] or 1,
                "done": r[7] or 0, "pending": r[8] or 0, "errors": r[9] or 0,
                "total_pages": r[10] or 0, "municipality_name": r[11],
            }
            for r in rows
        ]

    def get_today_download_count(self) -> int:
        """Count pages downloaded (status='done') today based on sync_log."""
        row = self.conn.execute(
            "SELECT COALESCE(SUM(CAST(SUBSTR(details, 12, INSTR(details, ',')-12) AS INTEGER)), 0) "
            "FROM sync_log WHERE action='download' AND date(timestamp)=date('now')"
        ).fetchone()
        return row[0] if row else 0

    def get_last_block_time(self) -> Optional[str]:
        """Get timestamp of the last block_detected event."""
        row = self.conn.execute(
            "SELECT timestamp FROM sync_log WHERE action='block_detected' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None

    def reset_error_pages(self) -> int:
        """Reset all error pages back to pending. Returns count."""
        cur = self.conn.execute(
            "UPDATE pages SET status='pending', error_msg=NULL WHERE status='error'"
        )
        self.conn.commit()
        return cur.rowcount

    def reset_stuck_downloading(self) -> int:
        """Reset pages stuck in 'downloading' back to pending. Returns count."""
        cur = self.conn.execute(
            "UPDATE pages SET status='pending' WHERE status='downloading'"
        )
        self.conn.commit()
        return cur.rowcount

    # --- Sync log ---

    def log_sync(self, municipality_id: Optional[int], action: str, details: str):
        self.conn.execute(
            "INSERT INTO sync_log (municipality_id, action, details) VALUES (?, ?, ?)",
            (municipality_id, action, details),
        )
        self.conn.commit()
