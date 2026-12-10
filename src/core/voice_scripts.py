"""全仓语音播报文本单一真源（Single Source of Truth）。

设计目的：
- UI 层（main / sleep_window / nap_window / stretch_window / memo_window）与离线声纹缓存生成器
  （scripts/build_ojousama_voice_cache.py）共同 import 本模块函数，彻底消除“两份手抄导致
  1 字符差异即静默回退生硬 SAPI5”的结构隐患。
"""

from core.config import (
    FREE_REST_DONE_VOICE_SCRIPT,
    HEAVY_SCAN_VOICE_SCRIPT,
    NAP_PROMPT_VOICE_SCRIPT,
    NAP_START_VOICE_SCRIPT,
    NAP_WAKE_VOICE_SCRIPT,
    NIGHTWATCH_POWER_VOICE_SCRIPT,
    STRETCH_PRE_ALERT_VOICE_SCRIPT,
    XUNXIANG_MASTER_VOICE_SCRIPT,
)

# 固定状态提示语
VOICE_XUNXIANG_CANCEL = "总台十分钟批阅沙漏已销账，去放松吧。"
VOICE_XUNXIANG_START = "总台十分钟批阅与发包沙漏已开启，各子仓请五分钟内聊完封单。"
VOICE_ENABLED_ON = "语音播报引导已开启。"
VOICE_MEMO_SNOOZE_10M = "好的，已为您推迟十分钟后再提醒。"
VOICE_EEG_GREEN_DONE = "脑电哨兵确认你的前额紧绷已退回绿区，物理灭火完成！"
VOICE_STRETCH_COMPLETED_10M = (
    "本轮十分钟带练完成，已为你点亮勋章，现在进入二十五分钟自由活动时间，去好好放松吧。"
)
VOICE_STRETCH_UNFINISHED = "休息时间结束。检测到期间仍在操作键鼠，本次未自动点亮勋章。"
VOICE_SLEEP_CURFEW = (
    "已经进入深夜宵禁时间。硬撑睡意会消耗明天的自控力。请把想做的事寄存到框里，按下回车立即锁屏睡觉。"
)


def sleep_calm_voice(calm_time: str) -> str:
    return (
        f"现在是 {calm_time}，脱屏着陆第一步。请随水服下一粒茶氨酸，不再拆开任何新盲盒。"
        "接下来半小时可以清理桌面，把明天早上运动的衣服和水壶准备好。"
    )


def sleep_bath_voice(bath_time: str) -> str:
    return (
        f"现在是 {bath_time}，脱屏着陆第二步。强烈建议现在就锁掉电脑离开书房！"
        "去洗个温水澡或泡脚十五分钟，顺便揉按放松今天运动后的小腿肌肉，让身体自然升温散热产生睡意。"
    )


def sleep_wind_down_voice(wind_down_time: str, target_bedtime: str) -> str:
    return (
        f"现在是 {wind_down_time}，脱屏着陆第三步。请把手机留在客厅充电，随温水服下一到两粒甘氨酸镁，"
        f"拧开床头暖光灯翻十页纸质书，{target_bedtime} 准时关灯冥想入睡。"
    )


def sleep_dawn_guard_voice(curfew_end: str) -> str:
    return (
        f"现在还不到早上 {curfew_end}，凌晨醒来只是睡眠周期切换的正常微浪。"
        "请按下回车锁屏回床，把耳朵轻轻放向窗外安静的夜色，哪怕只是闭眼静静躺着，身体就已经在继续修复了。"
    )


def sleep_bedtime_voice(curfew_end: str) -> str:
    return (
        "十点到了，正是你自然睡意浮现的黄金窗口。如果心里还惦记着想试的新东西，"
        f"请用十秒钟写进大象停车场留给明早 {curfew_end} 后享用，现在按回车锁屏去冥想入睡吧。"
    )


def free_rest_done_voice(pending_count: int) -> str:
    if pending_count > 0:
        return (
            f"二十五分钟自由活动结束了，收件箱里有 {pending_count} 项新交付物，"
            "可以回桌开启新一轮十五分钟工作啦。"
        )
    return FREE_REST_DONE_VOICE_SCRIPT


__all__ = [
    "FREE_REST_DONE_VOICE_SCRIPT",
    "HEAVY_SCAN_VOICE_SCRIPT",
    "NAP_PROMPT_VOICE_SCRIPT",
    "NAP_START_VOICE_SCRIPT",
    "NAP_WAKE_VOICE_SCRIPT",
    "NIGHTWATCH_POWER_VOICE_SCRIPT",
    "STRETCH_PRE_ALERT_VOICE_SCRIPT",
    "XUNXIANG_MASTER_VOICE_SCRIPT",
    "VOICE_EEG_GREEN_DONE",
    "VOICE_ENABLED_ON",
    "VOICE_MEMO_SNOOZE_10M",
    "VOICE_SLEEP_CURFEW",
    "VOICE_STRETCH_COMPLETED_10M",
    "VOICE_STRETCH_UNFINISHED",
    "VOICE_XUNXIANG_CANCEL",
    "VOICE_XUNXIANG_START",
    "free_rest_done_voice",
    "sleep_bath_voice",
    "sleep_bedtime_voice",
    "sleep_calm_voice",
    "sleep_dawn_guard_voice",
    "sleep_wind_down_voice",
]
