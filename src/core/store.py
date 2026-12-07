"""原子 JSON 持久化层与首月习惯数据仓储。

特性：
- 使用可重入锁 RLock 串行化多线程读写，杜绝并发写坏与重入死锁。
- 原子落盘策略：写入 .tmp -> 备份 .bak -> os.replace 原子替换。
- 引入「逻辑自然日」(Logical Date，默认以 06:00 黎明禁区结束为跨日分界)，
  确保深夜宵禁与凌晨 4~5 点早醒事件均准确归属当晚睡眠周期。
"""

import json
import logging
import os
import shutil
import threading
from datetime import date, datetime, time as dt_time, timedelta
from typing import Any, Callable, Dict, List, Optional

from core.config import (
    CONFIG_FILE,
    HABIT_DATA_FILE,
    HEALTH_DATA_FILE,
    JOURNAL_DATA_FILE,
    LIFE_GAME_FILE,
    deep_merge_config,
)

_io_lock = threading.RLock()


def parse_hhmm(hhmm: str, fallback: dt_time = dt_time(22, 0)) -> dt_time:
    """安全解析 'HH:MM' 字符串为 datetime.time。"""
    try:
        parts = hhmm.strip().split(":")
        return dt_time(int(parts[0]), int(parts[1]))
    except (ValueError, IndexError, AttributeError):
        return fallback


def get_logical_date_str(now: Optional[datetime] = None, boundary_hhmm: str = "06:00") -> str:
    """获取当前时刻对应的逻辑日期字符串 (YYYY-MM-DD)。
    凌晨 boundary_hhmm (默认 06:00) 之前的时刻归入前一天夜晚睡眠周期。
    """
    now = now or datetime.now()
    boundary = parse_hhmm(boundary_hhmm, dt_time(6, 0))
    if now.time() < boundary:
        return (now.date() - timedelta(days=1)).isoformat()
    return now.date().isoformat()


class JsonStore:
    """带线程锁、自动备份与原子替换的 JSON 存储器。"""

    def __init__(self, filepath: str, default_factory: Callable[[], Any] = dict):
        self.filepath = filepath
        self.default_factory = default_factory

    def load(self) -> Any:
        with _io_lock:
            if not os.path.exists(self.filepath):
                return self.default_factory()
            try:
                with open(self.filepath, "r", encoding="utf-8") as fh:
                    return json.load(fh)
            except (json.JSONDecodeError, OSError, PermissionError):
                logging.error("加载 JSON 失败，回退默认值: %s", self.filepath, exc_info=True)
                return self.default_factory()

    def save(self, data: Any) -> None:
        with _io_lock:
            parent = os.path.dirname(self.filepath)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp_path = self.filepath + ".tmp"
            bak_path = self.filepath + ".bak"
            try:
                with open(tmp_path, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2, ensure_ascii=False)
                if os.path.exists(self.filepath):
                    shutil.copy2(self.filepath, bak_path)
                os.replace(tmp_path, self.filepath)
            except (OSError, PermissionError):
                logging.error("原子保存 JSON 失败: %s", self.filepath, exc_info=True)
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass


def _default_habit_root() -> Dict[str, Any]:
    return {
        "schema_version": 2,
        "days": {},
    }


def _default_day_entry(target_bedtime: str = "22:00", stretch_target: int = 5) -> Dict[str, Any]:
    return {
        "sleep": {
            "target_bedtime": target_bedtime,
            "ai_prep_notified": False,     # 19:30 与 AI 拟定明早 06:00 无人值守任务单提醒标记
            "calm_notified": False,        # 20:30 茶氨酸+备爬山包提醒标记
            "bath_notified": False,        # 21:00 脱屏去泡脚/洗澡松解提醒标记
            "wind_down_notified": False,   # 21:30 甘氨酸镁+翻纸质书提醒标记
            "scan_notified": False,        # 21:50 关灯沉重感扫描引导语提醒标记
            "snooze_used": False,
            "elephant_note": "",           # 睡前寄存的「明早头等舱任务」（哄大象安心睡觉）
            "pc_lock_time": None,          # "HH:MM:SS"
            "pc_on_time": None,            # bool: 电脑是否在目标宽限期内锁屏离场
            "dawn_wake_intercepts": 0,     # 03:00~06:00 早醒碰电脑被劝回床冥想的次数
            "morning_checkin_tier": None,  # "on_time" | "slightly_late" | "late"
            "achieved": None,              # 最终综合判定是否按时睡觉
        },
        "stretch": {
            "target_count": stretch_target,
            "completed_count": 0,
            "rest_only_count": 0,
            "emergency_resets_used": 0,
            "bp_morning_notified": False,  # 11:15 上午血管减压操加餐提醒标记
            "bp_relief_notified": False,   # 16:45 傍晚血压小高峰血管减压操提醒标记
            "sessions": [],                # [{"time": "HH:MM:SS", "routine_id": "..."}]
        },
        "nap": {
            "prompted": False,
            "completed": False,
            "skipped": False,
            "start_time": None,
            "duration_minutes": 0,
        },
        # 为第 2~4 周预留无损扩展槽位
        "metrics": None,
        "focus_votes": [],
    }


class HabitRepository:
    """封装配置与每日习惯数据的读写业务操作。"""

    def __init__(
        self,
        config_path: str = CONFIG_FILE,
        habit_path: str = HABIT_DATA_FILE,
        health_path: str = HEALTH_DATA_FILE,
        journal_path: str = JOURNAL_DATA_FILE,
        life_game_path: str = LIFE_GAME_FILE,
    ):
        self.config_store = JsonStore(config_path, lambda: deep_merge_config({}))
        self.habit_store = JsonStore(habit_path, _default_habit_root)
        self.health_store = JsonStore(health_path, dict)
        self.journal_store = JsonStore(journal_path, dict)
        self.life_game_store = JsonStore(life_game_path, dict)

    def load_config(self) -> Dict[str, Any]:
        raw = self.config_store.load()
        if not isinstance(raw, dict):
            raw = {}
        merged = deep_merge_config(raw)
        if merged != raw:
            self.config_store.save(merged)
        return merged

    def save_config(self, cfg: Dict[str, Any]) -> None:
        self.config_store.save(deep_merge_config(cfg))

    def get_day_record(self, logical_date: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        cfg = cfg or self.load_config()
        target_bedtime = cfg["sleep"]["target_bedtime"]
        stretch_target = cfg["stretch"]["daily_target"]
        with _io_lock:
            root = self.habit_store.load()
            days = root.setdefault("days", {})
            if logical_date not in days:
                days[logical_date] = _default_day_entry(target_bedtime, stretch_target)
                self.habit_store.save(root)
            else:
                default_entry = _default_day_entry(target_bedtime, stretch_target)
                if not isinstance(days[logical_date], dict):
                    days[logical_date] = default_entry
                else:
                    for sec in ("sleep", "stretch", "nap"):
                        if sec not in days[logical_date] or not isinstance(days[logical_date][sec], dict):
                            days[logical_date][sec] = default_entry[sec]
                        else:
                            for k, v in default_entry[sec].items():
                                days[logical_date][sec].setdefault(k, v)
            return days[logical_date]

    def update_day_record(
        self,
        logical_date: str,
        mutator: Callable[[Dict[str, Any]], None],
        cfg: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        cfg = cfg or self.load_config()
        with _io_lock:
            root = self.habit_store.load()
            days = root.setdefault("days", {})
            if logical_date not in days:
                days[logical_date] = _default_day_entry(
                    cfg["sleep"]["target_bedtime"],
                    cfg["stretch"]["daily_target"],
                )
            record = days[logical_date]
            mutator(record)
            self.habit_store.save(root)
            return record

    def mark_calm_notified(self, logical_date: str) -> None:
        self.update_day_record(
            logical_date,
            lambda r: r["sleep"].__setitem__("calm_notified", True),
        )

    def mark_ai_prep_notified(self, logical_date: str) -> None:
        self.update_day_record(
            logical_date,
            lambda r: r["sleep"].__setitem__("ai_prep_notified", True),
        )

    def mark_bp_morning_notified(self, logical_date: str) -> None:
        self.update_day_record(
            logical_date,
            lambda r: r["stretch"].__setitem__("bp_morning_notified", True),
        )

    def mark_bp_relief_notified(self, logical_date: str) -> None:
        self.update_day_record(
            logical_date,
            lambda r: r["stretch"].__setitem__("bp_relief_notified", True),
        )

    def save_ai_dispatch_plan(self, plan_text: str, now: Optional[datetime] = None) -> str:
        """保存今晚与 AI 共同拟定的「明早 06:00 AI 无人值守任务清单」（复用 elephant_note 槽位保持完全兼容）。"""
        cfg = self.load_config()
        now = now or datetime.now()
        logical_date = get_logical_date_str(now, cfg["sleep"]["curfew_end"])
        cleaned = (plan_text or "").strip()
        self.update_day_record(
            logical_date,
            lambda r: r["sleep"].__setitem__("elephant_note", cleaned),
            cfg,
        )
        return cleaned

    def get_ai_dispatch_plan(self, now: Optional[datetime] = None) -> str:
        cfg = self.load_config()
        now = now or datetime.now()
        logical_date = get_logical_date_str(now, cfg["sleep"]["curfew_end"])
        rec = self.get_day_record(logical_date, cfg)
        return str(rec.get("sleep", {}).get("elephant_note", "") or "")

    def mark_bath_notified(self, logical_date: str) -> None:
        self.update_day_record(
            logical_date,
            lambda r: r["sleep"].__setitem__("bath_notified", True),
        )

    def mark_wind_down_notified(self, logical_date: str) -> None:
        self.update_day_record(
            logical_date,
            lambda r: r["sleep"].__setitem__("wind_down_notified", True),
        )

    def mark_scan_notified(self, logical_date: str) -> None:
        self.update_day_record(
            logical_date,
            lambda r: r["sleep"].__setitem__("scan_notified", True),
        )

    def mark_bedtime_snooze_used(self, logical_date: str) -> None:
        self.update_day_record(
            logical_date,
            lambda r: r["sleep"].__setitem__("snooze_used", True),
        )

    def increment_dawn_intercept(self, logical_date: str) -> None:
        def _mut(rec: Dict[str, Any]) -> None:
            rec["sleep"]["dawn_wake_intercepts"] = int(rec["sleep"].get("dawn_wake_intercepts", 0)) + 1

        self.update_day_record(logical_date, _mut)

    def record_stretch_emergency_reset(
        self,
        now: Optional[datetime] = None,
        daily_limit: int = 3,
    ) -> int:
        """记录一次紧急整轮重置（不点亮勋章），返回今日剩余配额。"""
        cfg = self.load_config()
        now = now or datetime.now()
        logical_date = get_logical_date_str(now, cfg["sleep"]["curfew_end"])
        used_after = [0]

        def _mut(rec: Dict[str, Any]) -> None:
            st = rec.setdefault("stretch", {})
            cap = max(1, int(daily_limit))
            used = min(cap, int(st.get("emergency_resets_used", 0)) + 1)
            st["emergency_resets_used"] = used
            used_after[0] = used

        self.update_day_record(logical_date, _mut)
        return max(0, int(daily_limit) - used_after[0])

    def mark_nap_prompted(self, logical_date: str) -> None:
        def _mut(rec: Dict[str, Any]) -> None:
            rec.setdefault("nap", {})["prompted"] = True

        self.update_day_record(logical_date, _mut)

    def record_nap_result(
        self,
        completed: bool,
        duration_minutes: int = 0,
        skipped: bool = False,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """记录当日午休状态（完成 20 分钟小憩或跳过）。"""
        cfg = self.load_config()
        now = now or datetime.now()
        logical_date = get_logical_date_str(now, cfg["sleep"]["curfew_end"])

        def _mut(rec: Dict[str, Any]) -> None:
            nap = rec.setdefault(
                "nap",
                {
                    "prompted": True,
                    "completed": False,
                    "skipped": False,
                    "start_time": None,
                    "duration_minutes": 0,
                },
            )
            nap["prompted"] = True
            if completed:
                nap["completed"] = True
                nap["skipped"] = False
                nap["start_time"] = now.strftime("%H:%M:%S")
                nap["duration_minutes"] = max(1, int(duration_minutes))
            elif skipped and not nap.get("completed", False):
                nap["skipped"] = True

        return self.update_day_record(logical_date, _mut, cfg)

    def record_bedtime_lock(
        self,
        elephant_note: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """记录用户点击晚安锁屏的时间与寄存的明早大象任务，并判定是否在宽限期内准点离屏。
        elephant_note=None 表示保留当日已有派单不改动；传入字符串（含空串 ""）则按用户输入更新。
        """
        cfg = self.load_config()
        now = now or datetime.now()
        boundary_str = cfg["sleep"]["curfew_end"]
        logical_date = get_logical_date_str(now, boundary_str)
        target_str = cfg["sleep"]["target_bedtime"]
        grace_mins = int(cfg["sleep"].get("grace_minutes", 10))

        target_dt = datetime.combine(
            date.fromisoformat(logical_date),
            parse_hhmm(target_str, dt_time(22, 0)),
        )
        deadline_dt = target_dt + timedelta(minutes=grace_mins)
        is_pc_on_time = now <= deadline_dt

        def _mutate(rec: Dict[str, Any]) -> None:
            rec["sleep"]["target_bedtime"] = target_str
            rec["sleep"]["pc_lock_time"] = now.strftime("%H:%M:%S")
            rec["sleep"]["pc_on_time"] = is_pc_on_time
            if elephant_note is not None:
                rec["sleep"]["elephant_note"] = elephant_note.strip()
            if rec["sleep"].get("morning_checkin_tier") is None:
                rec["sleep"]["achieved"] = is_pc_on_time

        return self.update_day_record(logical_date, _mutate, cfg)

    def record_morning_sleep_checkin(self, sleep_date_str: str, tier: str) -> Dict[str, Any]:
        """次日 06:00 后确认昨晚真实闭眼入睡时间档位：
        tier: 'on_time' (22:00~22:15前) | 'slightly_late' (23:00前) | 'late' (23:00后)
        """
        def _mutate(rec: Dict[str, Any]) -> None:
            rec["sleep"]["morning_checkin_tier"] = tier
            rec["sleep"]["achieved"] = (tier == "on_time")

        return self.update_day_record(sleep_date_str, _mutate)

    def needs_morning_checkin(self, now: Optional[datetime] = None) -> Optional[Dict[str, str]]:
        """检查昨夜睡眠记录是否尚未完成晨起确认（兼兑现昨晚寄存的大象头等舱任务）。
        仅在 06:00 ~ 14:00 之间提示。返回 {"sleep_date": ..., "elephant_note": ...} 或 None。
        """
        cfg = self.load_config()
        now = now or datetime.now()
        curfew_end = parse_hhmm(cfg["sleep"]["curfew_end"], dt_time(6, 0))
        if not (curfew_end <= now.time() <= dt_time(14, 0)):
            return None

        yesterday_str = (now.date() - timedelta(days=1)).isoformat()
        root = self.habit_store.load()
        days = root.get("days", {})
        if yesterday_str not in days:
            return None
        y_sleep = days[yesterday_str].get("sleep", {})
        if y_sleep.get("morning_checkin_tier") is None:
            return {
                "sleep_date": yesterday_str,
                "elephant_note": str(y_sleep.get("elephant_note", "") or ""),
            }
        return None

    def record_stretch(
        self,
        completed: bool,
        routine_id: str,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """记录一轮久坐拉伸结果。"""
        cfg = self.load_config()
        now = now or datetime.now()
        logical_date = get_logical_date_str(now, cfg["sleep"]["curfew_end"])

        def _mutate(rec: Dict[str, Any]) -> None:
            rec["stretch"]["target_count"] = cfg["stretch"]["daily_target"]
            if completed:
                rec["stretch"]["completed_count"] = int(rec["stretch"].get("completed_count", 0)) + 1
                rec["stretch"].setdefault("sessions", []).append(
                    {
                        "time": now.strftime("%H:%M:%S"),
                        "routine_id": routine_id,
                    }
                )
            else:
                rec["stretch"]["rest_only_count"] = int(rec["stretch"].get("rest_only_count", 0)) + 1

        return self.update_day_record(logical_date, _mutate, cfg)

    def get_recent_summary(self, days_count: int = 7, now: Optional[datetime] = None) -> Dict[str, Any]:
        """获取最近 N 天（含今日）的睡眠与拉伸汇总，以及连续早睡天数。"""
        cfg = self.load_config()
        now = now or datetime.now()
        today_logical = date.fromisoformat(get_logical_date_str(now, cfg["sleep"]["curfew_end"]))
        root = self.habit_store.load()
        days_map = root.get("days", {})

        history: List[Dict[str, Any]] = []
        for offset in range(days_count - 1, -1, -1):
            d = today_logical - timedelta(days=offset)
            d_str = d.isoformat()
            rec = days_map.get(d_str)
            if isinstance(rec, dict):
                sleep_info = rec.get("sleep") if isinstance(rec.get("sleep"), dict) else {}
                stretch_info = rec.get("stretch") if isinstance(rec.get("stretch"), dict) else {}
                nap_info = rec.get("nap") if isinstance(rec.get("nap"), dict) else {}
                history.append(
                    {
                        "date": d_str,
                        "weekday": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][d.weekday()],
                        "is_today": offset == 0,
                        "sleep_achieved": sleep_info.get("achieved"),
                        "sleep_tier": sleep_info.get("morning_checkin_tier"),
                        "pc_lock_time": sleep_info.get("pc_lock_time"),
                        "elephant_note": sleep_info.get("elephant_note", ""),
                        "stretch_done": int(stretch_info.get("completed_count", 0)),
                        "stretch_target": int(stretch_info.get("target_count", cfg["stretch"]["daily_target"])),
                        "emergency_resets_used": int(stretch_info.get("emergency_resets_used", 0)),
                        "nap_completed": bool(nap_info.get("completed", False)),
                        "nap_duration_minutes": int(nap_info.get("duration_minutes", 0)),
                    }
                )
            else:
                history.append(
                    {
                        "date": d_str,
                        "weekday": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][d.weekday()],
                        "is_today": offset == 0,
                        "sleep_achieved": None,
                        "sleep_tier": None,
                        "pc_lock_time": None,
                        "elephant_note": "",
                        "stretch_done": 0,
                        "stretch_target": int(cfg["stretch"]["daily_target"]),
                        "emergency_resets_used": 0,
                        "nap_completed": False,
                        "nap_duration_minutes": 0,
                    }
                )

        sleep_streak = 0
        for offset in range(0, 60):
            d_str = (today_logical - timedelta(days=offset)).isoformat()
            rec = days_map.get(d_str)
            achieved = rec.get("sleep", {}).get("achieved") if rec else None
            if offset == 0 and achieved is None:
                continue
            if achieved is True:
                sleep_streak += 1
            else:
                break

        dual_achieved_days = sum(
            1
            for item in history
            if item["sleep_achieved"] is True and item["stretch_done"] >= item["stretch_target"]
        )

        nap_cfg = cfg.get("nap", {})
        today_rec_raw = days_map.get(today_logical.isoformat(), {})
        yest_rec_raw = days_map.get((today_logical - timedelta(days=1)).isoformat(), {})
        today_ai_plan = ""
        if isinstance(today_rec_raw, dict) and isinstance(today_rec_raw.get("sleep"), dict):
            today_ai_plan = str(today_rec_raw["sleep"].get("elephant_note", "") or "")
        yesterday_ai_plan = ""
        if isinstance(yest_rec_raw, dict) and isinstance(yest_rec_raw.get("sleep"), dict):
            yesterday_ai_plan = str(yest_rec_raw["sleep"].get("elephant_note", "") or "")

        return {
            "current_week": cfg.get("current_week", 1),
            "nap_enabled": bool(nap_cfg.get("enabled", True)),
            "nap_start_time": nap_cfg.get("start_time", "12:45"),
            "nap_window_end": nap_cfg.get("window_end", "13:55"),
            "nap_duration_minutes": int(nap_cfg.get("duration_minutes", 20)),
            "work_minutes": int(cfg["stretch"].get("work_minutes", 35)),
            "bp_morning_time": cfg["stretch"].get("bp_morning_time", "11:15"),
            "bp_relief_time": cfg["stretch"].get("bp_relief_time", "16:45"),
            "ai_prep_time": cfg["sleep"].get("ai_prep_time", "19:30"),
            "calm_time": cfg["sleep"].get("calm_time", "20:30"),
            "bath_time": cfg["sleep"].get("bath_time", "21:00"),
            "wind_down_time": cfg["sleep"].get("wind_down_time", "21:30"),
            "scan_time": cfg["sleep"].get("scan_time", "21:50"),
            "target_bedtime": cfg["sleep"]["target_bedtime"],
            "curfew_end": cfg["sleep"]["curfew_end"],
            "stretch_target": cfg["stretch"]["daily_target"],
            "today_ai_plan": today_ai_plan,
            "yesterday_ai_plan": yesterday_ai_plan,
            "sleep_streak": sleep_streak,
            "dual_achieved_days": dual_achieved_days,
            "history": history,
        }


# 默认全局仓储单例
repo = HabitRepository()
