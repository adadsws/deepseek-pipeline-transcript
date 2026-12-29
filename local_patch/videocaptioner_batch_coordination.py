"""同项目多进程的三项资源准入、视频去重与字幕输出所有权。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import subprocess
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psutil


class CoordinationError(RuntimeError):
    """无法安全认领任务或发布输出。"""

    stage = "coordination"


def canonical_path(path: Path) -> str:
    return os.path.normcase(str(path.resolve(strict=False)))


def file_signature(path: Path) -> dict | None:
    """小型成品文件的完整签名；不读取或哈希原始视频。"""
    try:
        before = path.stat()
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        after = path.stat()
    except FileNotFoundError:
        return None
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise CoordinationError("字幕在读取期间发生变化，请稍后重试")
    return {"size": after.st_size, "mtime_ns": after.st_mtime_ns, "sha256": digest.hexdigest()}


@dataclass(frozen=True)
class ResourceSnapshot:
    cpu: float
    memory: float
    vram: float

    def values(self) -> dict[str, float]:
        values = {"CPU": self.cpu, "物理内存": self.memory, "显存": self.vram}
        if any(not math.isfinite(v) or not 0 <= v <= 100 for v in values.values()):
            raise CoordinationError("资源读数无效")
        return values


class ResourceSampler:
    """CPU 是整机采样值，内存是物理内存，显存按已用容量/总容量计算。"""

    def __init__(self, policy: dict):
        self.policy = policy

    def sample(self) -> ResourceSnapshot:
        cpu = psutil.cpu_percent(interval=float(self.policy["sample_interval_seconds"]))
        memory = psutil.virtual_memory().percent
        result = subprocess.run(
            ["nvidia-smi", "-i", str(self.policy["gpu_index"]),
             "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=float(self.policy["query_timeout_seconds"]), check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode:
            raise CoordinationError("无法读取显存占用，请检查 NVIDIA 驱动或 nvidia-smi")
        try:
            used, total = map(float, result.stdout.strip().splitlines()[0].split(","))
            if total <= 0 or not 0 <= used <= total:
                raise ValueError("invalid memory capacity")
            snapshot = ResourceSnapshot(float(cpu), float(memory), used / total * 100)
            snapshot.values()
            return snapshot
        except (ValueError, IndexError) as exc:
            raise CoordinationError("显存读数无效，等待恢复") from exc


def _owner_alive(pid: int, created: float) -> bool:
    try:
        return abs(psutil.Process(pid).create_time() - created) < 0.01
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        # 无权确认时保守保留所有权，不能把仍运行的任务重复启动。
        return psutil.pid_exists(pid)


@dataclass
class TaskClaim:
    coordinator: "BatchCoordinator"
    key: str
    token: str
    output: Path
    initial_signature: dict | None
    reused_result: dict | None = None
    finished: bool = False

    def check_output(self) -> None:
        if file_signature(self.output) != self.initial_signature:
            raise CoordinationError("目标字幕已被其他程序新增或修改，保留现有文件")

    def finish(self, result: dict) -> None:
        if not self.finished and self.reused_result is None:
            accepted = self.coordinator.finish(self, result)
            self.finished = True
            if not accepted:
                raise CoordinationError("任务结束时成品字幕已不存在，未记录为成功")

    def abort(self) -> None:
        self.finish({"status": "error", "errors": [], "video": ""})


class BatchCoordinator:
    """SQLite 事务只协调所有权和新阶段准入，不持锁执行 ASR/API。"""

    def __init__(
        self, root: Path, policy: dict, instance_id: str,
        sampler: object | None = None, requested_at: float | None = None,
    ):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = root / "state.sqlite3"
        self.policy = dict(policy)
        self.instance_id = instance_id
        self.sampler = sampler or ResourceSampler(self.policy)
        self.pid = os.getpid()
        self.created = psutil.Process().create_time()
        self.requested_at = time.time() if requested_at is None else requested_at
        self.poll = float(policy["poll_interval_seconds"])
        with self.transaction() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    task_key TEXT PRIMARY KEY, input_key TEXT NOT NULL,
                    output_key TEXT NOT NULL, token TEXT NOT NULL, pid INTEGER NOT NULL,
                    created REAL NOT NULL, state TEXT NOT NULL, finished_at REAL,
                    result TEXT, output_signature TEXT
                );
                CREATE TABLE IF NOT EXISTS outputs (
                    output_key TEXT PRIMARY KEY, input_key TEXT NOT NULL,
                    active_token TEXT, active_task TEXT
                );
                CREATE TABLE IF NOT EXISTS admission (
                    id INTEGER PRIMARY KEY CHECK(id=1), admitted_at REAL NOT NULL
                );
                INSERT OR IGNORE INTO admission VALUES (1, 0);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, occurred_at REAL NOT NULL,
                    instance_id TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL
                );
            """)

    @contextmanager
    def transaction(self):
        connection = sqlite3.connect(self.database, timeout=15, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            if connection.in_transaction:
                connection.commit()
        except BaseException:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def _event(self, connection, event: str, **detail) -> None:
        connection.execute(
            "INSERT INTO events(occurred_at,instance_id,event,detail) VALUES(?,?,?,?)",
            (time.time(), self.instance_id, event, json.dumps(detail, ensure_ascii=False)),
        )

    def _reap(self, connection) -> None:
        for row in connection.execute("SELECT * FROM tasks WHERE state='running'").fetchall():
            if not _owner_alive(row["pid"], row["created"]):
                connection.execute("UPDATE tasks SET state='abandoned' WHERE task_key=?", (row["task_key"],))
                connection.execute("UPDATE outputs SET active_token=NULL,active_task=NULL WHERE active_token=?", (row["token"],))
                self._event(connection, "owner_recovered", task=row["task_key"], pid=row["pid"])

    def claim(
        self, video: Path, output: Path, fingerprint: str,
        overwrite: bool, progress: object,
    ) -> TaskClaim:
        input_key = canonical_path(video)
        output_key = canonical_path(output)
        stat = video.stat()
        material = [input_key, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, fingerprint]
        key = hashlib.sha256(json.dumps(material).encode("utf-8")).hexdigest()
        waited = False
        while True:
            with self.transaction() as connection:
                self._reap(connection)
                owner = connection.execute("SELECT * FROM outputs WHERE output_key=?", (output_key,)).fetchone()
                if owner is not None and owner["input_key"] != input_key:
                    if owner["active_token"] or output.exists():
                        raise CoordinationError("不同视频共用同一字幕输出路径，已阻止覆盖：" + str(output))
                    connection.execute("DELETE FROM outputs WHERE output_key=?", (output_key,))
                    owner = None
                task = connection.execute("SELECT * FROM tasks WHERE task_key=?", (key,)).fetchone()
                busy = (owner is not None and owner["active_token"]) or (task is not None and task["state"] == "running")
                if not busy:
                    if task is not None and task["state"] == "completed":
                        reusable = not overwrite or task["finished_at"] >= self.requested_at
                        if reusable and task["output_signature"] and file_signature(output) == json.loads(task["output_signature"]):
                            self._event(connection, "task_reused", task=key)
                            return TaskClaim(self, key, "", output, None, json.loads(task["result"]))
                    token = uuid.uuid4().hex
                    initial = file_signature(output)
                    connection.execute(
                        "INSERT OR REPLACE INTO tasks VALUES(?,?,?,?,?,?,'running',NULL,NULL,NULL)",
                        (key, input_key, output_key, token, self.pid, self.created),
                    )
                    connection.execute(
                        "INSERT OR REPLACE INTO outputs VALUES(?,?,?,?)",
                        (output_key, input_key, token, key),
                    )
                    self._event(connection, "task_claimed", task=key, video=str(video), output=str(output))
                    return TaskClaim(self, key, token, output, initial)
                if not waited:
                    self._event(connection, "task_waiting", task=key, output=str(output))
                    waited = True
            is_duplicate = task is not None and task["state"] == "running"
            progress.update(0, "重复任务等待中" if is_duplicate else "字幕输出等待中")
            time.sleep(self.poll)

    def wait_resources(self, progress: object, stage: str, percent: int = 0) -> None:
        if not self.policy["enabled"]:
            return
        previous = None
        limits = dict(zip(("CPU", "物理内存", "显存"), (
            self.policy["cpu_max_percent"], self.policy["memory_max_percent"], self.policy["vram_max_percent"],
        )))
        while True:
            with self.transaction() as connection:
                last = connection.execute("SELECT admitted_at FROM admission WHERE id=1").fetchone()[0]
                if time.time() - last < float(self.policy["admission_settle_seconds"]):
                    reason = "启动间隔等待中"
                else:
                    try:
                        snapshot = self.sampler.sample()
                        values = snapshot.values()
                        exceeded = [f"{name} {value:.1f}% > {limits[name]:g}%" for name, value in values.items() if value > limits[name]]
                        if not exceeded:
                            connection.execute("UPDATE admission SET admitted_at=? WHERE id=1", (time.time(),))
                            self._event(connection, "resource_admitted", stage=stage, values=values)
                            return
                        reason = "资源等待中：" + "，".join(exceeded)
                    except (OSError, ValueError, psutil.Error, subprocess.SubprocessError, CoordinationError) as exc:
                        reason = "资源读数等待中：" + str(exc)
                if reason != previous:
                    self._event(connection, "resource_waiting", stage=stage, reason=reason)
                    previous = reason
            progress.update(percent, reason)
            time.sleep(self.poll)

    def finish(self, claim: TaskClaim, result: dict) -> bool:
        expected_output = result.get("status") in {"success", "updated_existing"}
        signature = file_signature(claim.output) if expected_output else None
        state = "completed" if signature is not None else "failed"
        with self.transaction() as connection:
            updated = connection.execute(
                "UPDATE tasks SET state=?,finished_at=?,result=?,output_signature=? WHERE task_key=? AND token=? AND state='running'",
                (state, time.time(), json.dumps(result, ensure_ascii=False), json.dumps(signature), claim.key, claim.token),
            ).rowcount
            if not updated:
                raise CoordinationError("任务所有权已改变，不能提交处理结果")
            connection.execute("UPDATE outputs SET active_token=NULL,active_task=NULL WHERE active_token=?", (claim.token,))
            self._event(connection, "task_finished", task=claim.key, state=state)
        return not expected_output or signature is not None
