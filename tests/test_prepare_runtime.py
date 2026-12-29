"""运行目录相对链接的实际迁移与错误保护验证，不访问真实模型内容。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
import prepare_runtime as runtime


class PrepareRuntimeTests(unittest.TestCase):
    def test_relative_directory_link_still_works_after_project_move(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name) / "original"
            target = root / "runtime" / "models"
            target.mkdir(parents=True)
            (target / "marker.txt").write_text("resource", encoding="utf-8")
            link = root / "upstream" / "AppData" / "models"
            runtime._ensure_directory_link(link, target)
            runtime._ensure_directory_link(link, target)
            self.assertFalse(Path(os.readlink(link)).is_absolute())

            moved = root.rename(Path(temp_name) / "moved 中文 100%")
            moved_link = moved / "upstream" / "AppData" / "models"
            self.assertEqual(moved_link.resolve(), (moved / "runtime" / "models").resolve())
            self.assertEqual((moved_link / "marker.txt").read_text(encoding="utf-8"), "resource")

    def test_existing_directory_and_wrong_link_are_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            target = root / "expected"
            original = root / "original"
            original.mkdir()
            (original / "marker.txt").write_text("keep", encoding="utf-8")
            with self.assertRaises(runtime.ProjectConfigError):
                runtime._ensure_directory_link(original, target)
            self.assertEqual((original / "marker.txt").read_text(encoding="utf-8"), "keep")

            link = root / "link"
            link.symlink_to("original", target_is_directory=True)
            with self.assertRaises(runtime.ProjectConfigError):
                runtime._ensure_directory_link(link, target)
            self.assertEqual(os.readlink(link), "original")
            self.assertEqual((link / "marker.txt").read_text(encoding="utf-8"), "keep")

    def test_symlink_permission_failure_is_actionable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name, mock.patch.object(
            Path, "symlink_to", side_effect=PermissionError("privilege missing")
        ):
            root = Path(temp_name)
            with self.assertRaisesRegex(runtime.ProjectConfigError, "开发者模式或以管理员权限"):
                runtime._ensure_directory_link(root / "link", root / "target")

    def test_two_starters_creating_same_link_accept_identical_result(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            target, link = root / "target", root / "link"
            real_symlink = Path.symlink_to

            def another_starter(path, destination, **kwargs):
                real_symlink(path, destination, **kwargs)
                raise FileExistsError("other starter won the race")

            with mock.patch.object(Path, "symlink_to", autospec=True, side_effect=another_starter):
                runtime._ensure_directory_link(link, target)
            self.assertEqual(link.resolve(), target.resolve())


if __name__ == "__main__":
    unittest.main()
