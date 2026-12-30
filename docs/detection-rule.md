# 检测规则

## 核心规则

只有同时满足以下条件的链接才会被视为视频：

1. URL 的 scheme 是 `https`；
2. URL 的 **path**（不含查询字符串）包含 `.m3u8`；
3. 内容是 HLS 媒体列表，即文本以 `#EXTM3U` 开头。

对应实现是 [browser.py](../bookmark_downloader/browser.py) 中的 `is_https_hls_url()` 和 `is_hls_playlist()`。路径匹配不区分大小写。

| URL | 是否命中 | 原因 |
| --- | --- | --- |
| `https://cdn.example.com/a/master.m3u8` | 是 | HTTPS，路径包含 `.m3u8` |
| `https://cdn.example.com/a/master.m3u8?t=1` | 是 | query 不影响 path 判断 |
| `https://cdn.example.com/a/master.m3u8/extra` | 是 | path 中包含 `.m3u8` |
| `https://cdn.example.com/a/master.m3u8.txt` | 视内容而定 | URL 命中；若内容是 HLS 列表才会保留 |
| `http://cdn.example.com/a/master.m3u8` | 否 | 不是 HTTPS |
| `rtmp://live.example.com/app/demo` | 否 | RTMP 不检测 |
| `https://cdn.example.com/a/list.m3u` | 否 | path 不包含 `.m3u8` |
| `https://cdn.example.com/a/video.mp4` | 否 | 非 HLS 列表 |
| `https://cdn.example.com/video?next=master.m3u8` | 否 | `.m3u8` 只在 query，不在 path |

> 站点把 HLS 播放列表放在无后缀接口（例如 `/playlist?id=1`）时，不会命中当前规则。

## 发现渠道

### 1. 浏览器网络响应

- Playwright 监听页面响应。
- 只有响应 URL 满足 HTTPS + path 包含 `.m3u8` 才处理。
- 响应状态码小于 400 时会读取文本；能读到内容时校验 `#EXTM3U`。
- 这能覆盖 hls.js 等播放器实际请求的主列表、变体列表、音频列表。
- 不依赖 `Content-Type` 单独判断。

### 2. DOM 和内联脚本

页面加载后还会扫描：

- `<video>` 和 `<source>` 的 `src` / `currentSrc`；
- 页面 HTML 和 `<script>` 内联文本中的 HTTPS `.m3u8` URL。

相对地址会基于最终页面 URL 解析。例如 HTTPS 页面中的 `'/media/b.m3u8'` 会解析成 HTTPS；HTTP 页面中的相同内容仍然是 HTTP，不会命中。

HTML 中发现但浏览器没有主动请求的 `.m3u8` 地址，会用当前浏览器上下文的请求能力探测，并校验 `#EXTM3U` 后才计入。

浏览器不会主动请求 RTMP，因此当前规则直接不扫描 RTMP。

## HLS 主列表去重

如果捕获到主列表，会解析：

- `#EXT-X-STREAM-INF` 后的变体列表；
- `#EXT-X-MEDIA` 引用的音频/字幕列表；
- `#EXT-X-I-FRAME-STREAM-INF` 引用的 I-frame 列表。

这些被主列表引用的子列表会从候选视频中去掉，只下载主列表。这样同一个视频的多个清晰度不会变成多个文件。独立页面上的多个主列表仍会分别下载。

完整实现见 [browser.py](../bookmark_downloader/browser.py) 的 `playlist_children()` 和 `select_hls_streams()`。

## 页面检查时序

1. 用独立浏览器上下文打开页面，等待 `DOMContentLoaded`。
2. 尝试让 `<video>` 静音自动播放，并点击常见播放按钮。
3. 默认等待 15 秒（从 DOM 加载完成后开始计时）；若 1.5 秒后仍没有候选流，会再尝试一次播放。
4. 扫描 DOM/内联脚本，探测尚未请求的 `.m3u8`。
5. 返回候选列表，进入下载流程。

`--wait` 可以覆盖等待秒数，例如 `--wait 5`。

## 404 判定

- 主文档 HTTP 状态码为 404 时，立即将 URL 移入 `FaultTable`。
- 非 404 的 HTTP 状态码（例如 403、500）、网络错误、超时都保留在 `DownTable`，等待下次重试。
- 只识别真正的 HTTP 404；返回 200 的“软 404”无法自动判断。
- 子资源的 404 不会触发 `FaultTable`。

## 不检测的内容

- HTTP HLS；
- RTMP；
- 普通 MP4 直链；
- DASH；
- `.m3u` 或没有 `.m3u8` path 的播放列表接口；
- 需要登录、验证码、DRM 解密的流。

## 验证和限制

- 目标站点的人机验证可能导致页面在检查前就被 JS 跳转到其他域名；此时没有 HLS，会被判为无视频。
- 页面把播放地址放在外部 `.js` 配置文件、且该地址不含 `.m3u8` 时不会命中。
- iframe 延迟加载、点击后才显示视频、登录后才出现视频等情况可能需要 `--headed` 人工排查。
- 检测规则只决定“是否把页面当作有视频”；下载能力还取决于 yt-dlp/ffmpeg 能否读取媒体列表和分片。

人机验证与跳转的排查见 [故障排查](troubleshooting.md)。
