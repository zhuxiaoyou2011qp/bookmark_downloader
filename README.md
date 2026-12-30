# 书签视频下载器

从 Netscape 书签导出文件（`bookmarks_*.html`）中读取链接，存入 SQLite，用 Playwright 打开页面并检查视频流，最后用 yt-dlp + ffmpeg 保存到 `video/`。

只检测 **HTTPS 且 path 包含 `.m3u8`** 的 HLS 媒体列表；默认等待 **15 秒**。

## 文档

| 文档 | 内容 |
| --- | --- |
| [文档目录](docs/README.md) | 全部文档的导航 |
| [使用说明](docs/usage.md) | 安装、命令、参数、数据库重置 |
| [检测规则](docs/detection-rule.md) | HTTPS HLS 判定、主/子列表去重、404 处理 |
| [架构与流程](docs/architecture.md) | 模块职责、数据流、设计取舍 |
| [数据库](docs/database.md) | 三张表结构、状态流转、视频记录 |
| [开发与测试](docs/development.md) | 依赖、测试、浏览器、Git 忽略策略 |
| [故障排查](docs/troubleshooting.md) | 跳转验证、无视频、下载失败、证书问题 |

## 功能

- 解析书签 HTML，保留标题、文件夹路径和 `ADD_DATE`。
- SQLite 三表：`DownTable`（待下载）、`DeadTable`（已处理）、`FaultTable`（HTTP 404）。
- 导入时自动跳过已处理、已存在或已记录 404 的链接。
- Playwright 模拟浏览器，等待期间尝试自动播放并点击常见播放按钮。
- 从网络响应、DOM 和内联脚本中检测 HTTPS HLS 列表，并对 HLS 主列表和子列表去重。
- 支持一个页面包含多个视频。
- 每个视频使用“随机字符串 + 下载时间”命名，例如 `wK7mQ2xR9p_20261230001530.mp4`。
- 404 页面单独记录；未发现视频的页面进入 `DeadTable`；瞬态错误留在 `DownTable` 重试。
- 下载失败不会删除页面记录，错误写入 `last_error`。

## 快速开始

Windows 下推荐使用 `run.bat`。下面的 `bookmarks.html` 是示例文件名，请替换成实际路径：

```powershell
# 导入书签并下载（默认等待 15 秒）
.\run.bat run bookmarks.html

# 只导入
.\run.bat import bookmarks.html

# 处理已有待下载链接
.\run.bat download

# 查看状态
.\run.bat status
```

也可以直接调用 Python 3.10+：

```powershell
python main.py run bookmarks.html
python main.py import bookmarks.html
python main.py download
python main.py status
```

不传书签路径时，交互终端会提示输入；直接回车使用当前目录下最新的 `bookmarks*.html`。非交互环境必须显式传入路径。

完整参数和数据库重置方法见 [使用说明](docs/usage.md)。输入格式可参考 [示例书签](examples/sample_bookmarks.html)。

## 项目结构

```text
.
├─ main.py                   # 命令行入口
├─ bookmark_downloader/
│  ├─ bookmarks.py           # 书签解析
│  ├─ database.py            # SQLite 三表与状态迁移
│  ├─ browser.py             # Playwright 页面检查、HTTPS HLS 捕获
│  ├─ downloader.py          # yt-dlp/ffmpeg 下载
│  ├─ service.py             # 总流程编排
│  └─ utils.py
├─ tests/                    # 单元测试与本地 HTTPS 端到端测试
├─ docs/                     # 项目文档
├─ examples/                 # 虚构示例书签
├─ data/                     # 默认数据库位置（数据库文件被忽略）
├─ requirements.txt
├─ setup.ps1                 # Windows 安装脚本（清华 PyPI 镜像）
└─ run.bat                   # 优先调用项目内 Python 环境
```

## 环境与依赖

- Python 3.10+；已在 Python 3.12.10 / Windows 验证。
- `playwright`：页面检查和视频流捕获。
- `yt-dlp`：下载 HTTPS HLS。
- `imageio-ffmpeg`：提供 ffmpeg，用于合并/封装。

安装：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` 会优先使用 `.python` 或 `.venv`，并用清华 PyPI 镜像安装依赖；没有本机 Edge/Chrome 时会从 npmmirror 安装 Playwright Chromium。浏览器选择顺序为 Edge → Chrome → Playwright Chromium。

## 本地数据与 Git

以下内容不会进入版本库：

- Python 环境：`.python/`、`.venv/`、`env/`、`venv/`；
- 数据库：`*.db`、`*.sqlite*`、`*.db-*`、`data/backup/`；
- 视频输出：`video/`；
- 根目录本地书签导出：`bookmarks*.html`；
- 运行缓存：`.cache/`、`.tmp/`、`__pycache__/`。

`data/.gitkeep` 用于保留数据目录；`video/` 在首次下载时自动创建。真实的本地书签可能包含隐私链接，因此默认忽略；仓库中的 [examples/sample_bookmarks.html](examples/sample_bookmarks.html) 使用虚构地址。

## 测试

```powershell
python -m unittest discover -s tests -v
```

测试包含书签解析、CLI 默认参数、数据库状态迁移、检测规则、HLS 去重，以及使用本地 HTTPS 自签名证书的端到端下载测试。当前共 15 个测试；没有可用浏览器时，端到端测试会跳过。

## 限制

- 仅支持 HTTPS HLS（path 包含 `.m3u8`），不处理 RTMP、HTTP HLS、DASH、普通 MP4 直链。
- 不破解 DRM；需要登录、验证码或人机验证的页面可能被判为无视频。
- 站点通过 JavaScript 反爬跳转到其他域名时，当前工具不会绕过验证。
- 默认会访问书签中的全部链接；使用 `--limit` 小批量验证。请遵守目标网站条款，仅下载你有权保存的内容。

更多细节和排查方法见 [文档目录](docs/README.md)、[故障排查](docs/troubleshooting.md)。
