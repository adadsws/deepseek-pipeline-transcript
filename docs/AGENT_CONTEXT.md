# 项目上下文

## 结构

- `start.bat`：原 GUI 启动入口；项目不再使用，已移入 `~archive/20261019-112752-unused-gui-launcher/`。
- `batch_videos.bat`：无界面批处理入口。
- `tools/check_media.bat`、`python -m tools.media_check`：媒体文件或目录的独立错误检查入口；JSON 报告写入 `~outputs-final/media-check-reports/`。
- `scripts/headless_batch.py`：批量枚举、处理、进度、校验与报告编排。
- `config/batch/settings.toml`、`config/gui/settings.toml`、`config/shared/settings.toml`：三层规范配置；模式层字段成对，未改写项只放 shared。
- `local_patch/videocaptioner_project_config.py`：配置合并、校验、路径解析及 GUI QConfig 临时 JSON 生成。
- `scripts/prepare_runtime.py`：校验资源并维护上游 `AppData/{models,cache,logs}` 与 `resource/bin` 相对目录符号链接。
- `runtime/VideoCaptioner/`：大型运行资源及其锁定清单/重建脚本；真实 bin/models 不纳入 Git。
- `secrets/deepseek-api-key.txt`：GUI 与批处理共用的真实 DeepSeek Key；工作区为明文，Git index/commit 必须是 `git-crypt` 密文。
- `reference/upstream/VideoCaptioner/`：固定的上游源码及共用模型/运行资源。
- `local_patch/`：不直接修改上游代码的本地运行补丁。
- `local_patch/videocaptioner_video_formats.py`：从 shared 配置统一视频扩展名，运行时适配上游枚举、CLI 校验和播放器拖入；播放器补丁延迟到其原生导入时安装，不提前加载可选 VLC 依赖。

## 约定

- 视频候选扩展名统一在 `config/shared/settings.toml` 的 `input.video_extensions` 中维护；各模式不复制默认列表。批处理普通格式按后缀匹配，歧义后缀（DAT/MOD 及 PotPlayer 视频组中与音频、播放列表、光盘索引共用的类型）先确认文件内真实视频流，排除封面与引用文件，探测禁用网络协议。完整 PotPlayer 来源快照为 `data/video-formats/potplayer-20261118.json`，评测必须覆盖其完整集合，不以手挑子集代替。`--scan-only` 经过实际 BAT 入口，仅扫描计数，不准备模型、读取密钥、调用 GPU/ASR/API 或写入素材。

- GUI 与批处理都读取 shared，再读取自己的模式覆盖层；模式层不得跨读，真实密钥继续独立读取。
- 批处理按配置中的项目相对位置加载完整固定上游，不依赖 editable 安装中的旧绝对路径。导入上游模块前先准备运行目录。兼容目录使用相对于链接父目录的目录符号链接，整个项目同结构移动后仍可用；旧 Junction 或其他非预期对象需先归档，准备器不覆盖。Windows 创建符号链接需要开发者模式或管理员权限。
- GUI 仅在创建 DeepSeek 任务或测试 DeepSeek 连接时读取共享 Key，不把它写回 `settings.json`。
- 批处理复用上游 `TranscriptThread` 和 `SubtitleThread`，但自行编排唯一一轮端到端滑动流水线。`max_in_flight` 表示最大同时在途视频数，默认 5；不切成固定视频组或设置组间屏障。调度线程同步执行唯一的转录工位，避免无意义的“提交后立即等待”单线程池；视频转录完成并通过原始 SRT 校验后立即把源字幕清理、翻译、终检和发布交给最多 4 路的下游执行器，同时开始下一视频转录，允许 1 个转录视频与 4 个下游视频重叠。单个视频只有全部阶段成功后才原子发布 SRT；失败不暂停、不重新转录或进入视频级重试轮，统一进入最终报告。
- 对外发布 SRT 前使用 `validate_complete_srt` 严格校验全部字幕块、连续序号、非空正文及翻译前后句数；失败属于 `invalid_or_blank_srt`。
- 批处理在上游 LLM JSON 键校验之外追加非空译文校验；首次响应格式错误、漏键或空译文时，携带完整原始输入、首次完整输出及校验错误进行唯一一次完整修复。修复仍不合格则立即失败，不做局部补译、第三次请求或轮末重试。最终双语校验仍作为发布前兜底。
- 源 SRT 保留纯标点、连字符和音乐符号等非空 cue；只有空白或去除标签后无可见正文的 cue 才视为无效。
- 批处理固定关闭 VAD，每个视频只转录一次且不自动重转；源 SRT 为 0 句、无正文，或删除含 `U+FFFD` 的损坏 cue 与反向时间轴后没有剩余 cue 时记录 `invalid_or_blank_srt`，不继续翻译或发布，也不提供轮末人工重试。非零有效句数不设下限。
- 关闭 VAD 后的源 SRT 在翻译前先删除正文含 Unicode 替换字符 `U+FFFD` 的整个 cue 及上游时间优化可能产生的反向时间轴 cue，再执行连续重复清理：以 NFKC 统一全半角并忽略空白、标点，字幕序列中规范化文本连续相同的组只保留第一条，不限制时间间隔、不延长时间轴；遇到不同文本后重新分组。纯标点和零时长 cue 保留，不再执行长周期统计或极短碎片合并。清理前只校验 UTF-8、结构、时间轴与非空正文，允许 `U+FFFD` cue 进入清理；清理后重新编号并再次严格校验。三类删除分别进入报告，batch 功能开关开启，GUI 对照层关闭。
- 翻译完成后直接校验实际双语 SRT，逐句确认原文仍在且其上方存在非空译文；不依赖可能延迟或丢失的 Qt `update_all` 信号快照，任一句缺译都让当前视频立即失败。
- 批处理在每次真实 DeepSeek 响应边界累计 usage；正常视频一次，触发完整修复的视频两次。磁盘缓存命中不计 API 用量，并直接按官方人民币峰/谷价格逐请求估算费用。最终报告同时提供整批总额和最终失败视频小计。
- 批处理使用不可拆分的视频级 DeepSeek 请求并显式关闭思考模式；每一次请求都携带清理后的完整视频字幕，禁止按区间拆分或只补发缺失句。预计超过 120,000 输入或 32,000 输出 token 安全预算时直接失败。GUI 不启用该功能，继续保持上游分块。
- 每个视频只转录一次，不存在视频级自动重试或轮末人工重试。DeepSeek 绕过上游 tenacity，OpenAI SDK 使用 `max_retries=0`；连接错误、超时、响应体中断、服务错误或 HTTP 200 空内容立即失败。仅首次非空响应的格式、键或译文完整性校验失败时允许一次业务级完整修复；第二次请求必须同时携带完整原始输入、首次完整输出和校验错误，并重新返回完整 JSON。所有实际请求都绕过上游一小时响应缓存。
- `local_patch/videocaptioner_translation_resilience_fix.py` 统一负责完整视频预算检查、非思考/JSON 请求参数、首次响应校验、单次完整上下文修复、非空响应与缓存校验，以及防止上游 `remove_punctuation()` 把纯 `，。` 原文或译文清空。
- 最终 SRT 统一通过 `write_srt_with_intro` 读取 `[intro_subtitle]`；公开配置默认 `enabled = false`、`text = ""`、`duration_seconds = 3.0`。启用且文字非空时，首条真实字幕在配置时长或更晚开始便从 0 秒放置；否则按时间顺序寻找第一段足够长的相邻真实字幕间隙，将署名居中插入并保持 cue 时间顺序；没有合适间隙时不添加。函数会先移除已有的同文署名再重新定位，因此重复执行保持幂等，报告句数只统计真实字幕。
- 视频旁存在同名 SRT 且未传入 `--overwrite` 时，不再跳过，而是严格校验并原子注入片头署名；不进入 GPU 门禁、转录或翻译，也不需要 DeepSeek Key。新结果同样采用同目录临时文件原子替换发布。
- 每个需要转录的视频开始前通过 `nvidia-smi` 检查 GPU 0 整体核心利用率；高于 60% 时每 10 秒轮询，连续两次不高于 60% 才继续。查询不可用时记录警告并放行，避免永久阻塞；该门禁不保证处理过程中 GPU 不被其他程序抢占。
- 批处理跳过上游每视频一次且无法取得 usage 的连接探测，首个真实翻译请求同时完成连接与鉴权验证。
- 批处理将所有上游 logger 的控制台处理器静音；每个在途视频持有独立、线程安全的进度句柄，并按输入序号固定占用一个多行终端区域。首行只含批次/文件百分比、唯一进度条和 ETA，后续行显示状态及完整视频路径，长路径在本区域内换行。转录与并发下游更新均按视频路由并只原位刷新所属区域，乱序完成不会改变区域顺序；完成或失败在原区域收尾后保留最终快照。重定向输出无法原位刷新时会缓存后续完成项，等前序完成后按输入顺序写出最终多行快照。上游配置、阶段、警告、错误与堆栈继续完整写入 `AppData/logs/app.log`。
- `local_patch/videocaptioner_logging_fix.py` 将指向同一日志文件的上游 `RotatingFileHandler` 合并为单一共享处理器；Windows 外部进程占用导致轮转失败时延迟 60 秒重试，并继续写入当前日志。
- 每次批处理在 `~outputs-intermediate/VideoCaptioner/logs/batch-runs/` 建立独立 JSONL；视频尝试开始/结束、轮次结束与批次结束事件均立即 `flush` 和 `fsync`，可在无最终报告时恢复最后状态。每个 `round_finished` 同时记录本轮新增 SRT、更新已有 SRT、失败的数量及路径，并另存当前仍失败列表。

## 相对固定上游的项目差异

| 差异 | 保留位置 | 最小化结论 |
|---|---|---|
| 无界面递归批处理、GPU 门禁、单次处理、严格发布和报告 | `scripts/headless_batch.py` | 保持独立编排，不修改上游 GUI 线程 |
| 三层 TOML 与 GUI QConfig 兼容 | `videocaptioner_project_config.py`、`videocaptioner_gui_config_bridge.py` | 原单用途路径补丁已归档，统一为一个配置桥 |
| DeepSeek secret 注入 | `videocaptioner_shared_secret.py` | 临时 JSON 不含 Key，只在实际任务/连接测试时读取 |
| GUI 输出格式修复 | `videocaptioner_output_format_fix.py` | 上游仍会生成多格式，保留最小钩子和回归测试 |
| 媒体数据错误检查 | `videocaptioner_media_checker.py`、`tools/media_check/__main__.py` | FFmpeg/Pillow 解码并报告损坏区间；独立入口与音频回退共用 |
| 异常声道布局的音频转换回退 | `videocaptioner_audio_conversion_fix.py` | 上游转换失败后检查所选音轨；有限坏段等长静音，其他情况尝试显式首声道，不改上游源码 |
| Windows 日志轮转修复 | `videocaptioner_logging_fix.py` | 与请求日志分责，保持幂等安装 |
| 并发请求/响应日志配对 | `videocaptioner_request_logger_fix.py` | 上游全局队列和任务上下文无法支持多视频并发，保留 HTTP 请求对象关联与线程隔离上下文 |
| 视频级请求、空响应、缓存和纯标点修复 | `videocaptioner_translation_resilience_fix.py` | 成为批处理翻译策略和完整性校验的唯一适配点；不改上游源码 |
| VAD 关闭后的损坏 cue 与连续重复清理 | `videocaptioner_asr_cleanup.py` | 独立纯函数后处理，只由批处理编排调用；删除含 `U+FFFD` 或反向时间轴的 cue，连续相同组保留第一条，不改转录线程或上游源码 |
| 运行资源目录分流 | `scripts/prepare_runtime.py` | 只维护相对目录符号链接，不改上游路径常量或源码 |

- 已知限制：坏段静音后，Faster Whisper 仍可能在静音区生成字幕。一次完整重跑中，仍有 cue 完全落在静音区；现有发布校验保证结构和句数，不证明这些 cue 的内容来自源语音。

固定上游目录必须保持 Git clean。每个保留补丁均要求幂等安装和独立回归测试；上游修复对应缺口后再归档项目补丁。
- `local_patch/videocaptioner_request_logger_fix.py` 在 HTTP 响应钩子中按 `response.request` 记录 DeepSeek 请求与响应；响应体读取中断时记录并原样抛出网络异常，禁止访问未读取的 `response.text` 覆盖真正原因。
- 唯一处理轮完成后，CMD 统计新增 SRT、更新已有 SRT 和失败数量，逐条列出新增及更新 SRT 的完整路径和真实字幕句数，再集中显示所有失败视频的完整路径、错误类别和最后错误原因；不显示重试菜单。
- 单行进度按 Unicode 终端列宽清理宽字符残影，并根据整批已完成比例与实际耗时动态估算剩余时间。
- 报告句子数定义为同时具有合法时间轴及非空正文的真实字幕 cue 数，不包含自动片头署名。
- 视频目录只保留与视频同名的最终 `<视频名>.srt`；中间文件使用临时目录，JSON/CSV 报告统一写入项目的 `~outputs-final/batch-reports/`。
- 无参数启动批处理时第一次直接输入路径，扫描并确认数量后才处理；完成后使用持续数字菜单处理后续路径。命令行传入路径时保持不询问确认的一次性模式。

## 验证入口

- 纯本地回归测试：运行 `python -m unittest discover -s tests -p "test_*.py"`，覆盖批处理、配置、日志及本地补丁。各任务的具体样例、验收标准与验证结果记录在对应 Plan 中。

## 项目评测集

下表约定代表性输入、过程和结果。真实样例来自已完成计划及回归测试；预测样例用于覆盖边界，不表示已在真实媒体中发生。每次相关行为改变时，更新样例与验收证据。当前自动验证入口为 `python -m unittest discover -s tests -p "test_*.py"`；完整媒体流程仍需按任务计划使用真实输入验收。

| 来源 | 输入及前置状态 | 预期行为（过程） | 预期输出（结果） | 判定证据 |
|---|---|---|---|---|
| 真实：`20261104-media-check-subtool` 计划 | 正常、截断及不支持的媒体文件 | 通过 `python -m tools.media_check` 独立检查并写入报告；不启动字幕流水线 | 正常返回 0、损坏返回 1、不支持返回 2，报告标明对应状态 | `tests/test_media_checker.py`；计划中的实际入口记录 |
| 真实：批处理回归 | 含空白、损坏 cue 或重复字幕的源 SRT | 先清理和重新编号，再进行翻译与发布校验；失败不得发布残缺 SRT | 有效 cue 连续编号；无有效 cue 时记录 `invalid_or_blank_srt` | `tests/test_asr_cleanup.py`、`tests/test_headless_batch.py` |
| 真实：用户目录中的 M2T/MTS/M2TS/MOV/MXF 等 | 混合大小写、中文/空格/`%` 路径，另含非视频 DAT | 实际 BAT 仅扫描，新增格式不遗漏，DAT 先确认视频流 | 识别 1,095 个视频，其中 M2T 4 个；不进入转录、翻译或修改素材 | `tests/test_video_formats.py`；[任务记录](finished_plans/2026-11-18-video-extensions.md) |
| 真实来源 + 预测文件：PotPlayer 完整格式复核 | DLL 视频扩展名组 52 项及语言资源关联 34 项（合并 58 项）；8 个新增后缀视频内容样例与 9 个音频/封面/引用/索引样例 | 全集合核对；歧义后缀检查内容，不跟随引用，不因封面误判视频 | 58 项全部在候选集合内；8 个视频内容样例计入，9 个非视频样例排除 | `data/video-formats/potplayer-20261118.json`、`tests/test_video_formats.py`；实际 BAT 记录见同一任务 Plan |
| 预测：格式入口一致性 | 扩展列表、已加载枚举引用、重复安装、播放器拖入 | 统一枚举与校验器；保持路径大小写；延迟适配播放器，不提前引入 VLC | 格式集合一致，补丁幂等，字幕拖入行为保留 | `tests/test_video_formats.py`；原生 GUI 点击和逐格式解码需另验 |
| 预测：无 DeepSeek Key 的已有 SRT | 视频旁已有合法同名 SRT，未传 `--overwrite` | 严格检查已有 SRT 并仅处理片头署名，不启动转录或翻译 | 最终 SRT 有效且没有重复署名 | `tests/test_headless_batch.py`；真实入口按需补验 |
| 真实：换目录后输入路径闪退；预测：再次移动及异常输入 | 本机旧 editable 路径及 4 个失效 Junction；带引号和 CMD 元字符的目录；错误输入 | 从当前项目加载源码，使用相对资源链接；取消不进入转录或翻译；错误信息可见 | BAT 正常扫描并返回菜单；已有字幕流程完成；相对链接随测试目录移动后可用 | `tests/test_headless_batch.py`、`tests/test_prepare_runtime.py`；实际 BAT 与相对路径移动小样本验证通过 |
| 预测：翻译响应缺键或空译文 | 首次 DeepSeek 响应不完整 | 只执行规定的一次完整上下文修复，并严格校验修复响应 | 合格时发布完整双语 SRT；仍不合格时记录失败且不发布 | `tests/test_translation_resilience_fix.py`；真实 API 情形需另验 |
