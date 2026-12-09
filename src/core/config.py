"""全局路径常量与系统默认配置。"""

import copy
import os

SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(SRC_DIR)
ASSETS_DIR = os.path.join(SRC_DIR, "assets")

CONFIG_FILE = os.path.join(PROJECT_ROOT, "config.json")
HABIT_DATA_FILE = os.path.join(PROJECT_ROOT, "habit_data.json")
AGENT_JOBS_FILE = os.path.join(PROJECT_ROOT, "agent_jobs.json")
VOICE_MEMOS_FILE = os.path.join(PROJECT_ROOT, "voice_memos.json")
LOG_FILE = os.path.join(PROJECT_ROOT, "app.log")

SINGLETON_HOST = "127.0.0.1"
SINGLETON_PORT = 45678

# 21:50 向外听夜色·正向免责入眠引导语（零身体扫描、零反向暗示词、零告别指令）
HEAVY_SCAN_GUIDE_TEXT = (
    "🛌 21:50 关灯打烊 · 向外听夜色：白天已经彻底收工，把耳朵轻轻放向窗外的安静夜色或暖雨声；"
    "哪怕只是闭着眼听夜色，身心就已经在深层修复了。"
)

HEAVY_SCAN_VOICE_SCRIPT = (
    "夜色已经很深了，这一天已经稳稳地落下了帷幕。上床关灯后，把耳朵轻轻放向窗外的安静夜色。"
    "如果偶尔有一两片思绪像落叶一样飘过，就任由它轻轻飘向远方。"
    "哪怕只是这样闭着眼听夜色，身心就已经在被温柔地滋养了。把世界交还给夜空，安心歇息就好。"
)

NAP_PROMPT_VOICE_SCRIPT = (
    "中午好，现在进入黄金午休窗口。如果午饭还没服辅酶 Q10 与牛磺酸多维，记得随餐吃掉，别拖到晚上。"
    "建议闭眼小憩二十分钟，既能降压松弛、修复下午精力，又不会进入深睡透支今晚十点的困意。"
)

NAP_START_VOICE_SCRIPT = (
    "二十分钟黄金午休开始。请靠稳椅背或平躺闭眼，放松眉心与下巴，"
    "把呼吸放慢放长，不必强求睡着，安心静息就好，到点我会轻声叫醒你。"
)

NAP_WAKE_VOICE_SCRIPT = (
    "二十分钟黄金午休结束。请先慢慢动一动手指和脚趾，深吸一口气，舒展一下双肩，"
    "精神饱满地迎接下午吧。"
)

BP_RELIEF_PROMPT_VOICE_SCRIPT = (
    "现在进入傍晚护血管减压窗口。建议起身做三分钟循证血管减压操，"
    "温和释放一氧化氮舒张末梢血管，松开太阳穴与后槽牙，给舒张压松绑。"
)

NIGHTWATCH_POWER_VOICE_SCRIPT = (
    "全部守夜人任务已安全交卷并备齐审核材料。若你当前不在电脑前，系统将在倒计时结束后自动休息。"
)

XUNXIANG_MASTER_TIMER_ID = "memo_xunxiang_master_10m"
XUNXIANG_MASTER_MINUTES = 10
XUNXIANG_MASTER_VOICE_SCRIPT = (
    "本轮十分钟批阅与讨论时间到了。就只做目前阶段已经明确的内容吧，先封单让各项目 AI 干活去，你先离屏放松。"
    "下一轮等看到初步成果，或者放松时找到新灵感再来讨论。"
)

STRETCH_PRE_ALERT_VOICE_SCRIPT = (
    "还有一分钟收尾封单，马上进入十分钟降压带练。"
)

FREE_REST_DONE_VOICE_SCRIPT = (
    "二十五分钟自由活动结束了，可以回桌开启新一轮十五分钟工作，或者再放松二十五分钟。"
)

DEFAULT_CONFIG = {
    "schema_version": 12,
    "nap": {
        "enabled": True,
        "start_time": "12:45",            # 午后警觉低谷入口，温柔提醒黄金小憩
        "window_end": "13:55",            # 最晚 13:55 前入睡（确保 14:15 前醒来，不透支今晚 22:00 睡眠压力）
        "duration_minutes": 20,           # 临床黄金 Power Nap / NSDR 20 分钟（避开 N3 睡眠惯性）
        "snooze_minutes": 15,
    },
    "sleep": {
        "inbox_digest_enabled": False,    # 单轨 15m->10m->25m 模式默认关闭独立 35m 巡检（改为 25m 自由结束时统一报收件箱，彻底零冲突）
        "inbox_digest_interval_minutes": 35,
        "inbox_digest_start": "08:30",
        "inbox_digest_end": "20:30",
        "calm_time": "20:30",             # 节点1：服茶氨酸 + 备好明早运动装备/清桌面
        "bath_time": "21:00",             # 节点2：推荐提前锁屏离桌！去温水洗澡/泡脚+放松运动肌群
        "wind_down_time": "21:30",        # 节点3：服甘氨酸镁(1~2粒)，手机留客厅，翻纸质书
        "scan_time": "21:50",             # 节点4：关灯免检入眠（拔掉闭路摄像头，慢语速引导语）
        "target_bedtime": "22:00",        # 节点5：最后锁屏红线，熄灯躺平顺势入睡
        "grace_minutes": 10,              # 准点判定宽限分钟数（22:10 前锁屏均计为准点）
        "curfew_start": "22:30",          # 深夜宵禁开始时间
        "dawn_guard_start": "03:00",      # 黎明防早醒切换点（03:00~06:00 劝回床内观冥想或暖灯翻纸书）
        "curfew_end": "06:00",            # 黎明禁区结束（06:00 后正式解禁）
        "curfew_interval_minutes": 10,
        "snooze_minutes": 15,
        "auto_lock_screen": True,
    },
    "stretch": {
        "work_start_time": "09:00",       # 09:00 开启单轨工作/带练节拍（09:00 前静默不打扰）
        "work_minutes": 15,               # 每轮工作 15 分钟强制打断
        "stretch_seconds": 600,           # 10 分钟三段式降压语音带练
        "free_rest_minutes": 25,          # 带练完成后 25 分钟完全离屏自由活动
        "pre_alert_seconds": 60,          # 第 14 分钟提前 60 秒柔和预告收尾封单
        "snooze_minutes": 2,              # 预告胶囊最多延 2 分钟封单
        "quick_snooze_seconds": 60,
        "bp_relief_time": "16:45",        # 傍晚血压小高峰提醒点（常规 10m 带练已全程内置血管减压段）
        "daily_target": 6,                # 每日 6 轮（累计 60 分钟温和降压带练）
        "idle_pause_seconds": 900,
    },
    "eeg": {
        "enabled": True,
        "udp_host": "127.0.0.1",
        "udp_port": 9199,
        "ctrl_port": 9198,
        "sdk_root": r"X:\eeg\eeg_alg_sdk",
        "flow_strain_max": 45.0,
        "flow_bucket_max": 20.0,
        "max_flow_defer_seconds": 900,
        "natural_pause_seconds": 2.5,
    },
    "voice": {
        "enabled": True,
        "rate": 0,
        "volume": 95,
    },
    "audio": {
        "bgm_enabled": True,
        "volume": 0.18,
        "surprise_dir": r"F:\04_影音书库\教程与综合媒体\G_综合媒体\acg歌\04_奇幻史诗RPG",
    },
}


def deep_merge_config(user_cfg: dict) -> dict:
    """将用户配置与默认配置深度合并（白名单过滤，自动剥离废弃残渣字段）。"""
    merged = copy.deepcopy(DEFAULT_CONFIG)
    if not isinstance(user_cfg, dict):
        return merged

    raw_ver = user_cfg.get("schema_version", 0)
    try:
        old_ver = int(raw_ver) if raw_ver is not None else 0
    except (TypeError, ValueError):
        old_ver = 0

    for key, val in user_cfg.items():
        if key == "schema_version" or key not in merged:
            continue
        if isinstance(merged[key], dict):
            if not isinstance(val, dict):
                continue
            if key == "sleep" and old_ver < 6:
                continue
            for sub_k, sub_v in val.items():
                if sub_k in merged[key]:
                    merged[key][sub_k] = sub_v
        else:
            merged[key] = val

    # v11 -> v12 单轨节律迁移（09:00 开工 · 15m 工作 ➔ 10m 降压带练 ➔ 25m 自由活动，关闭冲突的独立 35m 巡检）
    if old_ver < 12:
        merged["stretch"]["work_start_time"] = DEFAULT_CONFIG["stretch"]["work_start_time"]
        merged["stretch"]["work_minutes"] = DEFAULT_CONFIG["stretch"]["work_minutes"]
        merged["stretch"]["stretch_seconds"] = DEFAULT_CONFIG["stretch"]["stretch_seconds"]
        merged["stretch"]["free_rest_minutes"] = DEFAULT_CONFIG["stretch"]["free_rest_minutes"]
        merged["stretch"]["pre_alert_seconds"] = DEFAULT_CONFIG["stretch"]["pre_alert_seconds"]
        merged["stretch"]["snooze_minutes"] = DEFAULT_CONFIG["stretch"]["snooze_minutes"]
        merged["stretch"]["daily_target"] = DEFAULT_CONFIG["stretch"]["daily_target"]
        merged["sleep"]["inbox_digest_enabled"] = False

    return merged
