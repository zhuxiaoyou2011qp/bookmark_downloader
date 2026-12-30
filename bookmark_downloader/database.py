from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .bookmarks import Bookmark
from .utils import iso_now, short_error

SCHEMA = """
CREATE TABLE IF NOT EXISTS DownTable (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL DEFAULT '',
    folder TEXT NOT NULL DEFAULT '',
    add_date INTEGER,
    source_file TEXT NOT NULL DEFAULT '',
    imported_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS DeadTable (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL DEFAULT '',
    folder TEXT NOT NULL DEFAULT '',
    add_date INTEGER,
    source_file TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    has_video INTEGER NOT NULL DEFAULT 0,
    video_count INTEGER NOT NULL DEFAULT 0,
    videos_json TEXT NOT NULL DEFAULT '[]',
    reason TEXT,
    final_url TEXT,
    page_title TEXT,
    finished_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS FaultTable (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL DEFAULT '',
    folder TEXT NOT NULL DEFAULT '',
    add_date INTEGER,
    source_file TEXT NOT NULL DEFAULT '',
    status_code INTEGER,
    reason TEXT,
    final_url TEXT,
    page_title TEXT,
    fault_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


@dataclass
class ImportResult:
    total: int = 0
    added: int = 0
    skipped_downloaded: int = 0
    skipped_pending: int = 0
    skipped_fault: int = 0
    skipped_unsupported: int = 0


class Database:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ------------------------------------------------------------------ import
    def import_bookmarks(self, bookmarks: Iterable[Bookmark], source_file: str) -> ImportResult:
        items = list(bookmarks)
        result = ImportResult(total=len(items))
        now = iso_now()

        with self.conn:
            existing_down = {row[0] for row in self.conn.execute("SELECT url FROM DownTable")}
            existing_dead = {row[0] for row in self.conn.execute("SELECT url FROM DeadTable")}
            existing_fault = {row[0] for row in self.conn.execute("SELECT url FROM FaultTable")}

            for item in items:
                url = item.url.strip()
                if not url or not item.is_http:
                    result.skipped_unsupported += 1
                    continue

                # These checks are deliberately done in this order so a URL in
                # the downloaded table is never put back into the pending table.
                if url in existing_dead:
                    result.skipped_downloaded += 1
                    continue
                if url in existing_down:
                    result.skipped_pending += 1
                    continue
                if url in existing_fault:
                    result.skipped_fault += 1
                    continue

                self.conn.execute(
                    """
                    INSERT INTO DownTable
                        (url, title, folder, add_date, source_file, imported_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        url,
                        item.title,
                        item.folder,
                        item.add_date,
                        source_file,
                        now,
                        now,
                    ),
                )
                existing_down.add(url)
                result.added += 1

        return result

    # ---------------------------------------------------------------- pending
    def pending(self, limit: Optional[int] = None) -> List[sqlite3.Row]:
        sql = "SELECT * FROM DownTable ORDER BY id"
        params: tuple = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (limit,)
        return list(self.conn.execute(sql, params))

    def counts(self) -> Dict[str, int]:
        def scalar(sql: str) -> int:
            row = self.conn.execute(sql).fetchone()
            return int(row[0]) if row is not None else 0

        return {
            "pending": scalar("SELECT COUNT(*) FROM DownTable"),
            "dead": scalar("SELECT COUNT(*) FROM DeadTable"),
            "dead_downloaded": scalar(
                "SELECT COUNT(*) FROM DeadTable WHERE has_video = 1"
            ),
            "dead_no_video": scalar(
                "SELECT COUNT(*) FROM DeadTable WHERE has_video = 0"
            ),
            "videos": scalar("SELECT COALESCE(SUM(video_count), 0) FROM DeadTable"),
            "fault": scalar("SELECT COUNT(*) FROM FaultTable"),
        }

    # ------------------------------------------------------------- transitions
    def record_failure(self, url: str, error: str) -> None:
        now = iso_now()
        with self.conn:
            self.conn.execute(
                """
                UPDATE DownTable
                   SET attempts = attempts + 1,
                       last_error = ?,
                       updated_at = ?
                 WHERE url = ?
                """,
                (short_error(error, 2000), now, url),
            )

    def mark_downloaded(
        self,
        row: sqlite3.Row,
        videos: List[dict],
        final_url: Optional[str],
        page_title: Optional[str],
        reason: Optional[str] = None,
    ) -> None:
        now = iso_now()
        warnings_json = json.dumps(videos, ensure_ascii=False)
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO DeadTable
                    (url, title, folder, add_date, source_file, status,
                     has_video, video_count, videos_json, reason, final_url,
                     page_title, finished_at, created_at)
                VALUES (?, ?, ?, ?, ?, 'downloaded', 1, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["url"],
                    row["title"],
                    row["folder"],
                    row["add_date"],
                    row["source_file"],
                    len(videos),
                    warnings_json,
                    reason,
                    final_url,
                    page_title,
                    now,
                    row["imported_at"],
                ),
            )
            self.conn.execute("DELETE FROM DownTable WHERE url = ?", (row["url"],))

    def mark_no_video(
        self,
        row: sqlite3.Row,
        reason: str,
        final_url: Optional[str],
        page_title: Optional[str],
    ) -> None:
        now = iso_now()
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO DeadTable
                    (url, title, folder, add_date, source_file, status,
                     has_video, video_count, videos_json, reason, final_url,
                     page_title, finished_at, created_at)
                VALUES (?, ?, ?, ?, ?, 'no_video', 0, 0, '[]', ?, ?, ?, ?, ?)
                """,
                (
                    row["url"],
                    row["title"],
                    row["folder"],
                    row["add_date"],
                    row["source_file"],
                    reason,
                    final_url,
                    page_title,
                    now,
                    row["imported_at"],
                ),
            )
            self.conn.execute("DELETE FROM DownTable WHERE url = ?", (row["url"],))

    def mark_fault(
        self,
        row: sqlite3.Row,
        status_code: int,
        reason: str,
        final_url: Optional[str],
        page_title: Optional[str],
    ) -> None:
        now = iso_now()
        with self.conn:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO FaultTable
                    (url, title, folder, add_date, source_file, status_code,
                     reason, final_url, page_title, fault_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["url"],
                    row["title"],
                    row["folder"],
                    row["add_date"],
                    row["source_file"],
                    status_code,
                    reason,
                    final_url,
                    page_title,
                    now,
                    row["imported_at"],
                ),
            )
            self.conn.execute("DELETE FROM DownTable WHERE url = ?", (row["url"],))
