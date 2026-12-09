"""语音定时备忘仓储（Timed Voice Memo Repository）。

设计目标：
1. 跨进程安全账本（voice_memos.json，独立于 habit_data.json，纳入 .gitignore 保护隐私）：
   - 支持 AI 对话通过 memo_cli.py 一步写入，或主人在 Work Health 面板手动增删；
   - Work Health 调度器每 5 秒检查一次到期备忘，热生效、免重启。
2. 严密触发状态机（单次 once + 每日重复 daily + N 分钟推迟 snooze）：
   - 原子消费 consume_due_memos(now) 立即写盘防 5 秒轮询连环播报；
   - 超过宽限窗（单次 >120m、每日 >90m）不补报扰民，单次自动归档 expired；
   - 完整支持跨午夜 daily 宽限窗（如 23:30 休眠至次日 00:10 唤醒仍补播）与跨午夜 snooze（不吞掉次日触发）；
   - 终态守卫：done/expired 归档记录严禁再被 snooze 复活成幽灵项。
"""

import json
import logging
import os
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from core.config import VOICE_MEMOS_FILE
from core.file_lock import atomic_write_json, cross_process_lock

VALID_REPEATS = ("once", "daily")
ONCE_GRACE_MINUTES = 120
DAILY_GRACE_MINUTES = 90
SNOOZE_GRACE_MINUTES = 120


def _default_memos_root() -> Dict[str, Any]:
    return {"schema_version": 1, "memos": []}


def _to_local_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone().replace(tzinfo=None)
    return dt


def _parse_iso(ts_str: Optional[str]) -> Optional[datetime]:
    """解析完整日期时间（必须含时分，拒绝仅日期串；若有 tzinfo 自动归一本机 naive）。"""
    if not ts_str or not isinstance(ts_str, str):
        return None
    raw = ts_str.strip()
    if not raw or (":" not in raw):
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    try:
        return _to_local_naive(datetime.fromisoformat(raw))
    except ValueError:
        return None


def _parse_hhmm_tuple(hhmm: str) -> Tuple[int, int]:
    parts = (hhmm or "").strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"时间格式必须为 HH:MM，收到: {hhmm!r}")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"时间超出范围 (00:00~23:59): {hhmm!r}")
    return h, m


def normalize_trigger_spec(
    repeat: str,
    trigger_at: str,
    start_date: str = "",
    now: Optional[datetime] = None,
) -> Tuple[str, str, str]:
    """校验并标准化 (repeat, trigger_at, start_date)。

    - repeat='once'：支持 'YYYY-MM-DD HH:MM'、ISO 字符串，或简写 'HH:MM'（未过则今天，已过则明天）。
    - repeat='daily'：trigger_at 为 'HH:MM'，start_date 可空或 'YYYY-MM-DD'。
    """
    rep = (repeat or "once").strip().lower()
    if rep not in VALID_REPEATS:
        raise ValueError(f"不支持的重复类型: {repeat!r}（仅支持 once / daily）")

    now_dt = _to_local_naive(now or datetime.now())
    raw = (trigger_at or "").strip()
    if not raw:
        raise ValueError("trigger_at 不能为空")

    if rep == "daily":
        h, m = _parse_hhmm_tuple(raw)
        norm_time = f"{h:02d}:{m:02d}"
        norm_start = ""
        sd = (start_date or "").strip()
        if sd:
            datetime.strptime(sd, "%Y-%m-%d")
            norm_start = sd
        return rep, norm_time, norm_start

    # repeat == "once"
    if len(raw) <= 5 and ":" in raw:
        h, m = _parse_hhmm_tuple(raw)
        cand = now_dt.replace(hour=h, minute=m, second=0, microsecond=0)
        if cand <= now_dt:
            cand = cand + timedelta(days=1)
        return rep, cand.strftime("%Y-%m-%d %H:%M"), ""

    dt = _parse_iso(raw)
    if dt is None:
        raise ValueError(f"无法解析单次时间: {trigger_at!r}（示例: '2026-12-08 20:30' 或 '20:30'）")
    return rep, dt.strftime("%Y-%m-%d %H:%M"), ""


class VoiceMemoRepository:
    """跨进程安全的语音定时备忘仓储。"""

    def __init__(self, filepath: str = VOICE_MEMOS_FILE):
        self.filepath = filepath

    def _read_unlocked(self) -> Dict[str, Any]:
        if not os.path.exists(self.filepath):
            return _default_memos_root()
        try:
            with open(self.filepath, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("memos"), list):
                return data
        except (OSError, json.JSONDecodeError):
            logging.error("加载 voice_memos.json 失败，回退空账本: %s", self.filepath, exc_info=True)
        return _default_memos_root()

    def _prune_unlocked(self, root: Dict[str, Any], max_archive: int = 100) -> None:
        memos = root.get("memos", [])
        if len(memos) <= max_archive + 20:
            return
        active = [
            m for m in memos
            if isinstance(m, dict) and m.get("status") not in ("done", "expired")
        ]
        archived = [
            m for m in memos
            if isinstance(m, dict) and m.get("status") in ("done", "expired")
        ]
        root["memos"] = archived[-max_archive:] + active

    def add_memo(
        self,
        title: str,
        trigger_at: str,
        speak_text: str = "",
        repeat: str = "once",
        start_date: str = "",
        chime: bool = True,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """新增一条语音定时备忘并返回完整记录。"""
        clean_title = (title or "").strip()
        if not clean_title:
            raise ValueError("备忘标题 title 不能为空")
        now_dt = _to_local_naive(now or datetime.now())
        rep, norm_trigger, norm_start = normalize_trigger_spec(
            repeat=repeat,
            trigger_at=trigger_at,
            start_date=start_date,
            now=now_dt,
        )
        clean_speak = (speak_text or "").strip() or f"定时备忘提醒：{clean_title}"
        memo_id = f"memo_{now_dt.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
        entry: Dict[str, Any] = {
            "id": memo_id,
            "title": clean_title,
            "speak_text": clean_speak,
            "repeat": rep,
            "trigger_at": norm_trigger,
            "start_date": norm_start,
            "chime": bool(chime),
            "enabled": True,
            "status": "pending",
            "snooze_until": None,
            "last_fired_date": None,
            "last_fired_at": None,
            "created_at": now_dt.isoformat(timespec="seconds"),
        }
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            root["memos"].append(entry)
            self._prune_unlocked(root)
            atomic_write_json(self.filepath, root)
        return dict(entry)

    def list_memos(self, include_archived: bool = False) -> List[Dict[str, Any]]:
        """列出备忘录（默认返回启用/待响/已响待确认的活跃项，按触发时间排序）。"""
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            memos = [dict(m) for m in root.get("memos", []) if isinstance(m, dict)]

        if not include_archived:
            memos = [m for m in memos if m.get("status") not in ("done", "expired")]

        def _sort_key(m: Dict[str, Any]) -> Tuple[int, str, str]:
            rep_rank = 0 if m.get("repeat") == "once" else 1
            return (rep_rank, str(m.get("start_date") or ""), str(m.get("trigger_at") or ""))

        memos.sort(key=_sort_key)
        return memos

    def get_active_count(self) -> int:
        """返回当前处于待触发/启用状态的语音备忘条数。"""
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            return sum(
                1
                for m in root.get("memos", [])
                if isinstance(m, dict)
                and m.get("enabled", True)
                and m.get("status") == "pending"
            )

    def consume_due_memos(self, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """原子检查并消费当前到点的语音备忘，返回本次应当立刻播报的列表。"""
        now_dt = _to_local_naive(now or datetime.now())
        today_str = now_dt.strftime("%Y-%m-%d")
        yesterday_str = (now_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        due: List[Dict[str, Any]] = []

        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            changed = False

            for m in root.get("memos", []):
                if not isinstance(m, dict) or not m.get("enabled", True):
                    continue
                status = m.get("status", "pending")
                if status in ("done", "expired"):
                    continue

                rep = m.get("repeat", "once")

                # 1. 优先处理「推迟 N 分钟（snooze_until）」到期重报
                snooze_str = m.get("snooze_until")
                if snooze_str:
                    snooze_dt = _parse_iso(snooze_str)
                    if snooze_dt is None:
                        m["snooze_until"] = None
                        changed = True
                    elif now_dt >= snooze_dt:
                        m["snooze_until"] = None
                        if (now_dt - snooze_dt) <= timedelta(minutes=SNOOZE_GRACE_MINUTES):
                            m["last_fired_at"] = now_dt.isoformat(timespec="seconds")
                            if rep == "once":
                                m["status"] = "fired"
                            else:
                                # 跨午夜 snooze 保护：仅当当前时间已达/超过今日常规触发点时才写 today_str，
                                # 若昨晚 23:55 推迟至次日 00:05 响铃，绝不覆盖 today_str 吞掉今晚 23:55！
                                try:
                                    dh, dm = _parse_hhmm_tuple(str(m.get("trigger_at") or ""))
                                    today_trig = now_dt.replace(hour=dh, minute=dm, second=0, microsecond=0)
                                    if now_dt >= today_trig:
                                        m["last_fired_date"] = today_str
                                    else:
                                        m["last_fired_date"] = yesterday_str
                                except ValueError:
                                    m["last_fired_date"] = today_str
                            due.append(dict(m))
                        else:
                            if rep == "once":
                                m["status"] = "expired"
                        changed = True
                    continue

                if rep == "once":
                    if status != "pending":
                        continue
                    trig_dt = _parse_iso(m.get("trigger_at"))
                    if trig_dt is None:
                        continue
                    if now_dt >= trig_dt:
                        if (now_dt - trig_dt) <= timedelta(minutes=ONCE_GRACE_MINUTES):
                            m["status"] = "fired"
                            m["last_fired_at"] = now_dt.isoformat(timespec="seconds")
                            due.append(dict(m))
                        else:
                            m["status"] = "expired"
                        changed = True

                elif rep == "daily":
                    if status != "pending":
                        continue
                    start_date = str(m.get("start_date") or "").strip()
                    try:
                        h, mm = _parse_hhmm_tuple(str(m.get("trigger_at") or ""))
                    except ValueError:
                        continue

                    today_trig = now_dt.replace(hour=h, minute=mm, second=0, microsecond=0)
                    yest_trig = today_trig - timedelta(days=1)
                    grace = timedelta(minutes=DAILY_GRACE_MINUTES)

                    # 先检查今日窗口，再兼容昨日跨午夜宽限窗（如 23:30 休眠至次日 00:10 唤醒）
                    if (
                        (not start_date or today_str >= start_date)
                        and m.get("last_fired_date") != today_str
                        and today_trig <= now_dt <= (today_trig + grace)
                    ):
                        m["last_fired_date"] = today_str
                        m["last_fired_at"] = now_dt.isoformat(timespec="seconds")
                        due.append(dict(m))
                        changed = True
                    elif (
                        (not start_date or yesterday_str >= start_date)
                        and m.get("last_fired_date") not in (yesterday_str, today_str)
                        and yest_trig <= now_dt <= (yest_trig + grace)
                    ):
                        m["last_fired_date"] = yesterday_str
                        m["last_fired_at"] = now_dt.isoformat(timespec="seconds")
                        due.append(dict(m))
                        changed = True

            if changed:
                self._prune_unlocked(root)
                atomic_write_json(self.filepath, root)

        return due

    def snooze_memo(
        self,
        memo_id: str,
        minutes: int = 10,
        now: Optional[datetime] = None,
        expected_created_at: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """将活跃/刚响过的备忘推迟 N 分钟后再响一次；已归档（done/expired）或代际不匹配拒绝推迟。"""
        now_dt = _to_local_naive(now or datetime.now())
        mins = max(1, min(240, int(minutes)))
        target = (now_dt + timedelta(minutes=mins)).isoformat(timespec="seconds")
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            for m in root.get("memos", []):
                if isinstance(m, dict) and m.get("id") == memo_id:
                    if expected_created_at and m.get("created_at") != expected_created_at:
                        return None
                    if m.get("status") in ("done", "expired"):
                        return None
                    m["snooze_until"] = target
                    m["enabled"] = True
                    if m.get("status") == "fired":
                        m["status"] = "pending"
                    atomic_write_json(self.filepath, root)
                    return dict(m)
        return None

    def mark_done(
        self,
        memo_id: str,
        now: Optional[datetime] = None,
        expected_created_at: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """确认完成：单次备忘归档 done；每日重复备忘清除推迟并标记对应日期已响（明日照常）。"""
        now_dt = _to_local_naive(now or datetime.now())
        today_str = now_dt.strftime("%Y-%m-%d")
        yesterday_str = (now_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            for m in root.get("memos", []):
                if isinstance(m, dict) and m.get("id") == memo_id:
                    if expected_created_at and m.get("created_at") != expected_created_at:
                        return None
                    m["snooze_until"] = None
                    if m.get("repeat") == "daily":
                        try:
                            dh, dm = _parse_hhmm_tuple(str(m.get("trigger_at") or ""))
                            today_trig = now_dt.replace(hour=dh, minute=dm, second=0, microsecond=0)
                            if now_dt >= today_trig:
                                m["last_fired_date"] = today_str
                            elif m.get("last_fired_date") is None:
                                m["last_fired_date"] = yesterday_str
                        except ValueError:
                            m["last_fired_date"] = today_str
                        m["status"] = "pending"
                    else:
                        m["status"] = "done"
                    atomic_write_json(self.filepath, root)
                    return dict(m)
        return None

    def delete_memo(self, memo_id: str) -> bool:
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            before = len(root.get("memos", []))
            root["memos"] = [
                m for m in root.get("memos", [])
                if not (isinstance(m, dict) and m.get("id") == memo_id)
            ]
            if len(root["memos"]) != before:
                atomic_write_json(self.filepath, root)
                return True
        return False

    @staticmethod
    def _effective_trigger_dt(memo: Dict[str, Any]) -> Optional[datetime]:
        """返回备忘当前生效的下次触发时刻（优先 snooze_until，否则 trigger_at）。"""
        snooze_dt = _parse_iso(memo.get("snooze_until"))
        if snooze_dt is not None:
            return snooze_dt
        return _parse_iso(memo.get("trigger_at"))

    def _is_singleton_active(
        self, memo: Dict[str, Any], now_dt: datetime
    ) -> Optional[datetime]:
        if not isinstance(memo, dict):
            return None
        if not memo.get("enabled", True) or memo.get("status") != "pending":
            return None
        eff_dt = self._effective_trigger_dt(memo)
        if eff_dt is None or eff_dt <= now_dt:
            return None
        return eff_dt

    def arm_singleton_memo(
        self,
        memo_id: str,
        title: str,
        minutes: int = 10,
        speak_text: str = "",
        skip_if_active: bool = True,
        now: Optional[datetime] = None,
    ) -> Tuple[Dict[str, Any], bool]:
        """总台级全局单例倒计时闹钟（如 🐘 驯象人 10 分钟总沙漏）。

        返回 (entry, newly_armed)：
        - 若同 memo_id 已处于活跃 pending/未到期（含 snooze 中）且 skip_if_active=True，
          则复用已有倒计时绝不重复叠加或无限续杯；
        - 否则（不存在、已到期/已归档或显式强制重置）原子写入全新单次提醒。
        """
        clean_id = (memo_id or "").strip()
        clean_title = (title or "").strip()
        if not clean_id or not clean_title:
            raise ValueError("memo_id 和 title 不能为空")
        now_dt = _to_local_naive(now or datetime.now())
        mins = max(1, min(60, int(minutes)))
        extra = 1 if now_dt.second >= 30 else 0
        target_dt = now_dt + timedelta(minutes=mins + extra)
        target_str = target_dt.strftime("%Y-%m-%d %H:%M")
        clean_speak = (speak_text or "").strip() or f"定时备忘提醒：{clean_title}"

        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            memos = root.get("memos", [])
            existing_idx = None
            for idx, m in enumerate(memos):
                if isinstance(m, dict) and m.get("id") == clean_id:
                    existing_idx = idx
                    break

            if existing_idx is not None and skip_if_active:
                ex = memos[existing_idx]
                eff_dt = self._is_singleton_active(ex, now_dt)
                if eff_dt is not None:
                    res = dict(ex)
                    res["effective_trigger_at"] = eff_dt.strftime("%Y-%m-%d %H:%M")
                    return res, False

            entry: Dict[str, Any] = {
                "id": clean_id,
                "title": clean_title,
                "speak_text": clean_speak,
                "repeat": "once",
                "trigger_at": target_str,
                "start_date": "",
                "chime": True,
                "enabled": True,
                "status": "pending",
                "snooze_until": None,
                "last_fired_date": None,
                "last_fired_at": None,
                "created_at": now_dt.isoformat(timespec="seconds"),
            }
            if existing_idx is not None:
                memos[existing_idx] = entry
            else:
                memos.append(entry)
            self._prune_unlocked(root)
            atomic_write_json(self.filepath, root)
            res = dict(entry)
            res["effective_trigger_at"] = target_str
            return res, True

    def get_memo(self, memo_id: str) -> Optional[Dict[str, Any]]:
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            for m in root.get("memos", []):
                if isinstance(m, dict) and m.get("id") == memo_id:
                    return dict(m)
        return None

    def get_active_singleton_memo(
        self, memo_id: str, now: Optional[datetime] = None
    ) -> Optional[Dict[str, Any]]:
        """查询指定全局单例备忘是否仍处于活跃未到期状态（兼容 snooze_until）。"""
        now_dt = _to_local_naive(now or datetime.now())
        m = self.get_memo(memo_id)
        if m is None:
            return None
        eff_dt = self._is_singleton_active(m, now_dt)
        if eff_dt is None:
            return None
        m["effective_trigger_at"] = eff_dt.strftime("%Y-%m-%d %H:%M")
        return m
