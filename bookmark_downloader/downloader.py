from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

MEDIA_SUFFIXES = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".ts", ".flv"}


@dataclass
class DownloadResult:
    ok: bool
    path: Optional[Path] = None
    error: str = ""
    extension: str = ""


def resolve_ffmpeg(explicit: Optional[str] = None) -> Path:
    """Find ffmpeg: explicit option, FFMPEG_BINARY, PATH, then imageio-ffmpeg."""
    if explicit:
        candidate = Path(explicit).expanduser()
        if candidate.is_file():
            return candidate.resolve()
        found = shutil.which(explicit)
        if found:
            return Path(found).resolve()
        raise RuntimeError(f"指定的 ffmpeg 不存在: {explicit}")

    env_path = os.environ.get("FFMPEG_BINARY")
    if env_path:
        candidate = Path(env_path).expanduser()
        if candidate.is_file():
            return candidate.resolve()
        found = shutil.which(env_path)
        if found:
            return Path(found).resolve()
        raise RuntimeError(f"环境变量 FFMPEG_BINARY 指向的文件不存在: {env_path}")

    found = shutil.which("ffmpeg")
    if found:
        return Path(found).resolve()

    try:
        import imageio_ffmpeg  # type: ignore

        path = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if path.is_file():
            return path
    except Exception as exc:  # pragma: no cover - depends on the local install
        logger.debug("imageio-ffmpeg 不可用: %s", exc)

    raise RuntimeError(
        "未找到 ffmpeg。请安装 imageio-ffmpeg（推荐），或安装 ffmpeg 后用 "
        "--ffmpeg 指定路径。"
    )


class YtDlpDownloader:
    """Download an HTTPS HLS (.m3u8) stream with yt-dlp, using ffmpeg for remuxing.

    yt-dlp performs the manifest, key and segment HTTPS requests itself and can
    therefore honour --ignore-https-errors for every nested request.  Passing a
    playlist directly to ffmpeg does not propagate TLS options to nested HLS
    requests on all builds.  ffmpeg (from imageio-ffmpeg) is still used by
    yt-dlp for merging/remuxing.
    """

    def __init__(
        self,
        ffmpeg_path: Path,
        timeout_seconds: float = 3600,
        ignore_https_errors: bool = False,
    ) -> None:
        self.ffmpeg = Path(ffmpeg_path)
        self.timeout_seconds = float(timeout_seconds)
        self.ignore_https_errors = bool(ignore_https_errors)

    def download(
        self,
        stream: Any,
        page_url: str,
        video_dir: Path,
        stem: str,
    ) -> DownloadResult:
        video_dir = Path(video_dir)
        video_dir.mkdir(parents=True, exist_ok=True)

        output_template = self._output_template(video_dir, stem)
        command = self._build_command(stream, page_url, output_template)

        timeout = self.timeout_seconds if self.timeout_seconds > 0 else None
        creationflags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        )
        try:
            completed = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=creationflags,
                check=False,
            )
        except subprocess.TimeoutExpired:
            self._cleanup(video_dir, stem)
            return DownloadResult(
                ok=False,
                error=f"下载超时（超过 {self.timeout_seconds:g} 秒）",
            )
        except OSError as exc:
            self._cleanup(video_dir, stem)
            return DownloadResult(ok=False, error=f"无法启动 yt-dlp: {exc}")

        if completed.returncode == 0:
            outputs = self._final_outputs(video_dir, stem)
            if outputs:
                output = max(outputs, key=lambda path: path.stat().st_size)
                return DownloadResult(
                    ok=True, path=output, extension=output.suffix.lstrip(".")
                )

        error = (completed.stderr or completed.stdout or "").strip()
        if not error:
            error = f"yt-dlp 退出码 {completed.returncode}"
        self._cleanup(video_dir, stem)
        return DownloadResult(ok=False, error=error[-1600:])

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _output_template(video_dir: Path, stem: str) -> str:
        # A literal '%' in the directory would otherwise be interpreted by
        # yt-dlp's output template parser.
        directory = str(video_dir).replace("%", "%%")
        return os.path.join(directory, f"{stem}.%(ext)s")

    @staticmethod
    def _final_outputs(video_dir: Path, stem: str) -> List[Path]:
        prefix = f"{stem}."
        return [
            path
            for path in video_dir.glob(prefix + "*")
            if path.is_file() and path.suffix.lower() in MEDIA_SUFFIXES
        ]

    @staticmethod
    def _cleanup(video_dir: Path, stem: str) -> None:
        for candidate in video_dir.glob(f"{stem}.*"):
            try:
                if candidate.is_file():
                    candidate.unlink()
            except OSError:
                pass

    @staticmethod
    def _header_args(stream: Any, page_url: str) -> Tuple[str, str, List[Tuple[str, str]]]:
        """Return (user_agent, referer, extra_headers) for yt-dlp."""
        raw_headers = getattr(stream, "headers", None) or {}
        headers: Dict[str, str] = {}
        for key, value in raw_headers.items():
            if value is None:
                continue
            headers[str(key).lower()] = str(value).replace("\r", " ").replace("\n", " ")

        user_agent = headers.pop("user-agent", "")
        referer = headers.pop("referer", page_url)
        for ignored in (
            "accept",
            "accept-language",
            "accept-encoding",
            "connection",
            "host",
            "content-length",
        ):
            headers.pop(ignored, None)

        extras: List[Tuple[str, str]] = []
        for key, value in headers.items():
            # Cookies and custom X-* headers are often needed by signed CDN
            # URLs. Authorization and Origin can be required by some players.
            if key in ("cookie", "origin", "authorization") or key.startswith("x-"):
                extras.append((key, value))
        return user_agent, referer, extras

    def _build_command(
        self,
        stream: Any,
        page_url: str,
        output_template: str,
    ) -> List[str]:
        command = [
            sys.executable,
            "-m",
            "yt_dlp",
            "--ignore-config",
            "--no-playlist",
            "--quiet",
            "--no-warnings",
            "--no-progress",
            "--format",
            "bestvideo*+bestaudio/best",
            "--merge-output-format",
            "mp4/mkv",
            "--retries",
            "3",
            "--fragment-retries",
            "3",
            "--concurrent-fragments",
            "4",
            "--socket-timeout",
            "30",
            "--ffmpeg-location",
            str(self.ffmpeg),
        ]
        if self.ignore_https_errors:
            command.append("--no-check-certificates")

        user_agent, referer, extras = self._header_args(stream, page_url)
        if user_agent:
            command += ["--user-agent", user_agent]
        if referer:
            command += ["--referer", referer]
        for key, value in extras:
            command += ["--add-header", f"{key}: {value}"]

        command += ["--output", output_template, stream.url]
        return command
