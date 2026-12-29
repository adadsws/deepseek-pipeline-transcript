"""批处理状态文字：过程/等待用“中”，阶段和任务结果用“已”。"""

from __future__ import annotations

import re


ERROR_LABELS = {
    "coordination": "任务或字幕输出冲突", "asr": "转录失败", "ffmpeg": "音频转换失败",
    "invalid_or_blank_srt": "字幕校验失败", "input": "输入无效", "unknown": "处理异常",
    "deepseek_auth": "翻译服务鉴权失败", "deepseek_rate_limit": "翻译请求限流或额度不足",
    "deepseek_connection": "翻译连接失败或请求超时", "deepseek_incomplete_output": "译文不完整",
    "deepseek_server": "翻译服务异常",
}


def transcription_status(message: str) -> str:
    if "失败" in message:
        return "已失败：转录失败"
    if "完成" in message or "已下载" in message:
        return "后处理等待中：已完成转录"
    return "音频转换中" if "转换音频" in message or "音频转换" in message else "转录中"


def translation_status(message: str, *, retry: bool = False) -> str:
    if message.startswith("重新翻译中"):
        return message
    if "失败" in message or "终止" in message:
        return "已失败：字幕处理失败"
    if "完成" in message:
        return "字幕校验与保存中"
    if retry:
        return "重新翻译中：成品字幕缺句"
    if "断句" in message:
        return "字幕断句中"
    if "优化" in message:
        return "字幕优化中"
    if "验证" in message:
        return "翻译配置校验中"
    return "翻译中"


def completed_status(operation: str, count: int, intro_status: str) -> str:
    actions = {
        "success": f"已完成：已生成字幕（{count} 条）",
        "updated_existing": f"已完成：已处理现有字幕（{count} 条，未重新转录或翻译）",
        "reused": f"已跳过：已复用有效成品（{count} 条，未重新转录或翻译）",
    }
    return actions[operation] + "｜" + intro_status


def failure_status(category: str, reason: str, *, output_exists: bool = False) -> str:
    if category == "coordination" and "不同视频共用" in reason:
        suffix = "已保留现有字幕" if output_exists else "已阻止写入"
        return "已失败：字幕输出路径冲突，" + suffix
    if category == "coordination" and ("其他程序" in reason or "发布时已存在" in reason):
        return "已失败：目标字幕已变化，" + ("已保留现有字幕" if output_exists else "已停止写入")
    label = ERROR_LABELS.get(category, "处理异常")
    return "已失败：" + (reason if re.search(r"[\u4e00-\u9fff]", reason) else label)


def format_status(message: str) -> str:
    """保留新状态全文；兼容旧调用而不凭旧文案断言实际添加过署名。"""
    if message.startswith("已有同名 SRT 已加入署名"):
        count = re.search(r"（(\d+) 句）", message)
        return "已完成：已处理现有字幕" + (f"（{count.group(1)} 条）" if count else "")
    if message.startswith("完成：复用"):
        return message.replace("完成：复用其他窗口结果", "已跳过：已复用有效成品").replace("句", "条")
    if message.startswith(("已完成", "已跳过", "已失败", "准备中", "音频转换中", "转录中", "后处理等待中", "源字幕清理中",
                           "翻译准备中", "翻译中", "重新翻译中", "字幕", "资源", "启动间隔等待中",
                           "重复任务等待中")):
        return message
    if message == "准备":
        return "准备中"
    if message.startswith("转录完成"):
        return "后处理等待中：已完成转录" + message[len("转录完成"):].replace("句", "条")
    if message.startswith("翻译重试") or message.startswith("成品字幕缺句"):
        return "重新翻译中：成品字幕缺句"
    if message.startswith("转录"):
        return transcription_status(message)
    if message.startswith("翻译"):
        return translation_status(message)
    if message.startswith("源字幕后处理完成"):
        return message.replace("源字幕后处理完成", "翻译准备中：已清理源字幕", 1).replace("句", "条")
    if message == "校验并发布":
        return "字幕校验与保存中"
    if message.startswith("完成（"):
        return "已完成：已生成字幕" + message[len("完成"):].replace("句", "条")
    if message.startswith("失败："):
        return "已失败：" + ERROR_LABELS.get(message.split("：", 1)[1], "处理异常")
    return message


def compact_status(message: str) -> str:
    """交互进度只保留阶段和结果，完整原因、数量及署名动作另存报告。"""
    main, separator, intro = format_status(message).partition("｜")
    for prefix, label in (("已完成：已生成字幕", "已生成"),
                          ("已完成：已处理现有字幕", "已处理"),
                          ("已跳过：已复用有效成品", "已复用")):
        if main.startswith(prefix):
            count = re.search(r"（(\d+) 条", main)
            main = label + (count.group(1) + "条" if count else "")
            break
    else:
        stages = {
            "音频转换中": "转换中", "后处理等待中": "后处理等待中",
            "源字幕清理中": "清理中", "源字幕校验中": "校验中",
            "翻译准备中": "翻译准备中", "重新翻译中": "重新翻译中",
            "字幕校验与保存中": "校验保存中", "翻译配置校验中": "翻译校验中",
            "资源读数等待中": "读数等待中", "启动间隔等待中": "启动等待中",
            "重复任务等待中": "重复等待中", "字幕输出等待中": "输出等待中",
        }
        if main.startswith("资源等待中"):
            metrics = [name for name in ("CPU", "物理内存", "显存") if name in main]
            main = (metrics[0].replace("物理内存", "内存") if len(metrics) == 1 else "资源") + "超限等待中"
        else:
            main = stages.get(main.split("：", 1)[0], main)
    if not separator:
        return main
    credits = {
        "已添加署名": "署名新增", "已保留署名": "署名保留",
        "已调整署名位置": "署名移位", "已去重署名": "署名去重",
        "已去重并调整署名位置": "署名去重移位", "已移除署名": "署名移除",
        "已跳过署名：未启用": "署名未启用", "已跳过署名：未配置文字": "署名未配置",
        "已跳过署名：无可用时间段": "署名无空隙", "已跳过署名：署名时长无效": "署名时长无效",
        "已跳过署名处理：复用成品": "署名未处理",
    }
    return main + "/" + credits.get(intro, credits.get(intro.split("：", 1)[0], intro))
