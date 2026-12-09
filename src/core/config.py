"""全局路径常量、首月四阶演进元数据与系统默认配置。"""

import copy
import os

SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(SRC_DIR)
ASSETS_DIR = os.path.join(SRC_DIR, "assets")

CONFIG_FILE = os.path.join(PROJECT_ROOT, "config.json")
HABIT_DATA_FILE = os.path.join(PROJECT_ROOT, "habit_data.json")
HEALTH_DATA_FILE = os.path.join(PROJECT_ROOT, "health_data.json")
JOURNAL_DATA_FILE = os.path.join(PROJECT_ROOT, "journal_data.json")
LIFE_GAME_FILE = os.path.join(PROJECT_ROOT, "life_game.json")
AGENT_JOBS_FILE = os.path.join(PROJECT_ROOT, "agent_jobs.json")
VOICE_MEMOS_FILE = os.path.join(PROJECT_ROOT, "voice_memos.json")
LOG_FILE = os.path.join(PROJECT_ROOT, "app.log")

SINGLETON_HOST = "127.0.0.1"
SINGLETON_PORT = 45678

MONTH1_STAGE_META = {
    1: {
        "week": 1,
        "code": "energy_foundation",
        "title": "第 1 周 · 生理筑基周",
        "subtitle": "20:30~22:00 脱屏着陆仪式 + 06:00 防早醒禁区 + 久坐语音拉伸",
        "enabled_modules": ["sleep_guardian", "stretch_coach"],
        "goal_desc": "每晚按离线清单脱屏着陆（泡脚/纸书/冥想），守住 06:00 前黑屏，日均 5 次拉伸",
    },
    2: {
        "week": 2,
        "code": "body_metrics",
        "title": "第 2 周 · 体征反馈周",
        "subtitle": "解锁晨起体重/血压 10 秒快照与 14 天趋势图",
        "enabled_modules": ["sleep_guardian", "stretch_coach", "body_metrics"],
        "goal_desc": "保持整觉与拉伸，连续记录晨起体征，观察舒张压与体重下降趋势",
    },
    3: {
        "week": 3,
        "code": "focus_integrity",
        "title": "第 3 周 · 专注诚实周",
        "subtitle": "解锁晨间无手机冲刺与休息时 1 秒诚实度微投票",
        "enabled_modules": ["sleep_guardian", "stretch_coach", "body_metrics", "focus_vote"],
        "goal_desc": "醒来前 2 小时专注头等舱任务，每次休息诚实投出专注选票",
    },
    4: {
        "week": 4,
        "code": "values_awakening",
        "title": "第 4 周 · 价值唤醒周",
        "subtitle": "在充沛精力之上确立 3 条个人核心信条与周度轻复盘",
        "enabled_modules": [
            "sleep_guardian",
            "stretch_coach",
            "body_metrics",
            "focus_vote",
            "life_creed",
        ],
        "goal_desc": "以身心合一的能量确立长期主义信条，完成首月蜕变闭环",
    },
}

# 21:50 关掉闭路摄像头·免检入眠引导语（不数数字 + 不向内查岗心跳，外向听夜色）
HEAVY_SCAN_GUIDE_TEXT = (
    "🛌 21:50 保安下班免检入眠（拔掉闭路摄像头）：不数数字，也不检查心跳和睡着没有；"
    "把耳朵轻轻放向窗外的安静夜色，默念「念头和悸动只是随机生化副产物，保安已经下班了」，"
    "任由双肩与小腿像暖沙一样自然陷进床垫。"
)

HEAVY_SCAN_VOICE_SCRIPT = (
    "现在开启睡前免检入眠引导。上床关灯后，先把脑子里的闭路摄像头关掉。"
    "不数数字，不检查心跳，也不检查自己睡着没有。"
    "把耳朵轻轻放向窗外的安静夜色，所有冒出来的念头和悸动，都只是随机的生化副产物，保安已经下班了。"
    "鼻子轻轻吸气，缓慢长长呼气，任由眼皮、下巴、双肩和小腿像暖沙一样自然陷进床垫。晚安。"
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

AI_PREP_VOICE_SCRIPT = (
    "现在是晚上七点半，距离八点半脱屏还有一小时。"
    "请花十分钟和 AI 一起拟好明早六点的无人值守任务清单存入派单舱。"
    "明早六点起床一键发给 AI 干活，九点半晨峰退去再回来验收成果，今晚和明早都不用你操心动脑。"
)

BP_RELIEF_PROMPT_VOICE_SCRIPT = (
    "现在进入护血管减压窗口。建议起身做三分钟循证血管减压操，"
    "温和释放一氧化氮舒张末梢血管，松开太阳穴与后槽牙，给舒张压松绑。"
)

REVIEW_INBOX_VOICE_SCRIPT = (
    "早上好，现在是九点半黄金稳态验收时刻。"
    "你的待人类确认收件箱里有智能体交卷的实物成果等待拍板，点开收件箱即可一眼验收。"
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

DEFAULT_CONFIG = {
    "schema_version": 10,
    "current_week": 1,
    "nap": {
        "enabled": True,
        "start_time": "12:45",            # 午后警觉低谷入口，温柔提醒黄金小憩
        "window_end": "13:55",            # 最晚 13:55 前入睡（确保 14:15 前醒来，不透支今晚 22:00 睡眠压力）
        "duration_minutes": 20,           # 临床黄金 Power Nap / NSDR 20 分钟（避开 N3 睡眠惯性）
        "snooze_minutes": 15,
    },
    "sleep": {
        "review_reminder_time": "09:30",  # 晨峰退去黄金验收时刻：仅当收件箱有待确认工单时提醒
        "inbox_digest_enabled": True,     # 🐘 驯象人日间批处理巡检：每整 35 分钟检查一次收件箱（有交付物才喊、无货闭嘴）
        "inbox_digest_interval_minutes": 35,
        "inbox_digest_start": "08:30",
        "inbox_digest_end": "20:30",
        "ai_prep_time": "19:30",          # 节点0：19:30 与 AI 拟好明早 06:00 无人值守任务单（消灭算力空置焦虑）
        "calm_time": "20:30",             # 节点1：服茶氨酸 + 备好明早爬山装备/清桌面
        "bath_time": "21:00",             # 节点2：推荐提前锁屏离桌！去温水洗澡/泡脚+放松爬山肌群
        "wind_down_time": "21:30",        # 节点3：服甘氨酸镁(1~2粒)，手机留客厅，翻纸质书
        "scan_time": "21:50",             # 节点4：关灯免检入眠（拔掉闭路摄像头，慢语速引导语）
        "target_bedtime": "22:00",        # 节点5：最后锁屏红线，熄灯躺平顺势入睡
        "grace_minutes": 10,              # 准点判定宽限分钟数（22:10 前锁屏均计为准点）
        "curfew_start": "22:30",          # 深夜宵禁开始时间
        "dawn_guard_start": "03:00",      # 黎明防早醒切换点（03:00~06:00 劝回床内观冥想或暖灯翻纸书）
        "curfew_end": "06:00",            # 黎明禁区结束（06:00 后正式解禁并兑现大象任务）
        "curfew_interval_minutes": 10,
        "snooze_minutes": 15,
        "auto_lock_screen": True,
    },
    "stretch": {
        "work_minutes": 35,
        "stretch_seconds": 180,
        "pre_alert_seconds": 30,
        "snooze_minutes": 5,
        "quick_snooze_seconds": 60,
        "bp_morning_time": "11:15",       # 上午攻坚中段血管减压操加餐提醒点
        "bp_relief_time": "16:45",        # 傍晚血压小高峰专属 3 分钟血管减压操提醒点
        "daily_target": 5,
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
        "reminder_bgm_path": None,
        "surprise_dir": r"F:\04_影音书库\教程与综合媒体\G_综合媒体\acg歌\04_奇幻史诗RPG",
    },
}


def deep_merge_config(user_cfg: dict) -> dict:
    """将用户配置与默认配置深度合并（白名单过滤，自动剥离 v2 时代废弃残渣字段）。"""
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

    week = merged.get("current_week", 1)
    if not isinstance(week, int) or week not in MONTH1_STAGE_META:
        merged["current_week"] = 1
    return merged
