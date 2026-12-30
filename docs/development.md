# 开发与测试

## 环境

- Python 3.10+；当前已在 Python 3.12.10 / Windows 验证。
- 依赖见 [requirements.txt](../requirements.txt)：

  | 依赖 | 用途 |
  | --- | --- |
  | `playwright` | 真实浏览器页面打开、视频流捕获 |
  | `imageio-ffmpeg` | 提供 ffmpeg，供 yt-dlp 合并/封装 |
  | `yt-dlp` | HLS 列表、分片和密钥下载 |

- 浏览器可使用系统 Edge/Chrome，或执行 `python -m playwright install chromium` 安装 Playwright Chromium。

安装命令：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

或手动执行：

```powershell
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

## 项目结构

```text
.
├─ main.py                   # CLI 入口
├─ bookmark_downloader/
│  ├─ bookmarks.py           # 书签解析
│  ├─ database.py            # SQLite 三表与状态迁移
│  ├─ browser.py             # Playwright 页面检查、HLS 捕获
│  ├─ downloader.py          # yt-dlp + ffmpeg 下载
│  ├─ service.py             # 总流程编排
│  └─ utils.py
├─ tests/                    # 单元测试与本地 HTTPS 端到端测试
├─ docs/                     # 项目文档
├─ examples/                 # 示例书签
├─ data/                     # 运行数据目录（数据库被忽略）
├─ video/                    # 视频输出目录（被忽略，运行时创建）
├─ requirements.txt
├─ setup.ps1
└─ run.bat
```

## 运行与测试

```powershell
# 完整测试（包含本地 HTTPS 端到端测试）
python -m unittest discover -s tests -v

# 只运行快速单元测试
python -m unittest tests.test_bookmarks tests.test_cli tests.test_database tests.test_stream_helpers -v
```

当前测试覆盖：

- 书签 HTML 嵌套目录、实体、`ADD_DATE`；
- CLI 默认参数，包括 15 秒等待；
- 三表创建、状态迁移、重复导入跳过；
- HTTPS HLS 检测规则、主/子列表去重、随机视频命名；
- yt-dlp 命令参数、`--ignore-https-errors`；
- 本地 HTTPS 站点端到端下载：两个 HLS 视频、无视频、404、重复链接；
- HTTP HLS、RTMP、`.m3u`、MP4、query 中 `.m3u8` 等排除场景。

端到端测试使用 [tests/certs](../tests/certs) 下的 localhost 自签名证书。测试证书仅用于本地 HTTPS 测试，不是生产凭据。没有可用浏览器时，端到端测试会跳过，其余测试仍可运行。

## 本地测试注意事项

- 端到端测试会启动真实浏览器并调用 yt-dlp/ffmpeg，建议在本地开发机上运行。
- 测试不使用真实书签文件，避免访问外部站点。
- 测试临时目录会自动清理；运行时浏览器缓存位于 `.cache/tmp/`，该目录被 Git 忽略。
- 如果同时有其他下载任务正在运行，避免清理 `.cache/` 和 `video/`。

## 浏览器与证书

浏览器选择顺序：

1. 系统 Edge（`msedge`）
2. 系统 Chrome（`chrome`）
3. Playwright Chromium（`chromium`）

`--browser` 可固定其中一种。浏览器启动前会：

- 把 `TEMP` / `TMP` 指向项目 `.cache/tmp`，避免系统临时目录不可写；
- 如果 `OPENSSL_CONF` 指向不存在的文件，会移除该环境变量，避免 Playwright 的 Node 进程启动失败。

调试可用：

```powershell
.\run.bat run bookmarks.html --limit 5 --headed
```

## Git 忽略策略

仓库只保存代码、测试、文档和示例数据。以下内容被 [.gitignore](../.gitignore) 忽略：

- Python 环境：`.python/`、`.venv/`、`env/`、`venv/`；
- 数据库：`*.db`、`*.sqlite*`、`*.db-*`、`data/backup/`；
- 视频输出：`video/`；
- 本地书签导出：根目录下的 `bookmarks*.html`（可能包含私人链接）；
- 运行缓存：`.cache/`、`.tmp/`、`__pycache__/`、`*.py[cod]`。

示例书签放在 [examples/sample_bookmarks.html](../examples/sample_bookmarks.html)，内容为虚构链接，可以安全提交。

检查忽略是否生效：

```powershell
git check-ignore -v .python .venv data/bookmarks.db video bookmarks.html
```

提交前建议确认：

```powershell
git status --short
```

如果确实需要把某个本地书签文件纳入版本库，可以用 `git add -f` 强制添加，但要注意其中可能包含的隐私信息。
