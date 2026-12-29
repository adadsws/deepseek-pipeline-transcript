# [Whisper 转录 + DeepSeek 翻译] 流水线地制作字幕

[简体中文](README.md) | [English](README_EN.md)

自动识别和翻译视频语音，并把 `.srt` 字幕保存到原视频旁边。支持一次处理单个视频或整个文件夹。

## 首次安装

适用于 Windows，需要 NVIDIA 显卡、Python 3.12 和 DeepSeek API Key。

1. 打开 PowerShell，依次运行：

```powershell
git clone --recurse-submodules https://github.com/adadsws/deepseek-pipeline-transcript.git
cd deepseek-pipeline-transcript
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .\reference\upstream\VideoCaptioner
.\runtime\VideoCaptioner\download-bin.ps1
.\runtime\VideoCaptioner\download-models.ps1
.\.venv\Scripts\python.exe .\scripts\prepare_runtime.py
```

2. 复制 `secrets/deepseek-api-key.example`，将副本命名为 `deepseek-api-key.txt`，打开后填入自己的 DeepSeek API Key。

请勿公开或提交自己的 DeepSeek API Key。

## 使用方法

1. 双击 `batch_videos.bat`。
2. 输入视频文件或文件夹路径。
3. 确认后等待处理完成。

文件夹会自动递归扫描。处理成功后，每个视频旁会出现同名 `.srt` 字幕。

输入无效路径时会显示原因并返回菜单；启动异常时窗口会保留错误信息。运行资源使用相对目录符号链接，整个项目保持目录结构移动时仍可使用。Windows 首次创建链接需要启用开发者模式或使用管理员权限。

可以同时打开多个 `batch_videos.bat`。各窗口在开始转录、字幕后处理或已有字幕更新前，共享检查 CPU、物理内存、GPU 0 显存的总占用率：三项均不超过 60% 才开始，否则显示原因并等待；读数不可用也会等待。已运行的阶段正常完成，后续阶段重新检查。启动之间留有短暂采样间隔，资源有余量时可以并行。

同一任务由一个窗口处理，其他窗口等待后复用有效结果。不同视频共用同名字幕路径时会报告冲突，保留现有字幕。正常更新已有字幕或使用 `--overwrite` 前会保留旧版本，备份位于 `~outputs-intermediate/VideoCaptioner/subtitle-backups/`；报告和日志按实例分别保存。

进度行使用短状态，至少把剩余正文的一半留给影片路径；窄窗口会先省略条数。用“……中”表示过程或等待，用“已……”表示结果：

| 情况 | 状态示例 |
|---|---|
| 正在处理 | 转换中、转录中、清理中、翻译中、校验保存中 |
| 已完成转录，尚未完成整个任务 | 后处理等待中 |
| 已准备翻译 | 翻译准备中 |
| 翻译正在修复或重试 | 重新翻译中 |
| 尚未开始下一阶段 | CPU/内存/显存超限等待中、读数等待中、启动等待中 |
| 正等待其他任务释放 | 重复等待中、输出等待中 |
| 已生成新字幕 | 已生成12条 |
| 已处理原有字幕 | 已处理12条 |
| 已跳过并复用有效结果 | 已复用12条 |
| 处理失败 | 已失败：具体原因 |

完成状态另附署名实际结果，例如“已处理12条/署名保留”；新增、移位、去重、移除、未启用、未配置、无空隙等分别显示。复用成品显示“署名未处理”。字幕条数不包含署名。JSON/CSV 报告及重定向输出保留完整状态；批次日志保留资源读数、重试原因、数量及署名结果等详情。

三项阈值位于 `config/batch/settings.toml` 的 `[resource_gate]`。查看当前读数：

```powershell
.\batch_videos.bat --resource-status
```

需要让某个窗口使用独立语言等设置时，可传入完整批处理 TOML：`batch_videos.bat "路径" --config "配置.toml"`。显式配置不会叠加本机 `settings.local.toml`。

视频扩展名不区分大小写，覆盖 MP4、MTS、M2TS、M2T、MOV、MXF、3GP、OGV 等格式；完整候选列表位于 `config/shared/settings.toml` 的 `input.video_extensions`。DAT、MOD、M4B、M4P、RAM、RPM、IFO、ASX、WMX、WVX 有多种用途，扫描时仅接受文件内的真实视频流，排除纯音频及封面、播放列表和 DVD 索引，不跟随网络链接。能否解码及转录取决于实际文件与 FFmpeg。

只查看扫描数量、不开始处理时，在 PowerShell 运行：

```powershell
.\batch_videos.bat "视频文件或文件夹路径" --scan-only
```

## 工具

| 工具 | 用途 | 入口 | 环境配置 |
|---|---|---|---|
| [媒体损坏检查](tools/media_check/README.md) | 递归检查视频、音频和图片，报告损坏区间。 | `python -m tools.media_check` 或 `tools/check_media.bat` | Python 3.12、Pillow；音视频另需 FFmpeg |

## 修改语言

在 `config/batch/settings.toml` 中设置视频语言和字幕语言：

```toml
[language.video]
source = "ja"
target = "zh-Hans"
```

`ja` 表示日语，`zh-Hans` 表示简体中文。
