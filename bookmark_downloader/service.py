from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Set, Tuple

from .bookmarks import read_bookmarks
from .browser import InspectResult, VideoCapture
from .database import Database, ImportResult
from .downloader import YtDlpDownloader, resolve_ffmpeg
from .utils import display_path, format_size, make_video_stem, short_error

logger = logging.getLogger(__name__)


@dataclass
class ProcessSummary:
    processed: int = 0
    downloaded_pages: int = 0
    videos: int = 0
    no_video: int = 0
    faults: int = 0
    retry_later: int = 0


class BookmarkDownloader:
    """High-level workflow: import bookmarks, inspect pages, download videos, update DB."""

    def __init__(
        self,
        db_path: Path,
        video_dir: Path,
        *,
        base_dir: Optional[Path] = None,
        wait_seconds: float = 15.0,
        headless: bool = True,
        browser: str = "auto",
        timeout_ms: int = 60000,
        ignore_https_errors: bool = False,
        download_timeout: float = 3600.0,
        ffmpeg_path: Optional[str] = None,
        temp_dir: Optional[Path] = None,
    ) -> None:
        self.base_dir = Path(base_dir).resolve() if base_dir else Path.cwd().resolve()
        self.db = Database(Path(db_path))
        self.video_dir = Path(video_dir)
        self.wait_seconds = float(wait_seconds)
        self.headless = headless
        self.browser_choice = browser
        self.timeout_ms = int(timeout_ms)
        self.ignore_https_errors = ignore_https_errors
        self.download_timeout = float(download_timeout)
        self.ffmpeg_path = ffmpeg_path
        self.temp_dir = Path(temp_dir) if temp_dir else self.base_dir / ".cache" / "tmp"

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "BookmarkDownloader":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ----------------------------------------------------------------- import
    def import_html(self, path: Path) -> ImportResult:
        source = Path(path).expanduser()
        if not source.is_file():
            raise FileNotFoundError(f"书签文件不存在: {source}")
        bookmarks = read_bookmarks(source)
        result = self.db.import_bookmarks(bookmarks, str(source.resolve()))
        logger.info(
            "导入完成: 共 %d 条，新增 %d，跳过(已处理 %d / 待下载 %d / 404 %d)，"
            "非 HTTP 跳过 %d",
            result.total,
            result.added,
            result.skipped_downloaded,
            result.skipped_pending,
            result.skipped_fault,
            result.skipped_unsupported,
        )
        return result

    # ---------------------------------------------------------------- process
    def process_pending(self, limit: Optional[int] = None) -> ProcessSummary:
        rows = self.db.pending(limit)
        summary = ProcessSummary()
        if not rows:
            logger.info("DownTable 中没有待下载链接")
            return summary

        self.video_dir.mkdir(parents=True, exist_ok=True)
        downloader = YtDlpDownloader(
            resolve_ffmpeg(self.ffmpeg_path),
            self.download_timeout,
            ignore_https_errors=self.ignore_https_errors,
        )
        capture = VideoCapture(
            headless=self.headless,
            browser=self.browser_choice,
            timeout_ms=self.timeout_ms,
            ignore_https_errors=self.ignore_https_errors,
            temp_dir=self.temp_dir,
        )

        total = len(rows)
        with capture:
            for index, row in enumerate(rows, start=1):
                summary.processed += 1
                logger.info("[%d/%d] 检查: %s", index, total, row["url"])
                try:
                    result = capture.inspect(row["url"], self.wait_seconds)
                except Exception as exc:
                    error = short_error(exc)
                    self.db.record_failure(row["url"], f"浏览器检查异常: {error}")
                    summary.retry_later += 1
                    logger.warning("  检查异常，保留在待下载表: %s", error)
                    continue

                if result.status == "fault":
                    self.db.mark_fault(
                        row,
                        result.status_code or 404,
                        result.error or "HTTP 404",
                        result.final_url,
                        result.page_title,
                    )
                    summary.faults += 1
                    logger.info("  页面 404，已移入 FaultTable")
                    continue

                if result.status == "error":
                    error = result.error or "检查页面失败"
                    self.db.record_failure(row["url"], error)
                    summary.retry_later += 1
                    logger.warning("  检查失败，保留在待下载表: %s", error)
                    continue

                if not result.streams:
                    reason = (
                        f"等待 {self.wait_seconds:g} 秒后未发现 HTTPS HLS（.m3u8）媒体链接"
                    )
                    self.db.mark_no_video(
                        row,
                        reason,
                        result.final_url,
                        result.page_title,
                    )
                    summary.no_video += 1
                    logger.info("  未发现 HTTPS HLS 媒体链接，已移入 DeadTable")
                    continue

                videos, errors = self._download_streams(
                    downloader,
                    result,
                    row["url"],
                )
                if not videos:
                    error = "视频流下载失败: " + " | ".join(errors or ["未知错误"])
                    self.db.record_failure(row["url"], error)
                    summary.retry_later += 1
                    logger.warning("  视频流下载全部失败，保留在待下载表")
                    continue

                reason = (
                    "部分视频流下载失败: " + " | ".join(errors) if errors else None
                )
                self.db.mark_downloaded(
                    row,
                    videos,
                    result.final_url,
                    result.page_title,
                    reason,
                )
                summary.downloaded_pages += 1
                summary.videos += len(videos)
                logger.info("  完成: 保存 %d 个视频，已移入 DeadTable", len(videos))

        return summary

    def _download_streams(
        self,
        downloader: YtDlpDownloader,
        result: InspectResult,
        page_url: str,
    ) -> Tuple[List[dict], List[str]]:
        taken: Set[str] = set()
        videos = []
        errors = []
        target_url = result.final_url or page_url

        for index, stream in enumerate(result.streams, start=1):
            stem, download_time = make_video_stem(self.video_dir, taken)
            logger.info(
                "  视频流 %d/%d (%s)，保存为 %s.*",
                index,
                len(result.streams),
                stream.kind.upper(),
                stem,
            )
            try:
                downloaded = downloader.download(
                    stream, target_url, self.video_dir, stem
                )
            except Exception as exc:
                error = short_error(f"下载异常: {exc}")
                errors.append(error)
                logger.warning("    下载异常: %s", error)
                continue
            if not downloaded.ok or downloaded.path is None:
                errors.append(downloaded.error or "未知错误")
                logger.warning("    下载失败: %s", short_error(downloaded.error, 300))
                continue

            size = downloaded.path.stat().st_size
            videos.append(
                {
                    "file": display_path(downloaded.path, self.base_dir),
                    "filename": downloaded.path.name,
                    "protocol": stream.kind,
                    "stream_url": stream.url,
                    "download_time": download_time,
                    "size_bytes": size,
                }
            )
            logger.info(
                "    已保存: %s (%s)",
                display_path(downloaded.path, self.base_dir),
                format_size(size),
            )

        return videos, errors
