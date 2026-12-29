# Whisper + DeepSeek 字幕流水线

[简体中文](README.md) | [English](README_EN.md)

批量转录、翻译视频，在原视频旁生成同名 `.srt` 字幕。

## 安装

需要 Windows、NVIDIA 显卡、Python 3.12 和 DeepSeek API Key。首次创建目录链接需启用 Windows 开发者模式或使用管理员权限。

在 PowerShell 运行：

```powershell
git clone --recurse-submodules https://github.com/adadsws/deepseek-pipeline-transcript.git
cd deepseek-pipeline-transcript
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .\reference\upstream\VideoCaptioner
.\runtime\VideoCaptioner\download-bin.ps1
.\runtime\VideoCaptioner\download-models.ps1
.\.venv\Scripts\python.exe .\scripts\prepare_runtime.py
```

复制 [密钥模板](secrets/deepseek-api-key.example) 为 `secrets/deepseek-api-key.txt`，填入自己的 Key，请勿公开真实密钥。

## 使用

双击 `batch_videos.bat`，输入视频或文件夹路径并确认。文件夹会递归扫描。

已有同名 SRT 时仅校验并处理署名；重复任务复用有效结果，输出冲突保留现有字幕。

支持多开：默认在 CPU、物理内存和 GPU 0 显存总占用均不超过 60% 时开始新阶段；超限或读数不可用时等待，已运行阶段继续。

- 仅统计视频：`.\batch_videos.bat "路径" --scan-only`
- 查看资源读数：`.\batch_videos.bat --resource-status`

## 修改语言

编辑 [批处理配置](config/batch/settings.toml)：

```toml
[language.video]
source = "ja"
target = "zh-Hans"
```

`ja` 表示日语，`zh-Hans` 表示简体中文。

## 更多说明

[媒体损坏检查](tools/media_check/README.md) | [项目说明](docs/AGENT_CONTEXT.md) | [变更记录](docs/CHANGELOG.md)
