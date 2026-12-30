# 使用说明

## 环境要求

- Python **3.10 及以上**（当前在 Python 3.12.10 / Windows 上测试）。
- Windows 可使用已安装的 Edge 或 Chrome；Linux/macOS 可使用 Chrome 或安装 Playwright Chromium。
- 不需要单独安装 ffmpeg：`imageio-ffmpeg` 自带 ffmpeg。
- 需要能访问目标站点和 PyPI 镜像。

## 安装

仓库不包含 `.python`、`.venv` 等本地 Python 环境，新环境需要先安装依赖。

### Windows 一键安装

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` 会：

1. 优先使用当前项目已有的 `.python` 或 `.venv`；
2. 如果都没有，用系统 Python 3.10+ 创建 `.venv`；
3. 从清华 PyPI 镜像安装 `requirements.txt`；
4. 如果系统没有 Edge/Chrome，从 npmmirror 下载 Playwright Chromium。

### 手动安装

```powershell
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
python -m playwright install chromium
```

如果本机已经有 Edge/Chrome，第二步可以省略；浏览器会按 Edge → Chrome → Playwright Chromium 的顺序自动选择。

当前目录下生成的 `run.bat` 会优先查找：

1. `.python\python.exe`
2. `.venv\Scripts\python.exe`
3. 系统 `python`

## 命令

Windows 下推荐使用 `run.bat`：

```powershell
# 导入书签并开始处理
.\run.bat run bookmarks.html

# 只导入，不访问网站
.\run.bat import bookmarks.html

# 处理 DownTable 中已有的待下载链接
.\run.bat download

# 查看数据库数量
.\run.bat status
```

也可以直接调用模块入口：

```powershell
python main.py run bookmarks.html
python main.py import bookmarks.html
python main.py download
python main.py status
```

不写子命令时等同于 `run`：

```powershell
.\run.bat bookmarks.html
.\run.bat
```

`run` / `import` 不传书签路径时：

- 交互终端会提示输入路径；
- 直接回车会使用当前目录下最新的 `bookmarks*.html`；
- 非交互环境下会报错，避免无人值守时自动开始批量下载。

书签输入格式可参考 [examples/sample_bookmarks.html](../examples/sample_bookmarks.html)。

## 常用参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--db PATH` | `data/bookmarks.db` | SQLite 数据库路径 |
| `--video-dir DIR` | `video` | 视频保存目录 |
| `--wait SECONDS` | `15` | 页面加载后等待 HLS 媒体链接的秒数 |
| `--limit N` | 不限制 | 本次最多处理 N 条待下载链接 |
| `--headed` | 无头模式 | 显示浏览器窗口，方便人工排查 |
| `--browser auto\|msedge\|chrome\|chromium` | `auto` | 指定浏览器 |
| `--timeout-ms MS` | `60000` | 页面打开超时 |
| `--download-timeout SECONDS` | `3600` | 单个视频下载超时；`0` 表示不限制 |
| `--ffmpeg PATH` | 自动查找 | 指定 ffmpeg 路径 |
| `--ignore-https-errors` | 关闭 | 忽略 HTTPS 证书错误（浏览器和 yt-dlp 同时生效） |

示例：

```powershell
# 小批量验证并显示浏览器
.\run.bat run bookmarks.html --limit 5 --headed

# 指定数据库和视频目录
.\run.bat run bookmarks.html --db data\test.db --video-dir D:\videos

# 显式等待 30 秒
.\run.bat run bookmarks.html --wait 30
```

`run` 会先导入书签，再处理 **DownTable 中全部待下载链接**（包括以前遗留的，不仅本次新增）。如果只想处理已有队列，使用 `download`。

## 处理结果

| 情况 | 结果 |
| --- | --- |
| 新增且未处理过 | 写入 `DownTable` |
| 页面 HTTP 404 | 移入 `FaultTable` |
| 未发现符合规则的 HTTPS HLS | 移入 `DeadTable`，`status='no_video'` |
| 至少保存一个视频 | 移入 `DeadTable`，`status='downloaded'` |
| 其他 HTTP 错误、网络错误、下载失败 | 留在 `DownTable`，累加 `attempts`、记录 `last_error` |

默认视频目录为 `video/`，首次运行自动创建。每个视频的文件名由随机字符串和本地下载时间组成，例如：

```text
wK7mQ2xR9p_20261230001530.mp4
```

> 同一页面的多个视频会分别保存。`DeadTable.videos_json` 记录文件名、路径、协议、流地址、下载时间和文件大小。

## 数据库

- 默认路径：`data/bookmarks.db`。
- 表结构、字段和状态流转见 [数据库文档](database.md)。
- 首次运行自动建表，不需要手工执行 SQL。

### 重置数据库

先停止正在运行的下载任务，再执行：

```powershell
# 可选：备份
New-Item -ItemType Directory -Force .\data\backup | Out-Null
Copy-Item .\data\bookmarks.db* .\data\backup\

# 删除数据库和 WAL 文件，下一次运行会重建空表
Remove-Item .\data\bookmarks.db, .\data\bookmarks.db-wal, .\data\bookmarks.db-shm -Force -ErrorAction SilentlyContinue

# 可选：删除已下载的视频
Get-ChildItem .\video -File -Force | Remove-Item -Force

# 重新检查
.\run.bat status
```

如果不需要删除数据库文件，也可以只清空三张表：

```powershell
python -c "import sqlite3; c=sqlite3.connect('data/bookmarks.db'); c.executescript('DELETE FROM DownTable; DELETE FROM DeadTable; DELETE FROM FaultTable;'); c.commit(); c.close()"
```

注意：

- 只删除数据库而保留视频时，重新下载会生成新的随机文件名，旧视频仍留在 `video/`。
- 已进入 `DeadTable` / `FaultTable` 的链接不会自动重新检测。
- 不使用默认路径时，请替换成 `--db`、`--video-dir` 对应的路径。

## 日志与状态

- `status` 显示待下载、已处理（有视频/无视频/视频总数）和 404 数量。
- 下载过程中会逐条打印检查、发现流、保存文件名和失败原因。
- 需要排查时先使用 `--limit` 和 `--headed` 小批量运行；详细问题见 [故障排查](troubleshooting.md)。

## 注意

- 不要同时运行多个下载进程写同一个数据库，以免重复处理或数据库锁竞争。
- 默认会访问书签中的全部链接，请确认目标网站访问频率和内容合规性。
