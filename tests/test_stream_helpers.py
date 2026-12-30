from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from bookmark_downloader.browser import (
    StreamCandidate,
    extract_hls_urls_from_text,
    is_https_hls_url,
    playlist_children,
    select_hls_streams,
)
from bookmark_downloader.downloader import YtDlpDownloader
from bookmark_downloader.utils import make_video_stem


MASTER = """#EXTM3U
#EXT-X-VERSION:3
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="audio",DEFAULT=YES,URI="audio.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=800000,AUDIO="aud"
high/video.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=300000,AUDIO="aud"
low/video.m3u8
#EXT-X-I-FRAME-STREAM-INF:BANDWIDTH=100000,URI="iframe.m3u8"
"""


class StreamHelperTests(unittest.TestCase):
    def test_hls_playlist_children(self) -> None:
        base = "https://cdn.example.com/stream/master.m3u8?token=1"
        children = playlist_children(MASTER, base)
        self.assertEqual(
            children,
            {
                "https://cdn.example.com/stream/audio.m3u8",
                "https://cdn.example.com/stream/high/video.m3u8",
                "https://cdn.example.com/stream/low/video.m3u8",
                "https://cdn.example.com/stream/iframe.m3u8",
            },
        )

    def test_master_variants_are_not_separate_videos(self) -> None:
        base = "https://cdn.example.com/stream/master.m3u8"
        master = StreamCandidate(base, "hls", playlist=MASTER)
        variant = StreamCandidate(
            "https://cdn.example.com/stream/high/video.m3u8", "hls"
        )
        audio = StreamCandidate("https://cdn.example.com/stream/audio.m3u8", "hls")
        other = StreamCandidate("https://cdn.example.com/other/video.m3u8", "hls")
        selected = select_hls_streams([master, variant, audio, other])
        self.assertEqual([item.url for item in selected], [base, other.url])

    def test_extract_only_https_m3u8_urls(self) -> None:
        text = r"""
        <script>
          var rtmp = "rtmp:\/\/live.example.com\/app\/stream?token=1\u0026a=2";
          var httpsHls = "https:\/\/cdn.example.com\/a\/master.m3u8?t=1";
          var httpsHlsExtra = "https:\/\/cdn.example.com\/a\/master.m3u8\/extra";
          var httpHls = "http:\/\/cdn.example.com\/bad\/master.m3u8";
          var httpsM3u = "https:\/\/cdn.example.com\/a\/list.m3u";
          var httpsMp4 = "https:\/\/cdn.example.com\/a\/video.mp4";
          var rel = '/media/b.m3u8';
          var relExtra = '/media/b.m3u8/extra';
        </script>
        <a href="https://example.com/page">not media</a>
        """
        hls = extract_hls_urls_from_text(text, "https://site.example.com/page")
        self.assertEqual(
            hls,
            [
                "https://cdn.example.com/a/master.m3u8?t=1",
                "https://cdn.example.com/a/master.m3u8/extra",
                "https://site.example.com/media/b.m3u8",
                "https://site.example.com/media/b.m3u8/extra",
            ],
        )

        # A relative URL on an HTTP page stays HTTP and must not qualify.
        self.assertEqual(
            extract_hls_urls_from_text(
                "<script>var hls = '/media/b.m3u8';</script>",
                "http://site.example.com/page",
            ),
            [],
        )

    def test_only_https_m3u8_qualifies(self) -> None:
        self.assertTrue(is_https_hls_url("https://cdn.example.com/x/master.M3U8?t=1"))
        self.assertTrue(is_https_hls_url("https://cdn.example.com/x/master.m3u8#frag"))
        self.assertTrue(is_https_hls_url("https://cdn.example.com/x/master.m3u8/extra"))
        self.assertTrue(is_https_hls_url("https://cdn.example.com/x/master.m3u8.txt"))
        for url in (
            "http://cdn.example.com/x/master.m3u8",
            "http://cdn.example.com/x/master.m3u8/extra",
            "rtmp://live.example.com/app/demo",
            "https://cdn.example.com/x/list.m3u",
            "https://cdn.example.com/x/segment.ts",
            "https://cdn.example.com/x/video.mp4",
            "https://cdn.example.com/video?next=master.m3u8",
        ):
            self.assertFalse(is_https_hls_url(url), url)


class YtDlpCommandTests(unittest.TestCase):
    def test_ytdlp_command_sends_referer_agent_cookie_and_custom_headers(self) -> None:
        downloader = YtDlpDownloader(Path("ffmpeg"))
        stream = StreamCandidate(
            "https://cdn.example.com/master.m3u8",
            "hls",
            headers={
                "user-agent": "TestAgent/1.0",
                "referer": "https://example.com/page",
                "cookie": "sid=abc",
                "origin": "https://example.com",
                "x-token": "secret",
                "accept": "text/html",
            },
        )
        command = downloader._build_command(
            stream, "https://example.com/page", r"out.%(ext)s"
        )
        self.assertIn("yt_dlp", command)
        self.assertEqual(command[command.index("--user-agent") + 1], "TestAgent/1.0")
        self.assertEqual(
            command[command.index("--referer") + 1], "https://example.com/page"
        )
        headers = [
            command[index + 1]
            for index, item in enumerate(command)
            if item == "--add-header"
        ]
        self.assertIn("cookie: sid=abc", headers)
        self.assertIn("origin: https://example.com", headers)
        self.assertIn("x-token: secret", headers)
        self.assertNotIn("accept: text/html", headers)
        self.assertNotIn("--no-check-certificates", command)

    def test_ignore_https_errors_disables_certificate_checks(self) -> None:
        downloader = YtDlpDownloader(Path("ffmpeg"), ignore_https_errors=True)
        stream = StreamCandidate("https://127.0.0.1/master.m3u8", "hls")
        command = downloader._build_command(
            stream, "https://example.com/page", r"out.%(ext)s"
        )
        self.assertIn("--no-check-certificates", command)


class VideoNameTests(unittest.TestCase):
    def test_random_string_plus_download_time(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            taken = set()
            stem, download_time = make_video_stem(directory, taken)
            self.assertRegex(stem, r"^[A-Za-z0-9]{10}_\d{8}_\d{6}$")
            self.assertRegex(download_time, r"^\d{4}-\d{2}-\d{2}T")
            second, _ = make_video_stem(directory, taken)
            self.assertNotEqual(stem, second)


if __name__ == "__main__":
    unittest.main()
