from __future__ import annotations

import unittest

from main import _normalize_argv, build_parser


class CliArgumentTests(unittest.TestCase):
    def test_path_shorthand_becomes_run_with_fifteen_second_default(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            _normalize_argv(["bookmarks.html", "--limit", "2", "--video-dir", "videos"])
        )
        self.assertEqual(args.command, "run")
        self.assertEqual(args.bookmark, "bookmarks.html")
        self.assertEqual(args.wait, 15.0)
        self.assertEqual(args.limit, 2)
        self.assertEqual(args.video_dir, "videos")
        self.assertFalse(args.headed)

    def test_download_subcommand_defaults(self) -> None:
        parser = build_parser()
        args = parser.parse_args(_normalize_argv(["download"]))
        self.assertEqual(args.command, "download")
        self.assertEqual(args.wait, 15.0)
        self.assertEqual(args.browser, "auto")
        self.assertEqual(args.db, "data/bookmarks.db")
        self.assertEqual(args.video_dir, "video")

    def test_no_arguments_defaults_to_run(self) -> None:
        parser = build_parser()
        args = parser.parse_args(_normalize_argv([]))
        self.assertEqual(args.command, "run")
        self.assertIsNone(args.bookmark)


if __name__ == "__main__":
    unittest.main()
