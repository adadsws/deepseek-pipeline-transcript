# Whisper + DeepSeek Subtitle Pipeline

[简体中文](README.md) | [English](README_EN.md)

Batch-transcribe and translate videos, saving matching `.srt` subtitles beside each source file.

## Setup

Requires Windows, an NVIDIA GPU, Python 3.12, and a DeepSeek API key. Enable Windows Developer Mode or use administrator privileges to create directory links.

Run in PowerShell:

```powershell
git clone --recurse-submodules https://github.com/adadsws/deepseek-pipeline-transcript.git
cd deepseek-pipeline-transcript
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .\reference\upstream\VideoCaptioner
.\runtime\VideoCaptioner\download-bin.ps1
.\runtime\VideoCaptioner\download-models.ps1
.\.venv\Scripts\python.exe .\scripts\prepare_runtime.py
```

Copy the [key template](secrets/deepseek-api-key.example) to `secrets/deepseek-api-key.txt` and enter your key. Keep the real key private.

## Usage

Double-click `batch_videos.bat`, enter a video or folder path, and confirm. Folders are scanned recursively.

Existing SRT files are validated and their configured credit line updated, without transcribing or translating again. Duplicate tasks reuse valid results; output conflicts preserve existing subtitles.

Multiple instances can run together. By default, new stages start when total CPU, physical RAM, and GPU 0 VRAM usage are all at or below 60%. High or unavailable readings cause waiting; running stages continue.

- Count videos only: `.\batch_videos.bat "path" --scan-only`
- View resource usage: `.\batch_videos.bat --resource-status`

## Change languages

Edit the [batch settings](config/batch/settings.toml):

```toml
[language.video]
source = "ja"
target = "zh-Hans"
```

`ja` means Japanese; `zh-Hans` means Simplified Chinese.

## More

[Media damage checker](tools/media_check/README_EN.md) | [Project details](docs/AGENT_CONTEXT.md) | [Changelog](docs/CHANGELOG.md)
