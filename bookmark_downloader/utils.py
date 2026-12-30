from __future__ import annotations

import os
import secrets
import string
from datetime import datetime
from pathlib import Path
from typing import Optional, Set, Tuple
from urllib.parse import urlsplit, urlunsplit


ALNUM = string.ascii_letters + string.digits


def now_local() -> datetime:
    return datetime.now().astimezone()


def iso_now() -> str:
    """Local time with timezone, e.g. 2026-12-30T00:00:00+08:00."""
    return now_local().isoformat(timespec="seconds")


def iso_from_datetime(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.astimezone()
    return value.isoformat(timespec="seconds")


def prepare_runtime_environment(temp_dir: Path) -> None:
    """Keep browser/ffmpeg temp files inside the project and avoid a broken OpenSSL_CONF.

    Playwright starts a bundled Node.js process. Some Windows machines (including
    development machines with an old OpenSSL installation) export OPENSSL_CONF to
    a file that no longer exists, which makes that process fail at startup.  A
    non-writable system TEMP directory has the same effect.  Neither setting is
    needed by the downloader, so normalise both for this process tree.
    """
    openssl_conf = os.environ.get("OPENSSL_CONF")
    if openssl_conf:
        try:
            openssl_conf_exists = Path(openssl_conf).is_file()
        except OSError:
            openssl_conf_exists = False
        if not openssl_conf_exists:
            os.environ.pop("OPENSSL_CONF", None)

    temp_dir = Path(temp_dir).resolve()
    temp_dir.mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = str(temp_dir)
    os.environ["TMP"] = str(temp_dir)


def display_path(path: Path, base_dir: Path) -> str:
    """Store a project-relative path when possible, otherwise an absolute path."""
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(Path(base_dir).resolve()).as_posix()
    except ValueError:
        return str(resolved)


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}"
    return f"{size} B"


def make_video_stem(video_dir: Path, taken: Set[str]) -> Tuple[str, str]:
    """Create a name made of a random string and the local download time.

    Example: wK7mQ2xR_20261230001530.  The random part is generated again if a
    file with that stem already exists.
    """
    while True:
        downloaded_at = now_local()
        random_part = "".join(secrets.choice(ALNUM) for _ in range(10))
        stem = f"{random_part}_{downloaded_at.strftime('%Y%m%d_%H%M%S')}"
        if stem in taken:
            continue
        if any(video_dir.glob(stem + ".*")):
            continue
        taken.add(stem)
        return stem, iso_from_datetime(downloaded_at)


def normalize_url(url: str) -> str:
    """Normalise only what is safe for deduplication; keep the query and fragment."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    return urlunsplit((scheme, netloc, parts.path, parts.query, parts.fragment))


def short_error(message: Optional[str], limit: int = 1000) -> str:
    text = " ".join(str(message or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."
