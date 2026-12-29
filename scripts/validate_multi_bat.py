"""从真实 BAT 验证多开及去重；--native 额外运行中性语音 ASR 和真实翻译。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local_patch"))
from videocaptioner_batch_coordination import ResourceSampler
from videocaptioner_project_config import load_mode_settings, resolve_project_path


def stop_owned_tree(process):
    """只回收本脚本启动且尚未退出的 BAT 进程树。"""
    if process.poll() is not None:
        return
    try:
        parent = psutil.Process(process.pid)
        children = parent.children(recursive=True)
        for child in reversed(children):
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
        parent.terminate()
        psutil.wait_procs(children + [parent], timeout=10)
        for child in children + [parent]:
            try:
                if child.is_running():
                    child.kill()
            except psutil.NoSuchProcess:
                pass
        process.wait(timeout=10)
    except psutil.NoSuchProcess:
        pass


def generate_inputs(run: Path, native: bool, ffmpeg: Path):
    """素材完全由脚本生成，不读取用户原片、字幕或其他生成项目素材。"""
    audio = run / "neutral-speech.wav"
    if native:
        command = r"""$ErrorActionPreference = 'Stop'
$voice = New-Object -ComObject SAPI.SpVoice
$english = $voice.GetVoices() | Where-Object { $_.GetDescription() -like '*Zira*' } | Select-Object -First 1
if ($null -eq $english) { throw 'English SAPI voice Zira is required for this neutral fixture.' }
$voice.Voice = $english
$stream = New-Object -ComObject SAPI.SpFileStream
$stream.Open($env:VIDEOCAPTIONER_VALIDATION_WAV,3,$false)
$voice.AudioOutputStream = $stream
[void]$voice.Speak(('This is a neutral recording for a local software test. Two separate tasks can run at the same time. When the computer is busy, the next task should wait. Every task must keep its own result. ' * 3))
$stream.Close()
[System.Runtime.InteropServices.Marshal]::ReleaseComObject($stream) | Out-Null
[System.Runtime.InteropServices.Marshal]::ReleaseComObject($voice) | Out-Null
"""
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            env=dict(os.environ, VIDEOCAPTIONER_VALIDATION_WAV=str(audio)),
            check=True, capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    paths = []
    for index, color in enumerate(("black", "blue"), 1):
        video = run / f"neutral-{index}.mp4"
        arguments = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:s=160x90:r=5"]
        if native:
            arguments += ["-i", str(audio), "-shortest", "-c:a", "aac", "-b:a", "64k"]
        else:
            arguments += ["-t", "1"]
        arguments += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)]
        subprocess.run(arguments, check=True, capture_output=True, timeout=40)
        if not native:
            video.with_suffix(".srt").write_text("1\n00:00:00,100 --> 00:00:00,600\n中性验收字幕。\n", encoding="utf-8")
        paths.append(video)
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true", help="运行真实中性语音转录及两条视频的付费翻译")
    parser.add_argument("--timeout", type=float, default=240)
    args = parser.parse_args()
    run = ROOT / "~temp/multi-bat-validation" / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    run.mkdir(parents=True)
    settings = load_mode_settings("batch")
    ffmpeg = resolve_project_path(settings["paths"]["faster_whisper_bin"]) / "Faster-Whisper-XXL/ffmpeg.exe"
    videos = generate_inputs(run, args.native, ffmpeg)
    profile = run / "settings.toml"
    profile.write_text((ROOT / "config/batch/settings.toml").read_text(encoding="utf-8").replace('source = "ja"', 'source = "en"'), encoding="utf-8")
    environment = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    children, streams, samples = [], [], []
    started = time.time()
    try:
        for index, video in enumerate((videos[0], videos[0], videos[1])):
            stdout = (run / f"bat-{index}.stdout.log").open("w", encoding="utf-8")
            stderr = (run / f"bat-{index}.stderr.log").open("w", encoding="utf-8")
            streams += [stdout, stderr]
            child = subprocess.Popen(
                ["cmd.exe", "/d", "/c", str(ROOT / "batch_videos.bat"), str(video), "--config", str(profile)],
                cwd=ROOT, env=environment, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            child.stdin.close()
            children.append(child)
        print("EVIDENCE: " + str(run), flush=True)
        sampler = ResourceSampler(settings["resource_gate"])
        while any(child.poll() is None for child in children):
            if time.time() - started > args.timeout:
                raise TimeoutError("真实 BAT 验收超时；本轮启动的进程将全部回收")
            samples.append({"time": time.time(), **sampler.sample().values()})
            time.sleep(1)
        codes = [child.wait() for child in children]
        if codes != [0, 0, 0]:
            raise RuntimeError("BAT 退出码异常，详见独立日志：" + str(codes))
    finally:
        for child in children:
            stop_owned_tree(child)
        for stream in streams:
            stream.close()
        (run / "resource-samples.json").write_text(json.dumps(samples, ensure_ascii=False, indent=2), encoding="utf-8")
    reports = []
    for path in resolve_project_path(settings["paths"]["reports"]).glob("*.json"):
        if path.stat().st_mtime >= started:
            data = json.loads(path.read_text(encoding="utf-8"))
            if any(row["video"] in {str(v) for v in videos} for row in data["videos"]):
                reports.append((path, data))
    assert len(reports) == 3, "必须存在三个不重名的真实报告"
    rows = [row for _, report in reports for row in report["videos"]]
    counts = {status: sum(row["status"] == status for row in rows) for status in {row["status"] for row in rows}}
    expected = {"success": 2, "reused": 1} if args.native else {"updated_existing": 2, "reused": 1}
    assert counts == expected, counts
    requests = sum(report["summary"]["token_usage"]["api_requests"] for _, report in reports)
    result = {"native": args.native, "exit_codes": codes, "status_counts": counts, "api_requests": requests,
              "instance_ids": [report["instance_id"] for _, report in reports], "reports": [str(p) for p, _ in reports]}
    assert len(set(result["instance_ids"])) == 3
    for row in rows:
        prefix = "已跳过：" if row["status"] == "reused" else "已完成："
        assert row["status_message"].startswith(prefix), row["status_message"]
        expected_intro = "已跳过署名处理：复用成品" if row["status"] == "reused" else "已跳过署名：未启用"
        assert row["intro_status"] == expected_intro, row["intro_status"]
    # 用实际批次日志核对运行配置，不能只证明生成过一份隔离配置文件。
    status_events = []
    for instance in result["instance_ids"]:
        journals = list(resolve_project_path(settings["paths"]["batch_journal"]).glob(f"batch-{instance}-*.jsonl"))
        assert len(journals) == 1
        events = [json.loads(line) for line in journals[0].read_text(encoding="utf-8").splitlines()]
        begun = next(event for event in events if event["event"] == "batch_started")
        assert begun["source_language"] == "en", "隔离配置必须实际用于转录"
        status_events += [event["status_message"] for event in events if event["event"] == "status_changed"]
    if args.native:
        assert all(row["token_usage"]["api_requests"] >= 1 for row in rows if row["status"] == "success")
        for prefix in ["音频转换中", "转录中", "后处理等待中：已完成转录", "源字幕清理中", "翻译准备中", "翻译中", "字幕校验与保存中"]:
            assert any(message.startswith(prefix) for message in status_events), prefix
    assert all(row["token_usage"]["api_requests"] == 0 for row in rows if row["status"] == "reused")
    result["status_events"] = status_events
    (run / "verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
