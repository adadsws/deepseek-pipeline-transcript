"""三项门槛与跨进程所有权测试；真实 BAT/原生转录另由验收脚本执行。"""

from __future__ import annotations

import json
import os
import queue
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local_patch"))
from videocaptioner_batch_coordination import (
    BatchCoordinator, CoordinationError, ResourceSampler, ResourceSnapshot, file_signature,
)
from videocaptioner_project_config import load_mode_settings
import psutil

WORKER = ROOT / "tests/fixtures/coordination_worker.py"


class CoordinationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.video = self.root / "sample.mp4"
        self.video.write_bytes(b"controlled input identity, not decoded media")
        self.policy = dict(load_mode_settings("batch")["resource_gate"])
        self.policy.update(poll_interval_seconds=0.01, admission_settle_seconds=0.01)
        self.write_metrics(cpu=10, memory=10, vram=10)
        self.children = []
        self.addCleanup(self.stop_children)

    def stop_children(self):
        for child in self.children:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=10)
            if child.stdout:
                child.stdout.close()
            if child.stderr:
                child.stderr.close()

    def write_metrics(self, **data):
        path = self.root / "metrics.json"
        temporary = self.root / "metrics.next"
        temporary.write_text(json.dumps(data), encoding="utf-8")
        os.replace(temporary, path)

    def coordinator(self, sampler=None, requested_at=None):
        return BatchCoordinator(self.root / "state", self.policy, "unit", sampler, requested_at)

    def worker(self, mode, video=None):
        process = subprocess.Popen(
            [sys.executable, str(WORKER), mode, str(self.root), str(video or self.video)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
        )
        self.children.append(process)
        messages = queue.Queue()

        def read():
            for line in process.stdout:
                messages.put(json.loads(line))
            messages.put({"event": "eof"})

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        process.messages = messages
        return process

    def until(self, child, event):
        deadline = time.monotonic() + 15
        while True:
            message = child.messages.get(timeout=max(0.01, deadline - time.monotonic()))
            if message["event"] == event:
                return message
            if message["event"] == "eof":
                self.fail(child.stderr.read())

    def test_sampler_uses_memory_capacity_not_gpu_core_utilization(self):
        result = SimpleNamespace(returncode=0, stdout="300, 1000\n")
        with mock.patch("videocaptioner_batch_coordination.psutil.cpu_percent", return_value=25), mock.patch(
            "videocaptioner_batch_coordination.psutil.virtual_memory", return_value=SimpleNamespace(percent=40)
        ), mock.patch("videocaptioner_batch_coordination.subprocess.run", return_value=result) as run:
            snapshot = ResourceSampler(self.policy).sample()
        self.assertEqual(snapshot, ResourceSnapshot(25, 40, 30))
        self.assertIn("--query-gpu=memory.used,memory.total", run.call_args.args[0])

    def test_each_threshold_and_unavailable_measurement_wait_then_recover(self):
        cases = [ResourceSnapshot(60.01, 1, 1), ResourceSnapshot(1, 60.01, 1),
                 ResourceSnapshot(1, 1, 60.01), CoordinationError("unavailable")]
        for high in cases:
            with self.subTest(high=high):
                sampler = mock.Mock()
                sampler.sample.side_effect = [high, ResourceSnapshot(60, 60, 60)]
                coordinator = self.coordinator(sampler)
                progress = mock.Mock()
                coordinator.wait_resources(progress, "test", percent=55)
                self.assertGreaterEqual(progress.update.call_count, 1)
                self.assertEqual(progress.update.call_args.args[0], 55)
                expected_prefix = "资源读数等待中：" if isinstance(high, Exception) else "资源等待中："
                self.assertTrue(progress.update.call_args.args[1].startswith(expected_prefix))
                self.assertEqual(sampler.sample.call_count, 2)

    def test_invalid_snapshot_is_not_admitted(self):
        for value in [float("nan"), float("inf"), -1, 101]:
            with self.subTest(value=value), self.assertRaises(CoordinationError):
                ResourceSnapshot(value, 1, 1).values()

    def test_duplicate_receipt_and_explicit_overwrite_timing(self):
        coordinator = self.coordinator()
        output = self.video.with_suffix(".srt")
        claim = coordinator.claim(self.video, output, "settings", False, mock.Mock())
        output.write_text("subtitle", encoding="utf-8")
        claim.finish({"status": "success", "final_sentence_count": 1})
        concurrent = self.coordinator(requested_at=coordinator.requested_at)
        self.assertIsNotNone(concurrent.claim(self.video, output, "settings", True, mock.Mock()).reused_result)
        later = self.coordinator(requested_at=time.time() + 0.01)
        replacement = later.claim(self.video, output, "settings", True, mock.Mock())
        self.assertIsNone(replacement.reused_result)
        replacement.abort()

    def test_different_inputs_cannot_replace_same_output(self):
        coordinator = self.coordinator()
        output = self.video.with_suffix(".srt")
        claim = coordinator.claim(self.video, output, "settings", False, mock.Mock())
        other = self.video.with_suffix(".mkv")
        other.write_bytes(b"different input")
        with self.assertRaisesRegex(CoordinationError, "不同视频"):
            coordinator.claim(other, output, "settings", True, mock.Mock())
        claim.abort()

    def test_external_output_changes_are_detected(self):
        output = self.video.with_suffix(".srt")
        claim = self.coordinator().claim(self.video, output, "settings", False, mock.Mock())
        output.write_text("external", encoding="utf-8")
        with self.assertRaisesRegex(CoordinationError, "其他程序"):
            claim.check_output()
        self.assertEqual(output.read_text(encoding="utf-8"), "external")
        claim.abort()

    def test_missing_final_output_releases_owner_and_is_not_success(self):
        coordinator = self.coordinator()
        output = self.video.with_suffix(".srt")
        claim = coordinator.claim(self.video, output, "settings", False, mock.Mock())
        with self.assertRaisesRegex(CoordinationError, "成品字幕已不存在"):
            claim.finish({"status": "success"})
        self.assertTrue(claim.finished)
        next_claim = coordinator.claim(self.video, output, "settings", False, mock.Mock())
        self.assertIsNone(next_claim.reused_result)
        next_claim.abort()

    def test_independent_process_waits_for_each_resource_and_recovers(self):
        for metric in ["cpu", "memory", "vram"]:
            with self.subTest(metric=metric):
                values = dict(cpu=10, memory=10, vram=10)
                values[metric] = 61
                self.write_metrics(**values)
                process = self.worker("gate")
                waiting = self.until(process, "waiting")["message"]
                label = {"cpu": "CPU", "memory": "物理内存", "vram": "显存"}[metric]
                self.assertEqual(waiting, f"资源等待中：{label} 61.0% > 60%")
                self.assertIsNone(process.poll())
                self.write_metrics(cpu=60, memory=60, vram=60)
                self.until(process, "admitted")
                self.assertEqual(process.wait(timeout=10), 0)

    def test_two_processes_execute_duplicate_only_once(self):
        first = self.worker("produce")
        self.until(first, "claimed")
        second = self.worker("produce")
        self.assertEqual(self.until(second, "waiting")["message"], "重复任务等待中")
        self.until(first, "finished")
        self.until(second, "reused")
        self.assertEqual(first.wait(timeout=10), 0)
        self.assertEqual(second.wait(timeout=10), 0)
        with closing(sqlite3.connect(self.root / "state/state.sqlite3")) as connection:
            events = dict(connection.execute("SELECT event,COUNT(*) FROM events GROUP BY event"))
        self.assertEqual(events["task_claimed"], 1)
        self.assertEqual(events["task_reused"], 1)

    def test_different_process_tasks_overlap(self):
        other = self.root / "other.mp4"
        other.write_bytes(b"other input")
        first, second = self.worker("produce"), self.worker("produce", other)
        first_admit = self.until(first, "admitted")["at"]
        second_admit = self.until(second, "admitted")["at"]
        first_finish = self.until(first, "finished")["at"]
        second_finish = self.until(second, "finished")["at"]
        self.assertLess(max(first_admit, second_admit), min(first_finish, second_finish))
        self.assertEqual(first.wait(timeout=10), 0)
        self.assertEqual(second.wait(timeout=10), 0)

    def test_abandoned_process_task_can_be_reclaimed(self):
        owner = self.worker("hold")
        self.until(owner, "claimed")
        owner.terminate()
        owner.wait(timeout=10)
        replacement = self.worker("produce")
        self.until(replacement, "finished")
        self.assertEqual(replacement.wait(timeout=10), 0)
        with closing(sqlite3.connect(self.root / "state/state.sqlite3")) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM events WHERE event='owner_recovered'").fetchone()[0], 1)

    @unittest.skipUnless(os.name == "nt", "Windows Job 生命周期")
    def test_window_process_exit_also_ends_native_child(self):
        parent = self.worker("orphan")
        child = self.until(parent, "child")["pid"]
        self.addCleanup(lambda: psutil.Process(child).kill() if psutil.pid_exists(child) else None)
        parent.terminate()
        parent.wait(timeout=10)
        deadline = time.monotonic() + 5
        while psutil.pid_exists(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(psutil.pid_exists(child))


if __name__ == "__main__":
    unittest.main()
