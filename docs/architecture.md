# 架构与流程

## 总览

项目是一个命令行工具：解析 Netscape 书签 HTML，把链接写入 SQLite，然后用 Playwright 打开页面、检测 HTTPS HLS 媒体列表，最后用 yt-dlp 下载、用 ffmpeg 合并封装。

```mermaid
flowchart TD
    A["书签 HTML"] --> B["解析 A 标签"]
    B --> C["导入三表去重"]
    C --> D["写入 DownTable"]
    D --> E["读取待下载链接"]
    E --> F["Playwright 打开页面并等待 15 秒"]
    F --> G{"主文档 HTTP 404?"}
    G -- 是 --> H["FaultTable"]
    G -- 否 --> I{"发现 HTTPS HLS (.m3u8)?"}
    I -- 否 --> J["DeadTable / no_video"]
    I -- 是 --> K["去重 HLS 主/子列表"]
    K --> L["yt-dlp 下载 + ffmpeg 封装"]
    L --> M{"至少保存一个视频?"}
    M -- 是 --> N["DeadTable / downloaded"]
    M -- 否 --> O["保留 DownTable 并记录 last_error"]
```

## 模块职责

| 文件 | 职责 |
| --- | --- |
| [main.py](../main.py) | 命令行参数、路径解析、日志、退出码、汇总输出 |
| [bookmarks.py](../bookmark_downloader/bookmarks.py) | 递归解析书签文件夹、标题、`ADD_DATE` |
| [database.py](../bookmark_downloader/database.py) | 建表、导入去重、待下载查询、三表状态迁移 |
| [browser.py](../bookmark_downloader/browser.py) | Playwright 启动、页面检查、HLS 捕获、主/子列表去重 |
| [downloader.py](../bookmark_downloader/downloader.py) | 定位 ffmpeg、调用 yt-dlp 下载 HLS、清理临时输出 |
| [service.py](../bookmark_downloader/service.py) | 串联导入、检查、下载、写库，生成汇总 |
| [utils.py](../bookmark_downloader/utils.py) | 时间、路径显示、随机文件名、运行环境修正 |

## 处理流程

### 1. 导入

- `read_bookmarks()` 读取 HTML 中的所有 `<A HREF="...">`。
- 只接受 `http://` 和 `https://` 链接；`javascript:`、`file://` 等被跳过并计数。
- 导入时依次检查 `DeadTable`、`DownTable`、`FaultTable`，命中任一表就跳过。
- 新链接写入 `DownTable`，并保存标题、文件夹路径、`ADD_DATE` 和来源文件。

### 2. 页面检查

- 每条待下载链接在独立的浏览器上下文中打开，避免 Cookie 和登录态互相污染。
- 浏览器默认按 `msedge` → `chrome` → Playwright Chromium 顺序尝试。
- 默认等待 15 秒，期间尝试自动播放 `<video>` 并点击常见播放按钮。
- 收集 HTTPS 且路径包含 `.m3u8` 的 HLS 列表，来源包括：
  - 浏览器网络响应；
  - DOM 中的 `<video>` / `<source>`；
  - HTML 和内联脚本中的 URL。
- 捕获到的主列表会解析变体、音频和 I-frame 子列表，避免把同一个视频的多个码率重复下载。

### 3. 结果分流

- 主文档 HTTP 404：移入 `FaultTable`。
- 其他 HTTP 错误、网络错误、浏览器异常：保留在 `DownTable`，记录 `last_error` 和尝试次数。
- 未发现符合规则的 HLS：移入 `DeadTable`，`status='no_video'`。
- 发现视频流：逐个下载；至少成功一个则移入 `DeadTable`，`status='downloaded'`。

### 4. 下载

- yt-dlp 负责 HLS 主列表、子列表、密钥和分片请求。
- 每个成功视频使用独立文件名，格式为：

  ```text
  <10位随机字母数字>_<YYYYMMDD_HHMMSS>.<mp4|mkv>
  ```

- ffmpeg 由 `imageio-ffmpeg` 提供，用于 yt-dlp 的合并/封装。
- 单个视频下载超过 `--download-timeout`（默认 3600 秒）会中止。
- 下载失败时会清理该次任务的临时文件和半成品。

## 关键设计

| 主题 | 设计 |
| --- | --- |
| 默认等待 | 15 秒；可用 `--wait` 覆盖 |
| 视频检测 | 仅 HTTPS + 路径包含 `.m3u8` + HLS 列表 |
| 页面渲染 | Playwright 真实浏览器，不用纯 HTTP 请求库替代 |
| 下载引擎 | yt-dlp 负责 HLS 网络下载，ffmpeg 负责合并/封装 |
| 去重 | 导入时查三表；运行期间用数据库唯一约束与 URL 字典去重 |
| 失败重试 | 瞬态错误留在 `DownTable`，下次 `download`/`run` 重试 |
| 并发 | 默认串行处理，避免同一数据库被多个进程同时写入 |
| 视频文件 | 默认保存到 `video/`，数据库只保存元数据和文件路径 |

## 运行时目录

| 路径 | 说明 | Git |
| --- | --- | --- |
| `data/bookmarks.db` | 默认 SQLite 数据库 | 忽略 |
| `video/` | 默认视频输出目录，首次运行时创建 | 忽略 |
| `.cache/tmp/` | Playwright 浏览器临时目录 | 忽略 |
| `.python/`、`.venv/` | 本地 Python 环境 | 忽略 |

更多细节见 [检测规则](detection-rule.md)、[数据库](database.md) 和 [开发与测试](development.md)。
