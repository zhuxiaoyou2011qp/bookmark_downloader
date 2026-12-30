from __future__ import annotations

import functools
import http.server
import json
import os
import re
import shutil
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from bookmark_downloader.browser import VideoCapture
from bookmark_downloader.downloader import resolve_ffmpeg

ROOT = Path(__file__).resolve().parent.parent
NAME_RE = re.compile(r"^[A-Za-z0-9]{10}_\d{8}_\d{6}\.(mp4|mkv)$")
CERT_FILE = ROOT / "tests" / "certs" / "localhost.crt.pem"
KEY_FILE = ROOT / "tests" / "certs" / "localhost.key.pem"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - signature from stdlib
        pass


class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="bookmark-downloader-test-")
        cls.work = Path(cls._tmp.name)
        cls.site = cls.work / "site"
        cls.server = None
        cls.thread = None
        try:
            try:
                with VideoCapture(headless=True, browser="auto"):
                    pass
            except Exception as exc:
                raise unittest.SkipTest(f"没有可用的 Playwright 浏览器: {exc}")

            cls.ffmpeg = resolve_ffmpeg()
            cls._build_site()
            cls._start_server()
            cls._write_bookmarks()
        except Exception:
            cls._cleanup()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        cls._cleanup()

    @classmethod
    def _build_site(cls) -> None:
        cls.site.mkdir(parents=True)
        hls_a = cls.site / "hls" / "a"
        hls_b = cls.site / "hls" / "b"
        hls_a.mkdir(parents=True)

        command = [
            str(cls.ffmpeg),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=160x120:rate=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=44100",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            "-f",
            "hls",
            "-hls_time",
            "1",
            "-hls_playlist_type",
            "vod",
            "-hls_segment_filename",
            str(hls_a / "seg_%03d.ts"),
            str(hls_a / "media.m3u8"),
        ]
        subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        shutil.copytree(hls_a, hls_b)

        master = (
            "#EXTM3U\n"
            "#EXT-X-VERSION:3\n"
            "#EXT-X-STREAM-INF:BANDWIDTH=250000,RESOLUTION=160x120\n"
            "media.m3u8\n"
        )
        (hls_a / "master.m3u8").write_text(master, encoding="ascii")
        (hls_b / "master.m3u8").write_text(master, encoding="ascii")

        (cls.site / "multi.html").write_text(
            """<!doctype html>
<html><head><meta charset="utf-8"><title>multi</title></head>
<body>
<h1>Two videos</h1>
<video controls></video><video controls></video>
<script>
for (const name of ['a', 'b']) {
  fetch(`/hls/${name}/master.m3u8`)
    .then(r => r.text())
    .then(() => fetch(`/hls/${name}/media.m3u8`))
    .catch(() => {});
}
</script>
</body></html>
""",
            encoding="utf-8",
        )
        (cls.site / "empty.html").write_text(
            "<!doctype html><html><head><title>empty</title></head>"
            "<body><h1>No video here</h1></body></html>",
            encoding="utf-8",
        )
        (cls.site / "non_https.html").write_text(
            """<!doctype html>
<html><head><meta charset="utf-8"><title>non-https</title></head>
<body>
<script>
window.__rtmp = "rtmp:\\/\\/127.0.0.1:1935\\/live\\/demo?token=abc\\u0026x=1";
window.__httpHls = "http://127.0.0.1:8000/media/master.m3u8";
window.__httpsM3u = "https://127.0.0.1:9443/media/list.m3u";
window.__httpsMp4 = "https://127.0.0.1:9443/video.mp4";
</script>
</body></html>
""",
            encoding="utf-8",
        )

    @classmethod
    def _start_server(cls) -> None:
        handler = functools.partial(QuietHandler, directory=str(cls.site))
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(CERT_FILE), str(KEY_FILE))
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def _write_bookmarks(cls) -> None:
        base = f"https://127.0.0.1:{cls.port}"
        links = [
            f"{base}/multi.html",
            f"{base}/empty.html",
            f"{base}/missing.html",
            f"{base}/multi.html",
        ]
        rows = "\n".join(
            f'        <DT><A HREF="{url}" ADD_DATE="1700000000">title {index}</A>'
            for index, url in enumerate(links)
        )
        cls.bookmarks = cls.work / "bookmarks.html"
        cls.bookmarks.write_text(
            "<!DOCTYPE NETSCAPE-Bookmark-file-1>\n"
            "<DL><p>\n"
            "    <DT><H3>工具栏</H3>\n"
            "    <DL><p>\n"
            f"{rows}\n"
            "    </DL><p>\n"
            "</DL><p>\n",
            encoding="utf-8",
        )

    @classmethod
    def _cleanup(cls) -> None:
        if getattr(cls, "server", None) is not None:
            try:
                cls.server.shutdown()
                cls.server.server_close()
            except Exception:
                pass
            cls.server = None
        if getattr(cls, "thread", None) is not None:
            try:
                cls.thread.join(timeout=5)
            except Exception:
                pass
            cls.thread = None
        if getattr(cls, "_tmp", None) is not None:
            try:
                cls._tmp.cleanup()
            except Exception:
                pass
            cls._tmp = None

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        completed = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), *args],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
        )
        if completed.returncode != 0:
            self.fail(
                f"命令失败 ({completed.returncode}): "
                f"{completed.stdout}\n{completed.stderr}"
            )
        return completed

    def test_run_imports_inspects_downloads_and_dedupes(self) -> None:
        db_path = self.work / "bookmarks.db"
        video_dir = self.work / "video"
        base = f"https://127.0.0.1:{self.port}"

        completed = self._run_cli(
            "run",
            str(self.bookmarks),
            "--db",
            str(db_path),
            "--video-dir",
            str(video_dir),
            "--wait",
            "1",
            "--download-timeout",
            "60",
            "--ignore-https-errors",
        )
        self.assertIn("成功下载页面: 1", completed.stdout)

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        try:
            counts = {
                "down": conn.execute("SELECT COUNT(*) FROM DownTable").fetchone()[0],
                "dead": conn.execute("SELECT COUNT(*) FROM DeadTable").fetchone()[0],
                "fault": conn.execute("SELECT COUNT(*) FROM FaultTable").fetchone()[0],
            }
            self.assertEqual(counts, {"down": 0, "dead": 2, "fault": 1})

            multi = conn.execute(
                "SELECT * FROM DeadTable WHERE url = ?", (f"{base}/multi.html",)
            ).fetchone()
            self.assertIsNotNone(multi)
            self.assertEqual(multi["status"], "downloaded")
            self.assertEqual(multi["has_video"], 1)
            self.assertEqual(multi["video_count"], 2)
            videos = json.loads(multi["videos_json"])
            self.assertEqual(len(videos), 2)
            self.assertEqual({item["protocol"] for item in videos}, {"hls"})

            files = []
            for item in videos:
                self.assertRegex(item["filename"], NAME_RE)
                path = Path(item["file"])
                if not path.is_absolute():
                    path = ROOT / path
                self.assertTrue(path.is_file(), path)
                self.assertGreater(path.stat().st_size, 1000)
                files.append(path)
            self.assertEqual(len({path.name for path in files}), 2)
            self.assertEqual(
                sorted(path.name for path in video_dir.iterdir() if path.is_file()),
                sorted(path.name for path in files),
            )
            for path in files:
                check = subprocess.run(
                    [
                        str(self.ffmpeg),
                        "-v",
                        "error",
                        "-i",
                        str(path),
                        "-f",
                        "null",
                        "-",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertEqual(check.returncode, 0, check.stderr)

            empty = conn.execute(
                "SELECT * FROM DeadTable WHERE url = ?", (f"{base}/empty.html",)
            ).fetchone()
            self.assertIsNotNone(empty)
            self.assertEqual(empty["status"], "no_video")
            self.assertEqual(empty["has_video"], 0)
            self.assertIn("未发现 HTTPS HLS", empty["reason"])

            fault = conn.execute(
                "SELECT * FROM FaultTable WHERE url = ?", (f"{base}/missing.html",)
            ).fetchone()
            self.assertIsNotNone(fault)
            self.assertEqual(fault["status_code"], 404)

            # Importing the same bookmark file again must not put handled or
            # 404 URLs back into DownTable.
            self._run_cli(
                "import",
                str(self.bookmarks),
                "--db",
                str(db_path),
                "--video-dir",
                str(video_dir),
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM DownTable").fetchone()[0], 0
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM DeadTable").fetchone()[0], 2
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM FaultTable").fetchone()[0], 1
            )
        finally:
            conn.close()

    def test_non_https_and_non_m3u8_links_are_ignored(self) -> None:
        with VideoCapture(
            headless=True, browser="auto", ignore_https_errors=True
        ) as capture:
            result = capture.inspect(
                f"https://127.0.0.1:{self.port}/non_https.html", wait_seconds=0.2
            )
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.streams, [])


if __name__ == "__main__":
    unittest.main()
