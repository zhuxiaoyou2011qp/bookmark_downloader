from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from bookmark_downloader.bookmarks import Bookmark
from bookmark_downloader.database import Database


def bookmark(url: str, title: str = "") -> Bookmark:
    return Bookmark(url=url, title=title or url, folder="测试", add_date=1700000000)


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "bookmarks.db")

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_tables_import_dedupe_and_transitions(self) -> None:
        a, b, c, d = (
            bookmark("https://example.com/a", "A"),
            bookmark("https://example.com/b", "B"),
            bookmark("https://example.com/c", "C"),
            bookmark("https://example.com/d", "D"),
        )

        tables = {
            row[0]
            for row in self.db.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        self.assertTrue({"DownTable", "DeadTable", "FaultTable"}.issubset(tables))

        result = self.db.import_bookmarks(
            [a, b, c, Bookmark("javascript:alert(1)", "JS", "", None)], "bookmarks.html"
        )
        self.assertEqual(result.total, 4)
        self.assertEqual(result.added, 3)
        self.assertEqual(result.skipped_unsupported, 1)
        self.assertEqual(self.db.counts()["pending"], 3)

        rows = {row["url"]: row for row in self.db.pending()}
        self.db.mark_no_video(rows[a.url], "没有视频流", a.url, "A 页面")
        self.db.mark_fault(rows[b.url], 404, "HTTP 404", b.url, "404 页面")
        c_videos = [
            {
                "file": "video/abc_20261230000000.mp4",
                "filename": "abc_20261230000000.mp4",
                "protocol": "hls",
                "stream_url": "https://cdn.example.com/a.m3u8",
                "download_time": "2026-12-30T00:00:00+08:00",
                "size_bytes": 123,
            }
        ]
        self.db.mark_downloaded(rows[c.url], c_videos, c.url, "C 页面")
        self.assertEqual(self.db.counts()["pending"], 0)

        # a/c are already handled, b is a 404, d is new.
        result = self.db.import_bookmarks([a, b, c, d], "bookmarks.html")
        self.assertEqual(result.added, 1)
        self.assertEqual(result.skipped_downloaded, 2)
        self.assertEqual(result.skipped_fault, 1)
        self.assertEqual(result.skipped_pending, 0)

        # d is pending now.
        result = self.db.import_bookmarks([a, b, c, d], "bookmarks.html")
        self.assertEqual(result.added, 0)
        self.assertEqual(result.skipped_downloaded, 2)
        self.assertEqual(result.skipped_fault, 1)
        self.assertEqual(result.skipped_pending, 1)

        counts = self.db.counts()
        self.assertEqual(counts["pending"], 1)
        self.assertEqual(counts["dead"], 2)
        self.assertEqual(counts["dead_downloaded"], 1)
        self.assertEqual(counts["dead_no_video"], 1)
        self.assertEqual(counts["videos"], 1)
        self.assertEqual(counts["fault"], 1)

        dead = {
            row["url"]: row
            for row in self.db.conn.execute("SELECT * FROM DeadTable")
        }
        self.assertEqual(dead[c.url]["status"], "downloaded")
        self.assertEqual(dead[c.url]["has_video"], 1)
        self.assertEqual(json.loads(dead[c.url]["videos_json"]), c_videos)
        self.assertEqual(dead[a.url]["status"], "no_video")
        self.assertEqual(dead[a.url]["reason"], "没有视频流")

        fault = self.db.conn.execute("SELECT * FROM FaultTable").fetchone()
        self.assertEqual(fault["url"], b.url)
        self.assertEqual(fault["status_code"], 404)

    def test_duplicate_in_same_import_is_skipped(self) -> None:
        item = bookmark("https://example.com/same")
        result = self.db.import_bookmarks([item, item], "bookmarks.html")
        self.assertEqual(result.added, 1)
        self.assertEqual(result.skipped_pending, 1)


if __name__ == "__main__":
    unittest.main()
