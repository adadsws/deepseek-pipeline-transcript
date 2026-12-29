"""核验统一文案的真实语义、署名前后结果及完整状态日志。"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import headless_batch as batch
from videocaptioner_batch_status import compact_status, completed_status, format_status, transcription_status, translation_status


class BatchStatusTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for name, value in [("INTRO_SUBTITLE_ENABLED", True), ("INTRO_SUBTITLE_TEXT", "中性署名"),
                            ("INTRO_SUBTITLE_DURATION_MS", 3000)]:
            patch = mock.patch.object(batch, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, entries):
        source, output = self.root / "source.srt", self.root / "output.srt"
        source.write_text("\n\n".join(f"{i}\n{timeline}\n{text}" for i, (timeline, text) in enumerate(entries, 1)) + "\n", encoding="utf-8")
        return batch.write_srt_with_intro_details(source, output), output.read_text(encoding="utf-8")

    def test_intro_added_retained_and_repositioned_follow_actual_timelines(self):
        cue = ("00:00:05,000 --> 00:00:06,000", "真实字幕")
        for old, expected in [(None, "已添加署名"), ("00:00:00,000 --> 00:00:03,000", "已保留署名"),
                              ("00:00:01,000 --> 00:00:04,000", "已调整署名位置")]:
            with self.subTest(old=old):
                entries = ([(old, "中性署名")] if old else []) + [cue]
                result, text = self.write(entries)
                self.assertEqual(result.status, expected)
                self.assertEqual(result.real_count, 1)
                self.assertEqual(text.count("中性署名"), 1)

    def test_intro_deduplication_is_not_reported_as_new_addition(self):
        for timelines, expected in [
            (["00:00:00,000 --> 00:00:03,000", "00:00:01,000 --> 00:00:04,000"], "已去重署名"),
            (["00:00:01,000 --> 00:00:04,000", "00:00:02,000 --> 00:00:05,000"], "已去重并调整署名位置"),
        ]:
            with self.subTest(expected=expected):
                result, text = self.write([(t, "中性署名") for t in timelines] + [("00:00:05,000 --> 00:00:06,000", "正文")])
                self.assertEqual(result.status, expected)
                self.assertEqual(text.count("中性署名"), 1)

    def test_disabled_empty_and_invalid_duration_never_claim_added(self):
        for name, value, expected in [("INTRO_SUBTITLE_ENABLED", False, "未启用"),
                                      ("INTRO_SUBTITLE_TEXT", "", "未配置文字"),
                                      ("INTRO_SUBTITLE_DURATION_MS", 0, "署名时长无效")]:
            with self.subTest(reason=expected), mock.patch.object(batch, name, value):
                result, text = self.write([("00:00:05,000 --> 00:00:06,000", "正文")])
                self.assertEqual(result.status, "已跳过署名：" + expected)
                self.assertFalse(result.intro_present)
                self.assertNotIn("中性署名", text)

    def test_no_gap_and_removed_old_credit_are_distinguished(self):
        result, _ = self.write([("00:00:00,000 --> 00:00:02,000", "正文")])
        self.assertEqual(result.status, "已跳过署名：无可用时间段")
        with mock.patch.object(batch, "INTRO_SUBTITLE_ENABLED", False):
            result, text = self.write([("00:00:00,000 --> 00:00:03,000", "中性署名"),
                                       ("00:00:05,000 --> 00:00:06,000", "正文")])
        self.assertEqual(result.status, "已移除署名：未启用")
        self.assertNotIn("中性署名", text)

    def test_processing_waiting_retry_and_terminal_statuses_stay_distinct(self):
        self.assertEqual(transcription_status("转换音频中"), "音频转换中")
        self.assertEqual(transcription_status("转录完成"), "后处理等待中：已完成转录")
        self.assertEqual(format_status("转录完成（原始 10 句）"), "后处理等待中：已完成转录（原始 10 条）")
        self.assertEqual(translation_status("50% 翻译中", retry=True), "重新翻译中：成品字幕缺句")
        self.assertEqual(format_status("翻译重试：处理中"), "重新翻译中：成品字幕缺句")
        for text in ["重复任务等待中", "字幕输出等待中", "资源等待中：CPU 70%>60%", "启动间隔等待中"]:
            self.assertEqual(format_status(text), text)
        self.assertNotIn("其他窗口", completed_status("reused", 10, "已跳过署名处理：复用成品"))

    def test_failed_publication_never_claims_credit_was_added(self):
        video = self.root / "sample.mp4"
        video.write_bytes(b"not decoded: existing subtitle route")
        subtitle = video.with_suffix(".srt")
        subtitle.write_text("1\n00:00:05,000 --> 00:00:06,000\n正文\n", encoding="utf-8")
        original = subtitle.read_bytes()
        progress = mock.Mock()
        with mock.patch.object(batch, "_publish_srt_atomically", side_effect=batch.CoordinationError("目标字幕已被其他程序新增或修改")):
            result = batch.process_video(video, batch.BatchConfig("en", "zh-Hans"), "", progress, False)
        self.assertEqual(result.status, "error")
        self.assertEqual(result.intro_status, "")
        self.assertEqual(result.status_message, "已失败：目标字幕已变化，已保留现有字幕")
        self.assertEqual(subtitle.read_bytes(), original)
        self.assertNotIn("已添加署名", str(progress.update.call_args_list))

    def test_narrow_terminal_retains_primary_state_and_actual_intro_result(self):
        message = completed_status("updated_existing", 15, "已保留署名")
        trace = []
        with mock.patch.object(batch, "_enable_console_cursor_rewrite", return_value=True), mock.patch.object(
            batch.shutil, "get_terminal_size", return_value=os.terminal_size((80, 24))
        ), mock.patch.object(batch.sys, "stdout", io.StringIO()):
            progress = batch.ConsoleProgress(1, on_status=trace.append)
            progress.begin(1, Path("very-long-name.mp4")).update(100, message)
        line = progress._states[1].rendered_lines[0]
        self.assertIn("已处理", line)
        self.assertIn("署名保留", line)
        self.assertIn("very-long-name.mp4", line)
        self.assertLessEqual(batch._display_width(line), 72)
        self.assertEqual(trace[-1]["status_message"], message)

    def test_long_statuses_reserve_at_least_half_the_body_for_the_video_path(self):
        cases = [
            completed_status("success", 1000, "已添加署名"),
            completed_status("updated_existing", 1000, "已去重并调整署名位置"),
            completed_status("reused", 1000, "已跳过署名处理：复用成品"),
            "后处理等待中：已完成转录（原始 1000 条）",
            "翻译准备中：已清理源字幕（1000 → 900 条）",
            "重新翻译中：译文不完整，完整上下文修复",
            "资源等待中：CPU 73.0% > 60%",
            "已失败：目标字幕已变化，已保留现有字幕",
        ]
        video = Path("V:/很长的中性测试目录/更深一层/中性影片_0123456789.mp4")
        for columns in (80, 100, 120, 160):
            for message in cases:
                with self.subTest(columns=columns, message=message), mock.patch.object(
                    batch, "_enable_console_cursor_rewrite", return_value=True
                ), mock.patch.object(batch.shutil, "get_terminal_size", return_value=os.terminal_size((columns, 24))), mock.patch.object(
                    batch.sys, "stdout", io.StringIO()
                ):
                    progress = batch.ConsoleProgress(405)
                    progress.begin(11, video).update(100, message)
                    state = progress._states[11]
                line = state.rendered_lines[0]
                path = line.rsplit(" | ", 1)[-1]
                body = columns - batch.CONSOLE_WRAP_SAFETY_COLUMNS - batch._display_width(progress._progress_line(state) + " |  | ")
                self.assertTrue(path.endswith(".mp4"), line)
                self.assertGreaterEqual(batch._display_width(path), min(batch._display_width(str(video)), (body + 1) // 2) - 1, line)
                self.assertLessEqual(batch._display_width(line), columns - batch.CONSOLE_WRAP_SAFETY_COLUMNS)

    def test_compact_statuses_distinguish_results_waits_and_retry(self):
        cases = {
            completed_status("success", 15, "已添加署名"): "已生成15条/署名新增",
            completed_status("updated_existing", 15, "已保留署名"): "已处理15条/署名保留",
            completed_status("reused", 15, "已跳过署名处理：复用成品"): "已复用15条/署名未处理",
            "重新翻译中：成品字幕缺句": "重新翻译中",
            "后处理等待中：已完成转录（原始 15 条）": "后处理等待中",
            "资源等待中：物理内存 70.0% > 60%": "内存超限等待中",
            "资源读数等待中：显存读数无效": "读数等待中",
            "重复任务等待中": "重复等待中",
            "字幕输出等待中": "输出等待中",
        }
        for full, short in cases.items():
            with self.subTest(full=full):
                self.assertEqual(compact_status(full), short)

    def test_redirected_output_does_not_drop_full_terminal_details(self):
        message = completed_status("updated_existing", 1000, "已跳过署名：无可用时间段")
        with mock.patch.object(batch, "_enable_console_cursor_rewrite", return_value=False):
            progress = batch.ConsoleProgress(1)
            handle = progress.begin(1, Path("sample.mp4"))
            handle.update(100, message)
        joined = "".join(line.strip() for line in progress._states[1].rendered_lines[1:-1])
        self.assertEqual(joined, message)


if __name__ == "__main__":
    unittest.main()
