# 数据库

默认数据库是 `data/bookmarks.db`，首次运行时自动创建。使用 Python 标准库 `sqlite3`，开启 WAL 模式。

数据库文件、WAL 文件和备份目录都被 Git 忽略；`data/.gitkeep` 仅用于保留目录结构。

## 三张表

三张表的名称固定为：

- `DownTable`：待处理链接；
- `DeadTable`：已处理链接（有视频或无视频）；
- `FaultTable`：HTTP 404 页面。

三张表都以自增 `id` 作为主键，`url` 唯一。

### DownTable

| 字段 | 类型/说明 |
| --- | --- |
| `id` | 自增主键 |
| `url` | 唯一链接 |
| `title` | 书签标题 |
| `folder` | 书签文件夹路径 |
| `add_date` | 书签 `ADD_DATE`（Unix 时间戳，可为空） |
| `source_file` | 来源书签 HTML 的绝对路径 |
| `imported_at` | 首次导入时间 |
| `updated_at` | 最近更新时间 |
| `attempts` | 处理失败次数 |
| `last_error` | 最近一次错误信息 |

### DeadTable

| 字段 | 类型/说明 |
| --- | --- |
| `id` | 自增主键 |
| `url` | 唯一链接 |
| `title` / `folder` / `add_date` / `source_file` | 书签信息 |
| `status` | `downloaded` 或 `no_video` |
| `has_video` | 是否保存了视频（0/1） |
| `video_count` | 视频数量 |
| `videos_json` | 视频信息 JSON 数组 |
| `reason` | 无视频原因、部分下载失败原因等 |
| `final_url` | 页面最终 URL |
| `page_title` | 页面标题 |
| `finished_at` | 完成时间 |
| `created_at` | 原始导入时间 |

### FaultTable

| 字段 | 类型/说明 |
| --- | --- |
| `id` | 自增主键 |
| `url` | 唯一链接 |
| `title` / `folder` / `add_date` / `source_file` | 书签信息 |
| `status_code` | HTTP 状态码（当前为 404） |
| `reason` | 错误描述 |
| `final_url` | 页面最终 URL |
| `page_title` | 页面标题 |
| `fault_at` | 发现 404 的时间 |
| `created_at` | 原始导入时间 |

## 状态流转

```mermaid
flowchart LR
    D["DownTable"] -->|HTTP 404| F["FaultTable"]
    D -->|无符合规则的 HLS| N["DeadTable / no_video"]
    D -->|至少保存一个视频| V["DeadTable / downloaded"]
    D -->|403、5xx、网络错误、下载失败| D
```

- 一条链接只会存在于三张表中的一张。
- 转入 `DeadTable` 或 `FaultTable` 时，会从 `DownTable` 删除。
- 瞬态失败不移动记录，只增加 `attempts` 并写入 `last_error`。
- 404 以外的 HTTP 错误不会进入 `FaultTable`。

## 导入去重

导入书签时，每条链接按以下顺序检查：

1. 已在 `DeadTable` → 跳过（已处理）；
2. 已在 `DownTable` → 跳过（待处理）；
3. 已在 `FaultTable` → 跳过（404）；
4. 否则插入 `DownTable`。

同一份书签重复运行不会产生重复的待下载记录，也不会把已处理链接重新放回待下载表。

## videos_json 格式

`videos_json` 是一个 JSON 数组。每个下载成功的视频对应一项：

```json
[
  {
    "file": "video/wK7mQ2xR9p_20261230001530.mp4",
    "filename": "wK7mQ2xR9p_20261230001530.mp4",
    "protocol": "hls",
    "stream_url": "https://cdn.example.com/master.m3u8?token=...",
    "download_time": "2026-12-30T00:15:30+08:00",
    "size_bytes": 12345678
  }
]
```

- 文件在项目目录内时，`file` 保存相对路径；在项目外时保存绝对路径。
- 一个页面可以有多个视频，每条记录独立保存。
- 一个页面部分流下载失败、但至少有一个成功时，页面进入 `DeadTable`，失败信息写入 `reason`。

## 查看数据

```powershell
# CLI 汇总
.\run.bat status

# 查看待下载链接
python -c "import sqlite3; c=sqlite3.connect('data/bookmarks.db'); [print(r) for r in c.execute('SELECT url, attempts, last_error FROM DownTable LIMIT 20')]"
```

## 重置与备份

重置步骤见 [使用说明](usage.md#重置数据库)。常见情况：

- 希望全部重新检测：删除数据库文件，可选同时清空视频。
- 只希望重试部分失败链接：从 `DownTable` 中保留即可；`download` 会继续重试。
- 希望重新处理已进入 `DeadTable` 的链接：删除对应 `DeadTable` 记录后重新导入，或整体重置。

## 并发

SQLite 已开启 WAL，但工具本身是按串行流程设计的。不要同时启动多个会写同一个数据库的下载进程，以免重复下载或出现写锁冲突。
