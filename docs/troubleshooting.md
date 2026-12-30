# 故障排查

## 先小批量定位

```powershell
# 只处理 5 条并显示浏览器
.\run.bat run bookmarks.html --limit 5 --headed

# 查看数据库状态
.\run.bat status

# 查看最近失败原因
python -c "import sqlite3; c=sqlite3.connect('data/bookmarks.db'); [print(r) for r in c.execute('SELECT url, attempts, last_error FROM DownTable WHERE last_error IS NOT NULL ORDER BY updated_at DESC LIMIT 10')]"
```

如果某条链接失败，`DownTable.last_error` 通常会记录 yt-dlp/ffmpeg 的错误文本。

## 页面跳转到其他域名（反爬/人机验证）

有些站点访问视频页时会先返回一个 HTTP 200 的 HTML，其中没有真正的视频内容，而是混淆过的 JavaScript 验证脚本。验证不通过后，浏览器端才跳转到另一个轮换域名，例如：

```text
https://new-domain.example/?up=<base64>&new=<base64>
```

其中：

- `up` 通常是原站点地址的 Base64；
- `new` 通常是原路径的 Base64；
- 落地域名可能每次请求都不同。

这不是 HTTP 302，也不是 Windows/Ubuntu 的系统差异，而是目标站点的反爬逻辑。排查和实测时可以看到：

- 初始响应是 200，没有 `Location` 跳转头；
- 响应加载验证脚本；
- 自动化 Playwright（Edge/Chrome、无头或全新上下文）可能无法通过验证；
- 普通浏览器、带已有验证 Cookie 的会话，或另一个网络/浏览器环境可能能通过。

当前工具不会绕过人机验证。页面最终落到落地页后通常没有 HLS，因此会被判为无视频（`DeadTable.reason` 中记录等待后未发现媒体链接）。如果某个站点频繁出现这种情况：

1. 先用普通浏览器手动确认该站点是否正常；
2. 确认 Ubuntu 上是否使用的是普通浏览器，而不是同一个 Playwright 自动化环境；
3. 如果 Ubuntu 上也运行本工具但仍能通过，比较两边的浏览器渠道、是否 `--headed`、网络/IP、Cookie 和浏览器版本；
4. 可考虑把这类 `up`/`new` 落地跳转识别为“验证/反爬跳转”并保留重试，但这仍不能保证绕过验证。

## 被判为“无视频”

检查路径是否符合 [检测规则](detection-rule.md)：

- URL 是否 HTTPS；
- path 是否包含 `.m3u8`（不是 query）；
- 响应内容是否为 HLS 列表（`#EXTM3U`）；
- 页面是否需要登录、点击、iframe 延迟加载或更长等待时间；
- 播放地址是否放在外部 `.js` 配置且不含 `.m3u8`。

可以尝试：

```powershell
.\run.bat run bookmarks.html --limit 1 --wait 30 --headed
```

如果页面最终符合规则，工具会识别；如果不属于 HTTPS HLS，当前规则不会处理。

## 404 和其他 HTTP 错误

- 只有主文档返回 HTTP 404，才会进入 `FaultTable`。
- 403、500、超时、网络错误会留在 `DownTable`，下次重试。
- JavaScript 跳转后返回 200 的反爬页不算 404，通常会被当作无视频。
- 软 404（HTTP 200 但页面显示“不存在”）不会进入 `FaultTable`。

## 浏览器启动失败

常见原因和检查：

1. 没有可用浏览器。安装 Edge/Chrome，或执行：

   ```powershell
   python -m playwright install chromium
   ```

2. `--browser` 固定的渠道不存在。改用 `--browser auto` 或已安装渠道。
3. 临时目录权限问题。工具会自动把 `TEMP` / `TMP` 指向项目 `.cache/tmp`。
4. `OPENSSL_CONF` 指向不存在的文件。工具在启动浏览器前会检测并移除失效配置。
5. 如果仍启动失败，查看日志里的“尝试结果”，分别尝试 Edge、Chrome、Chromium。

## HTTPS 证书错误

自签名或证书异常的直播流会下载失败。确认来源可信后，可临时执行：

```powershell
.\run.bat run bookmarks.html --ignore-https-errors
```

该选项同时作用于 Playwright 浏览器和 yt-dlp。

## 下载失败但页面检测到了视频

可能原因：

- HLS 地址带有时效 token，等待过久后失效；
- 分片需要特定 Referer、Cookie 或 Origin；
- 站点有防盗链；
- 码率/分片服务器返回 403/404；
- 流使用 DRM，yt-dlp/ffmpeg 无法获取明文内容；
- 直播流持续录制，触发 `--download-timeout`。

处理方式：

- 查看 `last_error`；
- 缩短 `--wait` 后重试；
- 用 `--headed` 观察页面是否给出验证码；
- 增加 `--download-timeout`（默认 3600 秒）；
- 确保没有同时运行多个下载任务。

## 数据库被锁定或 SQLite 报错

先停止所有正在运行的 `main.py` / `run.bat` 下载进程，再操作数据库。工具没有设计成多进程并发写同一个数据库。

如果某个播放器占用了视频文件，不会影响数据库写入，但删除/移动视频时可能提示文件被占用。

## 重置数据库

完整步骤见 [使用说明](usage.md#重置数据库)。最常见的是停止任务后删除：

```powershell
Remove-Item .\data\bookmarks.db, .\data\bookmarks.db-wal, .\data\bookmarks.db-shm -Force -ErrorAction SilentlyContinue
```

## 测试失败

- 端到端测试需要可用的 Edge/Chrome 或 Playwright Chromium；
- 需要能启动 ffmpeg；
- 测试使用本地 HTTPS 自签名证书，不需要外网；
- 没有浏览器时端到端测试会被跳过；
- 先运行快速单元测试，确认是否是环境问题：

  ```powershell
  python -m unittest tests.test_bookmarks tests.test_cli tests.test_database tests.test_stream_helpers -v
  ```
