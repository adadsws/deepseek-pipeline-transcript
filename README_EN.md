# [Whisper Transcription + DeepSeek Translation] Subtitle Pipeline

[简体中文](README.md) | [English](README_EN.md)

Transcribe and translate video speech, then save `.srt` subtitles next to the source video. Process one video or an entire folder at a time.

## First-time setup

Requires Windows, an NVIDIA GPU, Python 3.12, and a DeepSeek API key.

1. Open PowerShell and run:

```powershell
git clone --recurse-submodules https://github.com/adadsws/deepseek-pipeline-transcript.git
cd deepseek-pipeline-transcript
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .\reference\upstream\VideoCaptioner
.\runtime\VideoCaptioner\download-bin.ps1
.\runtime\VideoCaptioner\download-models.ps1
.\.venv\Scripts\python.exe .\scripts\prepare_runtime.py
```

2. Copy `secrets/deepseek-api-key.example` to `secrets/deepseek-api-key.txt`, then enter your DeepSeek API key in the copy.

Do not publish or commit your DeepSeek API key in plaintext.

## Usage

1. Double-click `batch_videos.bat`.
2. Enter a video file or folder path.
3. Confirm the scan and wait for processing to finish.

Folders are scanned recursively. On success, each video gets a matching `.srt` file beside it.

Invalid paths show an error and return to the menu; startup failures keep the error visible. Runtime resources use relative directory symbolic links, so moving the whole project with its directory structure intact preserves them. Creating these links on Windows requires Developer Mode or administrator privileges.

You can open multiple `batch_videos.bat` instances. Before transcription, subtitle processing, or an existing subtitle update, all instances share admission checks for total CPU, physical RAM, and GPU 0 VRAM usage. All three must be at or below 60%; otherwise, or if a reading is unavailable, the task waits and displays the reason. Running stages finish normally; later stages check again. A short sampling interval separates starts, while available capacity permits parallel work.

One instance processes a duplicate task; others wait and reuse its valid output. Different videos sharing a subtitle output path produce a conflict instead of replacing it. Existing subtitles are backed up before an intended update or `--overwrite`, under `~outputs-intermediate/VideoCaptioner/subtitle-backups/`. Reports and logs are separate for each instance.

Interactive progress uses short Chinese statuses and reserves at least half the remaining line for the video path. Work or waiting ends in “……中”; results start with “已……”. Examples include `转录中` (transcribing), `后处理等待中` (waiting for downstream processing), `重新翻译中` (translation retry), `已生成12条` (generated 12 cues), `已处理12条` (processed existing subtitles), `已复用12条` (skipped and reused a valid output), and `已失败` (failed). Cue counts are omitted first when space is tight.

Each completed result also shows a short credit outcome, such as `已处理12条/署名保留` (existing subtitles processed, credit retained). Added, repositioned, deduplicated, removed and skipped credits remain distinct; reused output shows that credit processing was skipped. Counts exclude the credit cue. JSON/CSV reports and redirected output keep the full result, while batch journals retain status details and transitions.

The three thresholds are in `[resource_gate]` in `config/batch/settings.toml`. To view current usage:

```powershell
.\batch_videos.bat --resource-status
```

For independent language or other settings, provide a complete batch TOML: `batch_videos.bat "path" --config "settings.toml"`. An explicit configuration does not load `settings.local.toml` overrides.

Video extensions are case-insensitive and include MP4, MTS, M2TS, M2T, MOV, MXF, 3GP and OGV. The complete candidate list is `input.video_extensions` in `config/shared/settings.toml`. DAT, MOD, M4B, M4P, RAM, RPM, IFO, ASX, WMX and WVX are probed for an actual video stream in the file. Audio-only files, cover art, playlists and DVD indexes are excluded; network links are not followed. Decoding and transcription depend on the file contents and FFmpeg.

To view scan counts without starting processing, run in PowerShell:

```powershell
.\batch_videos.bat "path to video or folder" --scan-only
```

## Tools

| Tool | Purpose | Entry point | Requirements |
|---|---|---|---|
| [Media damage checker](tools/media_check/README_EN.md) | Recursively check video, audio and images; report damaged ranges. | `python -m tools.media_check` or `tools/check_media.bat` | Python 3.12, Pillow; FFmpeg for audio/video |

## Change languages

Set the source and subtitle languages in `config/batch/settings.toml`:

```toml
[language.video]
source = "ja"
target = "zh-Hans"
```

`ja` means Japanese; `zh-Hans` means Simplified Chinese.
