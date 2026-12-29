"""独立进程协调夹具：明确使用可控指标，不模拟真实 ASR/API 成功。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "local_patch"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
from videocaptioner_batch_coordination import BatchCoordinator, CoordinationError, ResourceSnapshot
from videocaptioner_project_config import load_mode_settings


class Progress:
    def update(self, _percent, message):
        print(json.dumps({"event": "waiting", "message": message}), flush=True)


class Sampler:
    def __init__(self, path):
        self.path = path

    def sample(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if "error" in data:
            raise CoordinationError(data["error"])
        return ResourceSnapshot(**data)


def main():
    mode, root_text, video_text = sys.argv[1:4]
    root, video = Path(root_text), Path(video_text)
    if mode == "orphan":
        from videocaptioner_process_lifetime import protect_child_processes

        protect_child_processes()
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        print(json.dumps({"event": "child", "pid": child.pid}), flush=True)
        child.wait()
        return
    policy = dict(load_mode_settings("batch")["resource_gate"])
    policy.update(poll_interval_seconds=0.05, admission_settle_seconds=0.05)
    coordinator = BatchCoordinator(root / "state", policy, f"fixture-{os.getpid()}", Sampler(root / "metrics.json"))
    if mode == "gate":
        coordinator.wait_resources(Progress(), "controlled fixture")
        print(json.dumps({"event": "admitted"}), flush=True)
        return
    claim = coordinator.claim(video, video.with_suffix(".srt"), "controlled-fixture", False, Progress())
    if claim.reused_result is not None:
        print(json.dumps({"event": "reused"}), flush=True)
        return
    print(json.dumps({"event": "claimed"}), flush=True)
    if mode == "hold":
        time.sleep(60)
        return
    coordinator.wait_resources(Progress(), "controlled fixture")
    print(json.dumps({"event": "admitted", "at": time.time()}), flush=True)
    time.sleep(0.6)
    import headless_batch as batch

    batch.PROJECT_ROOT = root
    source = root / f"subtitle-{os.getpid()}.srt"
    source.write_text("1\n00:00:00,000 --> 00:00:01,000\ncontrolled fixture\n", encoding="utf-8")
    batch._publish_srt_atomically(source, claim.output, claim)
    claim.finish({"status": "success", "final_sentence_count": 1})
    print(json.dumps({"event": "finished", "at": time.time()}), flush=True)


if __name__ == "__main__":
    main()
