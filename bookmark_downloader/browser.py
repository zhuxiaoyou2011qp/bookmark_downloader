from __future__ import annotations

import html
import logging
import platform
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set
from urllib.parse import urljoin, urlsplit

from .utils import normalize_url, prepare_runtime_environment, short_error

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 检测规则：只接受 HTTPS 且路径包含 .m3u8 的 HLS 媒体列表。
# RTMP、HTTP HLS、普通 MP4/DASH 都不视为可下载视频。

BROWSER_ARGS = [
    "--autoplay-policy=no-user-gesture-required",
    "--disable-blink-features=AutomationControlled",
    "--disable-notifications",
    "--mute-audio",
    "--no-first-run",
    "--no-default-browser-check",
]

STEALTH_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
"""

PLAY_SCRIPT = """
() => {
  const fail = () => {};
  try {
    const videos = Array.from(document.querySelectorAll('video'));
    for (const video of videos) {
      try {
        video.muted = true;
        const result = video.play();
        if (result && result.catch) result.catch(fail);
      } catch (e) {}
    }
    const selectors = [
      '.vjs-big-play-button',
      '.plyr__control--overlaid',
      '.play-button',
      '.play-btn',
      '.video-play-button',
      '.play-icon',
      '[aria-label="Play"]',
      '[aria-label="播放"]',
      'button[title="播放"]'
    ];
    for (const selector of selectors) {
      const button = document.querySelector(selector);
      if (button) {
        try { button.click(); } catch (e) {}
      }
    }
  } catch (e) {}
}
"""

ABS_URL_RE = re.compile(r"(?i)https?://[^\s\"'<>\\]+")
QUOTED_M3U8_RE = re.compile(r"""(?i)(["'])([^"']*?\.m3u8[^"']*)\1""")
URI_ATTR_RE = re.compile(r'(?i)URI="([^"]+)"')


@dataclass
class StreamCandidate:
    url: str
    kind: str = "hls"
    headers: Dict[str, str] = field(default_factory=dict)
    playlist: Optional[str] = None
    source: str = "network"


@dataclass
class InspectResult:
    status: str  # "ok", "fault" or "error"
    status_code: Optional[int] = None
    final_url: Optional[str] = None
    page_title: Optional[str] = None
    streams: List[StreamCandidate] = field(default_factory=list)
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Pure helpers (also covered by unit tests)
# ---------------------------------------------------------------------------
def is_https_hls_url(url: str) -> bool:
    """The sole detection rule: HTTPS scheme + path containing .m3u8."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    return (
        parts.scheme.lower() == "https"
        and bool(parts.netloc)
        and ".m3u8" in parts.path.lower()
    )


def is_hls_playlist(text: Optional[str]) -> bool:
    if not text:
        return False
    return text.lstrip("\ufeff \t\r\n").upper().startswith("#EXTM3U")


def _unescape_url(value: str) -> str:
    value = html.unescape(value)
    value = value.replace("\\/", "/").replace("\\u0026", "&")
    return value.strip()


def _text_for_url_scan(text: str) -> str:
    """Handle JSON/JS-escaped slashes and ampersands before scanning."""
    return (text or "").replace("\\/", "/").replace("\\u0026", "&")


def playlist_children(playlist: str, base_url: str) -> Set[str]:
    """Extract master-playlist child URLs (variants, audio groups, I-frame lists)."""
    children: Set[str] = set()
    expect_variant = False
    for raw_line in playlist.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXT-X-STREAM-INF"):
            expect_variant = True
            continue
        if line.startswith("#EXT-X-MEDIA:") or line.startswith(
            "#EXT-X-I-FRAME-STREAM-INF:"
        ):
            match = URI_ATTR_RE.search(line)
            if match:
                children.add(urljoin(base_url, _unescape_url(match.group(1))))
            continue
        if expect_variant and not line.startswith("#"):
            children.add(urljoin(base_url, _unescape_url(line)))
            expect_variant = False
    return children


def extract_hls_urls_from_text(text: str, base_url: str) -> List[str]:
    """Find HTTPS URLs whose path contains .m3u8 in HTML or inline scripts.

    Relative URLs are resolved against the page URL, so a relative .m3u8 on an
    HTTPS page qualifies while one on an HTTP page does not.
    """
    found: List[str] = []
    scan_text = _text_for_url_scan(text)

    for match in ABS_URL_RE.finditer(scan_text):
        raw = _unescape_url(match.group(0)).rstrip("),;]>")
        if is_https_hls_url(raw):
            found.append(raw)

    for match in QUOTED_M3U8_RE.finditer(scan_text):
        raw = _unescape_url(match.group(2))
        if raw.lower().startswith("https://"):
            url = raw
        elif raw.lower().startswith("http://"):
            continue
        elif raw.startswith(("data:", "javascript:")):
            continue
        else:
            url = urljoin(base_url, raw)
        if is_https_hls_url(url):
            found.append(url)

    # Keep order but remove exact duplicates.
    return list(dict.fromkeys(found))


def select_hls_streams(candidates: Sequence[StreamCandidate]) -> List[StreamCandidate]:
    """Drop variants that are children of a captured master playlist."""
    children: Set[str] = set()
    for candidate in candidates:
        if candidate.playlist:
            for child in playlist_children(candidate.playlist, candidate.url):
                children.add(normalize_url(child))
    return [
        candidate
        for candidate in candidates
        if normalize_url(candidate.url) not in children
    ]


# ---------------------------------------------------------------------------
# Browser-side collection
# ---------------------------------------------------------------------------
class _StreamCollector:
    def __init__(self, page: Any, browser_user_agent: str) -> None:
        self.page = page
        self.browser_user_agent = browser_user_agent
        self.hls: Dict[str, StreamCandidate] = {}
        self.main_status: Optional[int] = None

    # ---- network events ---------------------------------------------------
    def on_response(self, response: Any) -> None:
        try:
            request = response.request
            if request.resource_type == "document":
                try:
                    if response.frame == self.page.main_frame:
                        self.main_status = response.status
                except Exception:
                    pass

            url = response.url
            # Only HTTPS .m3u8 responses are relevant.  RTMP is not requested
            # by Chromium, and HTTP HLS is intentionally excluded by the rule.
            if not is_https_hls_url(url):
                return
            headers = dict(request.headers or {})
            if response.status >= 400:
                return

            body: Optional[str] = None
            try:
                body = response.text()
            except Exception as exc:
                logger.debug("读取 HLS 响应失败 %s: %s", url, exc)

            if body is not None and not is_hls_playlist(body):
                return

            self._add_hls(url, headers, body, source="network")
        except Exception as exc:  # event handlers must never break navigation
            logger.debug("处理响应时出错: %s", exc)

    def _add_hls(
        self,
        url: str,
        headers: Optional[Dict[str, str]],
        body: Optional[str],
        source: str,
    ) -> None:
        existing = self.hls.get(url)
        if existing is None:
            self.hls[url] = StreamCandidate(
                url=url, kind="hls", headers=headers or {}, playlist=body, source=source
            )
        elif existing.playlist is None and body:
            existing.playlist = body
        if headers and existing is not None and not existing.headers:
            existing.headers = headers

    def has_candidates(self) -> bool:
        return bool(self.hls)

    # ---- page / DOM scanning ---------------------------------------------
    def scan_page(self) -> None:
        page_url = self.page.url
        try:
            page_html = self.page.content()
        except Exception as exc:
            logger.debug("读取页面 HTML 失败: %s", exc)
            page_html = ""

        media_urls: List[str] = []
        try:
            raw_urls = self.page.evaluate(
                """
                () => {
                  const result = [];
                  const add = (value) => {
                    if (value && typeof value === 'string') result.push(value);
                  };
                  for (const video of document.querySelectorAll('video')) {
                    add(video.currentSrc);
                    add(video.src);
                    for (const source of video.querySelectorAll('source')) {
                      add(source.currentSrc);
                      add(source.src);
                    }
                  }
                  return result;
                }
                """
            )
            if isinstance(raw_urls, list):
                media_urls = [str(item) for item in raw_urls if item]
        except Exception as exc:
            logger.debug("读取 video 元素失败: %s", exc)

        hls_urls = extract_hls_urls_from_text(page_html, page_url)
        for media_url in media_urls:
            if is_https_hls_url(media_url):
                hls_urls.append(media_url)

        for url in dict.fromkeys(hls_urls):
            if url in self.hls:
                continue
            # These URLs were not necessarily requested by the page (for example
            # they may sit in a player config).  Validate them before counting.
            self._probe_hls(url)

    def _probe_hls(self, url: str) -> bool:
        try:
            response = self.page.context.request.get(
                url,
                headers={
                    "referer": self.page.url,
                    "user-agent": self.browser_user_agent,
                },
                fail_on_status_code=False,
                timeout=15000,
            )
            if response.status >= 400:
                return False
            body = response.text()
            if not is_hls_playlist(body):
                return False
            self._add_hls(url, {"referer": self.page.url}, body, source="page")
            return True
        except Exception as exc:
            logger.debug("探测 HLS 地址失败 %s: %s", url, exc)
            return False

    # ---- finalisation -----------------------------------------------------
    def build_streams(self, page_url: str) -> List[StreamCandidate]:
        streams = select_hls_streams(list(self.hls.values()))

        for stream in streams:
            headers = {
                str(key).lower(): str(value)
                for key, value in (stream.headers or {}).items()
                if value is not None
            }
            final: Dict[str, str] = {}
            if headers.get("authorization"):
                final["authorization"] = headers["authorization"]
            if headers.get("origin"):
                final["origin"] = headers["origin"]
            else:
                try:
                    parts = urlsplit(page_url)
                    if parts.scheme and parts.netloc:
                        final["origin"] = f"{parts.scheme}://{parts.netloc}"
                except ValueError:
                    pass
            for key, value in headers.items():
                if key.startswith("x-"):
                    final[key] = value
            final["referer"] = headers.get("referer") or page_url
            final["user-agent"] = self.browser_user_agent

            cookie_header = ""
            try:
                cookies = self.page.context.cookies(stream.url)
                cookie_header = "; ".join(
                    f"{cookie['name']}={cookie['value']}" for cookie in cookies
                )
            except Exception as exc:
                logger.debug("读取流地址 Cookie 失败: %s", exc)
            if cookie_header:
                final["cookie"] = cookie_header
            elif headers.get("cookie"):
                final["cookie"] = headers["cookie"]

            stream.headers = final
        return streams


# ---------------------------------------------------------------------------
# Browser lifecycle
# ---------------------------------------------------------------------------
class VideoCapture:
    """Open pages with a real browser and capture HTTPS HLS (.m3u8) streams."""

    def __init__(
        self,
        headless: bool = True,
        browser: str = "auto",
        timeout_ms: int = 60000,
        ignore_https_errors: bool = False,
        temp_dir: Optional[Path] = None,
    ) -> None:
        self.headless = headless
        self.browser_choice = browser
        self.timeout_ms = int(timeout_ms)
        self.ignore_https_errors = ignore_https_errors
        self.temp_dir = Path(temp_dir) if temp_dir else PROJECT_ROOT / ".cache" / "tmp"

        self._playwright = None
        self.browser: Any = None
        self.browser_name = ""
        self.user_agent = ""
        self._timeout_error: Any = None

    def __enter__(self) -> "VideoCapture":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def start(self) -> None:
        if self.browser is not None:
            return

        prepare_runtime_environment(self.temp_dir)
        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover - import error path
            raise RuntimeError(
                "无法导入 playwright，请先执行 pip install -r requirements.txt"
            ) from exc

        self._timeout_error = PlaywrightTimeoutError
        self._playwright = sync_playwright().start()

        if self.browser_choice == "auto":
            choices: List[Optional[str]] = ["msedge", "chrome", None]
        elif self.browser_choice == "chromium":
            choices = [None]
        else:
            choices = [self.browser_choice]

        errors: List[str] = []
        for choice in choices:
            try:
                kwargs: Dict[str, Any] = {
                    "headless": self.headless,
                    "args": list(BROWSER_ARGS),
                }
                if choice:
                    kwargs["channel"] = choice
                self.browser = self._playwright.chromium.launch(**kwargs)
                self.browser_name = choice or "chromium"
                break
            except Exception as exc:
                errors.append(f"{choice or 'chromium'}: {short_error(str(exc), 240)}")

        if self.browser is None:
            self._playwright.stop()
            self._playwright = None
            raise RuntimeError(
                "无法启动浏览器。请安装 Chrome/Edge，或执行 "
                "python -m playwright install chromium。尝试结果: "
                + " | ".join(errors)
            )

        self.user_agent = self._make_user_agent()
        logger.info(
            "浏览器就绪: %s %s (%s)",
            self.browser_name,
            self.browser.version,
            "有头" if not self.headless else "无头",
        )

    def close(self) -> None:
        browser, self.browser = self.browser, None
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        playwright, self._playwright = self._playwright, None
        if playwright is not None:
            try:
                playwright.stop()
            except Exception:
                pass

    def _make_user_agent(self) -> str:
        system = platform.system()
        if system == "Windows":
            platform_text = "Windows NT 10.0; Win64; x64"
        elif system == "Darwin":
            platform_text = "Macintosh; Intel Mac OS X 10_15_7"
        else:
            platform_text = "X11; Linux x86_64"
        version = ""
        try:
            version = str(self.browser.version or "").split(".")[0]
        except Exception:
            pass
        major = version or "131"
        return (
            f"Mozilla/5.0 ({platform_text}) AppleWebKit/537.36 "
            f"(KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"
        )

    # ------------------------------------------------------------------ page
    def inspect(self, url: str, wait_seconds: float = 15.0) -> InspectResult:
        if self.browser is None:
            raise RuntimeError("VideoCapture.start() 尚未调用")

        context = None
        page = None
        collector = None
        try:
            context = self.browser.new_context(
                user_agent=self.user_agent,
                viewport={"width": 1366, "height": 768},
                locale="zh-CN",
                ignore_https_errors=self.ignore_https_errors,
                java_script_enabled=True,
            )
            context.add_init_script(STEALTH_SCRIPT)
            page = context.new_page()
            page.set_default_timeout(self.timeout_ms)
            collector = _StreamCollector(page, self.user_agent)
            page.on("response", collector.on_response)

            response = None
            navigation_error: Optional[Exception] = None
            try:
                response = page.goto(
                    url, wait_until="domcontentloaded", timeout=self.timeout_ms
                )
            except Exception as exc:
                navigation_error = exc

            status = response.status if response is not None else collector.main_status

            if status == 404:
                return self._fault_result(page)
            if status is not None and status >= 400:
                return InspectResult(
                    status="error",
                    status_code=status,
                    final_url=page.url,
                    page_title=self._safe_title(page),
                    error=f"页面返回 HTTP {status}，保留在待下载表稍后重试",
                )

            if navigation_error is not None:
                is_timeout = self._timeout_error is not None and isinstance(
                    navigation_error, self._timeout_error
                )
                # A timeout may happen after the document itself was received
                # (for example a hanging ad/analytics request).  If the main
                # document is already known to be non-error we can still wait
                # and inspect it.  Real network errors stay pending.
                if not (
                    is_timeout
                    and status is not None
                    and page.url not in ("", "about:blank")
                ):
                    return InspectResult(
                        status="error",
                        status_code=status,
                        final_url=page.url,
                        page_title=None,
                        error=short_error(
                            f"打开页面失败: {navigation_error}"
                        ),
                    )

            self._wait_for_streams(page, collector, wait_seconds)

            collector.scan_page()
            streams = collector.build_streams(page.url)
            return InspectResult(
                status="ok",
                status_code=status,
                final_url=page.url,
                page_title=self._safe_title(page),
                streams=streams,
            )
        except Exception as exc:
            return InspectResult(
                status="error",
                status_code=None,
                final_url=getattr(page, "url", None),
                page_title=None,
                error=short_error(f"浏览器检查失败: {exc}"),
            )
        finally:
            if context is not None:
                try:
                    context.close()
                except Exception:
                    pass

    def _fault_result(self, page: Any) -> InspectResult:
        return InspectResult(
            status="fault",
            status_code=404,
            final_url=getattr(page, "url", None),
            page_title=self._safe_title(page),
            error="HTTP 404",
        )

    @staticmethod
    def _safe_title(page: Any) -> Optional[str]:
        try:
            return page.title()
        except Exception:
            return None

    @staticmethod
    def _activate_page(page: Any) -> None:
        try:
            page.evaluate(PLAY_SCRIPT)
        except Exception:
            pass

    def _wait_for_streams(
        self, page: Any, collector: _StreamCollector, wait_seconds: float
    ) -> None:
        started = time.monotonic()
        self._activate_page(page)
        if wait_seconds <= 0:
            return

        first_wait = min(1.5, wait_seconds)
        page.wait_for_timeout(first_wait * 1000)
        if not collector.has_candidates():
            self._activate_page(page)

        remaining = wait_seconds - (time.monotonic() - started)
        if remaining > 0:
            page.wait_for_timeout(remaining * 1000)
