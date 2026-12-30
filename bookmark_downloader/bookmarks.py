from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Bookmark:
    url: str
    title: str
    folder: str
    add_date: Optional[int] = None

    @property
    def is_http(self) -> bool:
        return is_supported_url(self.url)


def is_supported_url(url: str) -> bool:
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and bool(parts.netloc)


def _clean_text(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").split())


class _BookmarkHTMLParser(HTMLParser):
    """Parse Netscape bookmark exports while keeping the folder hierarchy."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.bookmarks: List[Bookmark] = []
        self._folder_stack: List[Optional[str]] = []
        self._pending_folder: Optional[str] = None

        self._in_h3 = False
        self._h3_parts: List[str] = []

        self._in_a = False
        self._a_url: Optional[str] = None
        self._a_add_date: Optional[int] = None
        self._a_parts: List[str] = []

    def _current_folder(self) -> str:
        return "/".join(name for name in self._folder_stack if name)

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = dict(attrs)
        if tag == "dl":
            # The first root <DL> has no folder name; nested <DL> elements
            # follow an <H3> that names their folder.
            self._folder_stack.append(self._pending_folder)
            self._pending_folder = None
        elif tag == "h3":
            self._in_h3 = True
            self._h3_parts = []
        elif tag == "a":
            self._in_a = True
            self._a_url = (attributes.get("href") or "").strip()
            self._a_add_date = None
            raw_date = attributes.get("add_date")
            if raw_date:
                try:
                    self._a_add_date = int(raw_date)
                except (TypeError, ValueError):
                    self._a_add_date = None
            self._a_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "h3":
            if self._in_h3:
                self._pending_folder = _clean_text("".join(self._h3_parts)) or None
            self._in_h3 = False
            self._h3_parts = []
        elif tag == "a":
            if self._in_a and self._a_url:
                title = _clean_text("".join(self._a_parts)) or self._a_url
                self.bookmarks.append(
                    Bookmark(
                        url=self._a_url,
                        title=title,
                        folder=self._current_folder(),
                        add_date=self._a_add_date,
                    )
                )
            self._in_a = False
            self._a_url = None
            self._a_add_date = None
            self._a_parts = []
        elif tag == "dl":
            if self._folder_stack:
                self._folder_stack.pop()

    def handle_data(self, data: str) -> None:
        if self._in_h3:
            self._h3_parts.append(data)
        elif self._in_a:
            self._a_parts.append(data)


def read_bookmarks(path: Path) -> List[Bookmark]:
    """Read all <A HREF="..."> entries from a Netscape bookmark HTML file."""
    path = Path(path)
    raw = path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")

    parser = _BookmarkHTMLParser()
    parser.feed(text)
    parser.close()
    return parser.bookmarks
