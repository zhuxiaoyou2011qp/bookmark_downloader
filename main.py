from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from bookmark_downloader import __version__
from bookmark_downloader.database import Database
from bookmark_downloader.service import BookmarkDownloader, ProcessSummary

logger = logging.getLogger("bookmark_downloader.cli")

COMMANDS = {"run", "import", "download", "status"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description=(
            "从书签 HTML 中导入链接，使用 Playwright 检查 HTTPS HLS（.m3u8）媒体链接并保存视频。"
            "不写子命令时等同于 run。"
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="命令")

    base = argparse.ArgumentParser(add_help=False)
    base.add_argument(
        "--db",
        default="data/bookmarks.db",
        metavar="PATH",
        help="SQLite 数据库路径 (默认: data/bookmarks.db)",
    )
    base.add_argument(
        "--video-dir",
        default="video",
        metavar="DIR",
        help="视频保存目录 (默认: video)",
    )

    runtime = argparse.ArgumentParser(add_help=False)
    runtime.add_argument(
        "--wait",
        type=float,
        default=15.0,
        metavar="SECONDS",
        help="页面加载后等待 HTTPS HLS（.m3u8）媒体链接的秒数 (默认: 15)",
    )
    runtime.add_argument(
        "--headed",
        action="store_true",
        help="显示浏览器窗口，便于调试 (默认无头模式)",
    )
    runtime.add_argument(
        "--browser",
        choices=("auto", "msedge", "chrome", "chromium"),
        default="auto",
        help="使用的浏览器 (默认 auto: Edge → Chrome → Playwright Chromium)",
    )
    runtime.add_argument(
        "--timeout-ms",
        type=int,
        default=60000,
        metavar="MS",
        help="页面打开超时毫秒数 (默认: 60000)",
    )
    runtime.add_argument(
        "--download-timeout",
        type=float,
        default=3600.0,
        metavar="SECONDS",
        help="单个视频下载超时秒数，0 表示不限制 (默认: 3600)",
    )
    runtime.add_argument(
        "--ffmpeg",
        metavar="PATH",
        help="ffmpeg 可执行文件路径 (默认使用 imageio-ffmpeg 自带版本)",
    )
    runtime.add_argument(
        "--ignore-https-errors",
        action="store_true",
        help="忽略 HTTPS 证书错误",
    )
    runtime.add_argument(
        "--limit",
        type=int,
        metavar="N",
        help="本次最多处理 N 条待下载链接",
    )

    run_parser = subparsers.add_parser(
        "run",
        parents=[base, runtime],
        help="导入书签并下载待处理链接",
    )
    run_parser.add_argument(
        "bookmark",
        nargs="?",
        metavar="书签.html",
        help="书签 HTML 路径；省略时交互输入，或自动使用当前目录最新的 bookmarks*.html",
    )

    import_parser = subparsers.add_parser(
        "import",
        parents=[base],
        help="只把书签链接导入 DownTable，不下载",
    )
    import_parser.add_argument(
        "bookmark",
        nargs="?",
        metavar="书签.html",
        help="书签 HTML 路径；省略时交互输入",
    )

    subparsers.add_parser(
        "download",
        parents=[base, runtime],
        help="处理 DownTable 中已有的待下载链接",
    )

    subparsers.add_parser(
        "status",
        parents=[base],
        help="显示三张表的数据量",
    )

    return parser


def _normalize_argv(argv: Sequence[str]) -> List[str]:
    args = list(argv)
    if not args:
        return ["run"]
    if args[0] in COMMANDS:
        return args
    if args[0] in ("-h", "--help", "--version"):
        return args
    return ["run"] + args


def _latest_bookmark() -> Optional[Path]:
    candidates = sorted(
        Path.cwd().glob("bookmarks*.html"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def _resolve_bookmark_path(raw: Optional[str]) -> Path:
    if raw:
        value = raw.strip().strip("\"'")
        path = Path(value).expanduser()
    elif sys.stdin.isatty():
        default = _latest_bookmark()
        hint = f" (直接回车使用 {default.name})" if default else ""
        try:
            value = input(f"请输入书签 HTML 路径{hint}: ").strip().strip("\"'")
        except EOFError as exc:
            raise FileNotFoundError("未提供书签路径（标准输入已结束）") from exc
        path = Path(value).expanduser() if value else (default or Path(""))
    else:
        # Never guess and start bulk-downloading in a non-interactive context.
        path = Path("")

    if not str(path) or not path.is_file():
        raise FileNotFoundError(
            f"书签文件不存在: {path if str(path) else '未提供路径'}"
        )
    return path


def _validate_runtime_args(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    if args.wait < 0:
        parser.error("--wait 不能小于 0")
    if args.timeout_ms <= 0:
        parser.error("--timeout-ms 必须大于 0")
    if args.download_timeout < 0:
        parser.error("--download-timeout 不能小于 0")
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit 必须大于 0")


def _make_service(args: argparse.Namespace) -> BookmarkDownloader:
    return BookmarkDownloader(
        db_path=Path(args.db),
        video_dir=Path(args.video_dir),
        base_dir=Path.cwd(),
        wait_seconds=getattr(args, "wait", 15.0),
        headless=not getattr(args, "headed", False),
        browser=getattr(args, "browser", "auto"),
        timeout_ms=getattr(args, "timeout_ms", 60000),
        ignore_https_errors=getattr(args, "ignore_https_errors", False),
        download_timeout=getattr(args, "download_timeout", 3600.0),
        ffmpeg_path=getattr(args, "ffmpeg", None),
        temp_dir=Path(__file__).resolve().parent / ".cache" / "tmp",
    )


def _print_process_summary(summary: ProcessSummary) -> None:
    print()
    print("处理结果")
    print(f"  检查链接数: {summary.processed}")
    print(f"  成功下载页面: {summary.downloaded_pages}（视频文件 {summary.videos} 个）")
    print(f"  未发现视频: {summary.no_video}")
    print(f"  404 页面: {summary.faults}")
    print(f"  暂留待重试: {summary.retry_later}")


def _cmd_run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    _validate_runtime_args(args, parser)
    bookmark = _resolve_bookmark_path(args.bookmark)
    logger.info("书签文件: %s", bookmark)
    service = _make_service(args)
    try:
        service.import_html(bookmark)
        summary = service.process_pending(limit=args.limit)
    finally:
        service.close()
    _print_process_summary(summary)
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    bookmark = _resolve_bookmark_path(args.bookmark)
    logger.info("书签文件: %s", bookmark)
    service = _make_service(args)
    try:
        service.import_html(bookmark)
    finally:
        service.close()
    return 0


def _cmd_download(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    _validate_runtime_args(args, parser)
    service = _make_service(args)
    try:
        summary = service.process_pending(limit=args.limit)
    finally:
        service.close()
    _print_process_summary(summary)
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    db = Database(Path(args.db))
    try:
        counts = db.counts()
    finally:
        db.close()
    print(f"数据库: {args.db}")
    print(f"待下载 DownTable : {counts['pending']}")
    print(
        f"已处理 DeadTable : {counts['dead']}"
        f"（有视频页面 {counts['dead_downloaded']} / "
        f"无视频页面 {counts['dead_no_video']} / 视频 {counts['videos']} 个）"
    )
    print(f"404 FaultTable  : {counts['fault']}")
    return 0


def _configure_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    _configure_output()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(_normalize_argv(raw_argv))

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )

    try:
        if args.command == "run":
            return _cmd_run(args, parser)
        if args.command == "import":
            return _cmd_import(args)
        if args.command == "download":
            return _cmd_download(args, parser)
        if args.command == "status":
            return _cmd_status(args)
        parser.print_help()
        return 0
    except KeyboardInterrupt:
        print("\n已中断。", file=sys.stderr)
        return 130
    except Exception as exc:
        logger.error("错误: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
