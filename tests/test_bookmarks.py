from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bookmark_downloader.bookmarks import read_bookmarks


SAMPLE = """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">
<DL><p>
    <DT><H3 ADD_DATE="1">工具栏</H3>
    <DL><p>
        <DT><A HREF="https://example.com/a?x=1&amp;y=2" ADD_DATE="1700000000">视频 &amp; 教程</A>
        <DT><H3>子目录</H3>
        <DL><p>
            <DT><A HREF="https://example.com/b">B</A>
        </DL><p>
        <DT><A HREF="javascript:alert(1)">JS 书签</A>
        <DT><A HREF="https://example.com/c">C</A>
    </DL><p>
    <DT><A HREF="https://example.com/root">根目录</A>
</DL><p>
"""


class BookmarkParserTests(unittest.TestCase):
    def test_parses_nested_folders_and_entities(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bookmarks.html"
            path.write_text(SAMPLE, encoding="utf-8")
            items = read_bookmarks(path)

        self.assertEqual(
            [item.url for item in items],
            [
                "https://example.com/a?x=1&y=2",
                "https://example.com/b",
                "javascript:alert(1)",
                "https://example.com/c",
                "https://example.com/root",
            ],
        )
        self.assertEqual(items[0].title, "视频 & 教程")
        self.assertEqual(items[0].folder, "工具栏")
        self.assertEqual(items[0].add_date, 1700000000)
        self.assertEqual(items[1].folder, "工具栏/子目录")
        self.assertFalse(items[2].is_http)
        self.assertEqual(items[3].folder, "工具栏")
        self.assertEqual(items[4].folder, "")


if __name__ == "__main__":
    unittest.main()
