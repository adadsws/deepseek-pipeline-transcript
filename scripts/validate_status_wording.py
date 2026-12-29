"""使用真实 BAT 和隔离中性字幕逐项验证署名及终态，不调用 ASR 或翻译 API。"""

from __future__ import annotations

import csv
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

from validate_multi_bat import ROOT, stop_owned_tree


def settings_text(base: str, *, enabled=True, text="中性验收署名", duration=3.0) -> str:
    prefix, suffix = base.split("[intro_subtitle]", 1)
    section, following = suffix.split("\n[", 1)
    section = re.sub(r"(?m)^enabled = .*", f"enabled = {str(enabled).lower()}", section)
    section = re.sub(r"(?m)^text = .*", "text = " + json.dumps(text, ensure_ascii=False), section)
    section = re.sub(r"(?m)^duration_seconds = .*", f"duration_seconds = {duration}", section)
    return prefix + "[intro_subtitle]" + section + "\n[" + following


def main():
    run = ROOT / "~temp/status-wording" / uuid.uuid4().hex[:10]
    run.mkdir(parents=True)
    base = (ROOT / "config/batch/settings.toml").read_text(encoding="utf-8")
    ffmpeg = ROOT / "runtime/VideoCaptioner/bin/Faster-Whisper-XXL/ffmpeg.exe"
    neutral = run / "neutral.mp4"
    subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=c=black:s=64x64:r=5:d=1", "-c:v", "libx264", str(neutral)],
                   check=True, capture_output=True, timeout=30)
    real = ("00:00:05,000 --> 00:00:06,000", "中性字幕正文")
    credit = ("00:00:00,000 --> 00:00:03,000", "中性验收署名")
    moved = ("00:00:01,000 --> 00:00:04,000", "中性验收署名")
    cases = [
        ("added", [real], {}, "已添加署名"),
        ("kept", [credit, real], {}, "已保留署名"),
        ("moved", [moved, real], {}, "已调整署名位置"),
        ("dedup", [credit, moved, real], {}, "已去重署名"),
        ("removed", [credit, real], {"enabled": False}, "已移除署名：未启用"),
        ("disabled", [real], {"enabled": False}, "已跳过署名：未启用"),
        ("empty", [real], {"text": ""}, "已跳过署名：未配置文字"),
        ("no-gap", [("00:00:00,000 --> 00:00:02,000", "中性正文")], {}, "已跳过署名：无可用时间段"),
        ("invalid-duration", [real], {"duration": 0.0}, "已跳过署名：署名时长无效"),
        ("invalid-srt", None, {}, ""),
    ]
    processes, streams, expected = [], [], {}
    started = time.time()
    try:
        for name, entries, overrides, wanted in cases:
            video = run / (name + ".mp4")
            video.write_bytes(neutral.read_bytes())
            source = video.with_suffix(".srt")
            content = "invalid SRT kept unchanged\n" if entries is None else "\n\n".join(
                f"{i}\n{timeline}\n{text}" for i, (timeline, text) in enumerate(entries, 1)
            ) + "\n"
            source.write_text(content, encoding="utf-8")
            profile = run / (name + ".toml")
            profile.write_text(settings_text(base, **overrides), encoding="utf-8")
            stdout = (run / (name + ".stdout.log")).open("w", encoding="utf-8")
            stderr = (run / (name + ".stderr.log")).open("w", encoding="utf-8")
            streams += [stdout, stderr]
            child = subprocess.Popen(
                ["cmd.exe", "/d", "/c", str(ROOT / "batch_videos.bat"), str(video), "--config", str(profile)],
                cwd=ROOT, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            child.stdin.close()
            processes.append((name, child))
            expected[str(video)] = (wanted, entries is None, source.read_bytes())
        print("EVIDENCE: " + str(run), flush=True)
        for name, process in processes:
            assert process.wait(timeout=100) == (1 if name == "invalid-srt" else 0), name
    finally:
        for _, child in processes:
            stop_owned_tree(child)
        for stream in streams:
            stream.close()
    results = []
    for path in (ROOT / "~outputs-final/batch-reports").glob("*.json"):
        if path.stat().st_mtime < started:
            continue
        report = json.loads(path.read_text(encoding="utf-8"))
        for row in report["videos"]:
            if row["video"] not in expected:
                continue
            wanted, invalid, original = expected[row["video"]]
            assert row["intro_status"] == wanted, row
            assert row["status_message"].startswith("已失败：" if invalid else "已完成：")
            assert row["token_usage"]["api_requests"] == 0
            actual = Path(row["output"]).read_text(encoding="utf-8")
            if invalid:
                assert Path(row["output"]).read_bytes() == original
                assert "已添加署名" not in row["status_message"]
            else:
                assert wanted in row["status_message"]
                has_credit = Path(row["video"]).stem in {"added", "kept", "moved", "dedup"}
                assert actual.splitlines().count("中性验收署名") == int(has_credit)
                assert row["final_sentence_count"] == 1
                if has_credit:
                    assert "00:00:00,000 --> 00:00:03,000\n中性验收署名" in actual
            stdout = (run / (Path(row["video"]).stem + ".stdout.log")).read_text(encoding="utf-8")
            assert row["status_message"] in "".join(line.strip() for line in stdout.splitlines())
            with path.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as stream:
                csv_row = next(csv.DictReader(stream))
            assert csv_row["intro_status"] == wanted and csv_row["status_message"] == row["status_message"]
            results.append({"video": Path(row["video"]).name, "status_message": row["status_message"], "report": str(path)})
    assert len(results) == len(cases), len(results)
    (run / "verification.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"cases_passed": len(results), "api_requests": 0, "evidence": str(run)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
