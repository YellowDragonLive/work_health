"""双轨生理节律调度引擎：09:00 单轨 15m→10m→25m 降压节拍 × 四阶驯象睡眠守护机。

全天护血管与 AI 协同生理时间轴：
- 06:00 后 (MORNING_CHECKIN): 黎明解禁，校准昨夜脱屏上床时间。
- 09:00 起 (单轨三段节律)   : 15m 工作（第 14m 提前 60s 预告）➔ 10m 降压语音带练 ➔ 25m 完全离屏自由活动
                              （25m 结束时柔和播报收件箱待批阅数量，彻底零冲突）。
- 12:45~13:55 (NAP_PROMPT)  : 午后黄金 20 分钟 Power Nap 柔和邀请 + 午间随餐 Q10/牛磺酸提醒。
- 20:30 (SLEEP_CALM)        : 服用 1 粒茶氨酸，启动「新奇盲盒宵禁」，备好明早装备。
- 21:00 (SLEEP_BATH)        : 温水洗浴/泡脚 + 自动开启低音量 Delta 颂钵声学锚点。
- 21:30 (SLEEP_WIND_DOWN)   : 服用甘氨酸镁 1~2 粒，手机移出卧室，暖灯翻纸质书。
- 22:00 (SLEEP_BEDTIME)     : 迎合天然困意洪峰一键锁屏去冥想；22:30~03:00 宵禁劝睡；03:00~06:00 黎明防早醒禁区。
"""

import logging
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, time as dt_time, timedelta
from typing import Any, Callable, Dict, Optional, Tuple

from core.eeg_bridge import (
    EegSentinelListener,
    get_recent_eeg_retrospective,
    notify_eeg_sentinel,
    send_jitai_ack_break_async,
)
from core.job_store import AgentJobRepository
from core.memo_store import VoiceMemoRepository
from core.runtime import get_idle_seconds, is_workstation_locked
from core.store import HabitRepository, get_logical_date_str, parse_hhmm
from core.stretches import (
    BP_RELIEF_ROUTINE_IDS,
    COOLING_FIREFIGHT_ROUTINE,
    get_bp_relief_routine,
    get_routine_by_index,
)
from engine.away_tracker import AwayAndSuspendTracker


def is_time_in_window(current: dt_time, start: dt_time, end: dt_time) -> bool:
    """判断时间点 current 是否落在 [start, end) 区间内（原生支持跨午夜区间如 22:30 ~ 06:00）。"""
    if start <= end:
        return start <= current < end
    return current >= start or current < end


class HealthScheduler:
    """统一管理日间单轨降压节律与夜间四阶驯象睡眠防线的核心调度器。"""

    def __init__(
        self,
        repository: HabitRepository,
        ui_dispatcher: Callable[[str, Dict[str, Any]], None],
        test_mode: bool = False,
        clock_fn: Callable[[], datetime] = datetime.now,
        idle_fn: Callable[[], float] = get_idle_seconds,
        locked_fn: Callable[[], bool] = is_workstation_locked,
        eeg_listener: Optional[EegSentinelListener] = None,
        mono_fn: Callable[[], float] = time.monotonic,
        job_repository: Optional[AgentJobRepository] = None,
        memo_repository: Optional[VoiceMemoRepository] = None,
        power_launcher: Optional[Callable[[str, int, float], bool]] = None,
    ):
        self.repo = repository
        hab_dir = os.path.dirname(os.path.abspath(repository.habit_store.filepath))
        if job_repository is not None:
            self.job_repo = job_repository
        else:
            # 自动与 HabitRepository 所在目录保持同源隔离（正式运行为根目录 agent_jobs.json，单测自动隔离在 tmp_path）
            self.job_repo = AgentJobRepository(filepath=os.path.join(hab_dir, "agent_jobs.json"))
        if memo_repository is not None:
            self.memo_repo = memo_repository
        else:
            self.memo_repo = VoiceMemoRepository(filepath=os.path.join(hab_dir, "voice_memos.json"))
        self.power_launcher = power_launcher or self._launch_safe_power_off
        self.ui_dispatcher = ui_dispatcher
        self.test_mode = test_mode
        self.clock_fn = clock_fn
        self.idle_fn = idle_fn
        self.locked_fn = locked_fn
        self.mono_fn = mono_fn

        self._lock = threading.RLock()
        self.running = True
        self.manual_paused = False
        self.active_modal: Optional[str] = None  # None | "STRETCH" | "NAP" | "BEDTIME" | "MORNING"
        self._modal_epoch: int = 0
        self._active_is_firefight: bool = False

        self.cfg = self.repo.load_config()
        self._apply_config_durations()

        eeg_cfg = self.cfg.get("eeg", {})
        if eeg_listener is not None:
            self.eeg_listener = eeg_listener
        else:
            self.eeg_listener = EegSentinelListener(
                host=str(eeg_cfg.get("udp_host", "127.0.0.1")),
                port=int(eeg_cfg.get("udp_port", 9199)),
                enabled=bool(eeg_cfg.get("enabled", True)),
            )

        self.work_remaining_sec: float = float(self.work_total_sec)
        self._last_tick_ts: float = self.mono_fn()
        self._away_tracker = AwayAndSuspendTracker()
        self._flow_deferred_sec: float = 0.0
        self._pause_wait_sec: float = 0.0
        self._eeg_firefight_cooldown_until: float = 0.0

        self._sleep_suppress_until: Optional[datetime] = None
        self._nap_snooze_until: Optional[datetime] = None
        self._free_rest_until: Optional[datetime] = None
        self._pre_alert_sent_for_cycle: bool = False
        self._morning_prompted_for_date: Optional[str] = None
        self._last_job_poll_mono: float = -999.0
        self._last_memo_poll_mono: float = -999.0
        self._cached_job_counts: Dict[str, int] = {"running": 0, "pending": 0}
        self._cached_jobs_sig: Optional[Tuple[int, int]] = None
        self._cached_memos_active: int = 0
        self._cached_memos_sig: Optional[Tuple[int, int]] = None

        today_str = get_logical_date_str(self.clock_fn(), self.cfg["sleep"]["curfew_end"])
        today_rec = self.repo.get_day_record(today_str, self.cfg)
        self._routine_cursor: int = int(today_rec["stretch"].get("completed_count", 0))
        sessions_done = today_rec["stretch"].get("sessions", [])
        self._bp_relief_cursor: int = sum(
            1
            for s in (sessions_done if isinstance(sessions_done, list) else [])
            if isinstance(s, dict) and s.get("routine_id") in BP_RELIEF_ROUTINE_IDS
        )

    def _apply_config_durations(self) -> None:
        if self.test_mode:
            self.work_start_time_str = "00:00"
            self.work_total_sec = 45
            self.stretch_duration_sec = 30
            self.firefight_duration_sec = 30
            self.free_rest_duration_sec = 15
            self.stretch_snooze_sec = 20
            self.stretch_quick_snooze_sec = 10
            self.idle_reset_sec = 120
            self.pre_alert_sec = 10
            self.nap_duration_sec = 20
        else:
            stretch_cfg = self.cfg.get("stretch", {})
            nap_cfg = self.cfg.get("nap", {})

            def _safe_int(mapping: dict, key: str, default: int, lo: int) -> int:
                try:
                    val = int(mapping.get(key, default))
                except (TypeError, ValueError):
                    val = default
                return max(lo, val)

            self.work_start_time_str = str(stretch_cfg.get("work_start_time", "09:00") or "09:00")
            self.work_total_sec = _safe_int(stretch_cfg, "work_minutes", 15, 1) * 60
            self.stretch_duration_sec = _safe_int(stretch_cfg, "stretch_seconds", 600, 15)
            self.firefight_duration_sec = 180
            self.free_rest_duration_sec = _safe_int(stretch_cfg, "free_rest_minutes", 25, 0) * 60
            self.stretch_snooze_sec = _safe_int(stretch_cfg, "snooze_minutes", 2, 1) * 60
            self.stretch_quick_snooze_sec = _safe_int(stretch_cfg, "quick_snooze_seconds", 60, 15)
            self.idle_reset_sec = _safe_int(stretch_cfg, "idle_pause_seconds", 900, 60)
            self.pre_alert_sec = _safe_int(stretch_cfg, "pre_alert_seconds", 60, 0)
            self.nap_duration_sec = _safe_int(nap_cfg, "duration_minutes", 20, 1) * 60

    def reload_config(self) -> None:
        with self._lock:
            self.cfg = self.repo.load_config()
            self._apply_config_durations()
            self.eeg_listener.set_enabled(bool(self.cfg.get("eeg", {}).get("enabled", True)))
            if self.work_remaining_sec > self.work_total_sec:
                self.work_remaining_sec = float(self.work_total_sec)

    def get_status_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            now = self.clock_fn()
            sleep_cfg = self.cfg["sleep"]
            logical_date = get_logical_date_str(now, sleep_cfg["curfew_end"])
            day_rec = self.repo.get_day_record(logical_date, self.cfg)
            done_cnt = int(day_rec["stretch"].get("completed_count", 0))
            target_cnt = int(day_rec["stretch"].get("target_count", self.cfg["stretch"]["daily_target"]))
            nap_info = day_rec.get("nap", {})
            job_counts = self._get_job_counts_cached_locked(now=now)
            free_rem = 0
            if self._free_rest_until is not None:
                free_rem = max(0, int((self._free_rest_until - now).total_seconds()))
            if self.active_modal == "STRETCH":
                phase = "stretch"
            elif free_rem > 0:
                phase = "free_rest"
            elif self._is_before_work_start_locked(now):
                phase = "pre_work"
            else:
                phase = "work"
            return {
                "phase": phase,
                "manual_paused": self.manual_paused,
                "active_modal": self.active_modal,
                "work_remaining_sec": max(0, int(self.work_remaining_sec)),
                "work_total_sec": int(self.work_total_sec),
                "free_rest_remaining_sec": free_rem,
                "free_rest_total_sec": int(self.free_rest_duration_sec),
                "work_start_time": self.work_start_time_str,
                "stretch_done": done_cnt,
                "stretch_target": target_cnt,
                "emergency_resets_used": int(day_rec["stretch"].get("emergency_resets_used", 0)),
                "nap_completed": bool(nap_info.get("completed", False)),
                "nap_duration_minutes": int(nap_info.get("duration_minutes", 0)),
                "jobs_running": int(job_counts.get("running", 0)),
                "jobs_pending": int(job_counts.get("pending", 0)),
                "memos_active": self._get_memo_count_cached_locked(),
                "target_bedtime": sleep_cfg["target_bedtime"],
                "curfew_end": sleep_cfg["curfew_end"],
                "eeg": self.eeg_listener.get_live_status(),
            }

    def run_forever(self) -> None:
        logging.info("HealthScheduler 双轨守护线程已启动 (test_mode=%s)", self.test_mode)
        self._last_tick_ts = self.mono_fn()
        while True:
            with self._lock:
                if not self.running:
                    break
            now_mono = self.mono_fn()
            raw_dt = max(0.0, now_mono - self._last_tick_ts)
            dt_sec = min(5.0, raw_dt)
            self._last_tick_ts = now_mono

            try:
                self.tick(dt_sec, raw_mono_gap=raw_dt)
            except Exception:
                logging.error("调度器 tick 执行异常", exc_info=True)

            time.sleep(1.0)

    def stop(self) -> None:
        with self._lock:
            self.running = False
            self.eeg_listener.close()

    def _enter_modal_locked(self, modal_name: str) -> int:
        self._modal_epoch += 1
        self.active_modal = modal_name
        return self._modal_epoch

    def is_modal_epoch_current(self, modal_name: str, epoch: Optional[int]) -> bool:
        """供主线程开窗前复核：防止 200ms 队列空窗期被提前推迟后仍弹出过期全屏窗。"""
        with self._lock:
            if epoch is None:
                return self.active_modal == modal_name
            return self.active_modal == modal_name and self._modal_epoch == epoch

    def _reset_cycle_state_locked(
        self,
        *,
        work_remaining_sec: Optional[float] = None,
        pre_alert_sent: bool = False,
        clear_free_rest: bool = True,
        release_modal: bool = False,
    ) -> None:
        """统一重置单轮工作/拉伸状态（收拢原 6 处重复重置块，杜绝漏清标志位）。"""
        self._flow_deferred_sec = 0.0
        self._pause_wait_sec = 0.0
        self._pre_alert_sent_for_cycle = pre_alert_sent
        self._active_is_firefight = False
        if clear_free_rest:
            self._free_rest_until = None
        self._away_tracker.clear()
        if work_remaining_sec is not None:
            self.work_remaining_sec = float(work_remaining_sec)
        if release_modal:
            self.active_modal = None

    def abort_active_modal(self, expected_modal: Optional[str] = None, epoch: Optional[int] = None) -> None:
        """主线程窗口实例化或 show() 失败时的安全释放兜底，彻底杜绝 active_modal 永久锁死。"""
        with self._lock:
            if expected_modal is not None and self.active_modal != expected_modal:
                return
            if epoch is not None and self._modal_epoch != epoch:
                return
            self._active_is_firefight = False
            self._away_tracker.clear()
            self.active_modal = None
            logging.warning("已异常回收模态锁: expected=%s", expected_modal)

    def set_manual_pause(self, paused: bool) -> None:
        with self._lock:
            self.manual_paused = paused
            logging.info("手动暂停状态切换为: %s", paused)

    def _reset_work_cycle_for_away_locked(self, reason: str, away_sec: float, mark_logged: bool = True) -> None:
        """因长时间离席或系统休眠挂起，满血重新计算一整轮久坐周期。"""
        need_log = (not self._away_tracker.away_reset_logged) or (self.work_remaining_sec < float(self.work_total_sec))
        self.work_remaining_sec = float(self.work_total_sec)
        self._flow_deferred_sec = 0.0
        self._pause_wait_sec = 0.0
        self._pre_alert_sent_for_cycle = False
        if mark_logged:
            self._away_tracker.away_reset_logged = True
        if need_log:
            logging.info(
                "%s (离席/挂起 %.0fs >= %ds)，已重新开始满血 %.0f 分钟久坐计时",
                reason,
                away_sec,
                self.idle_reset_sec,
                self.work_total_sec / 60.0,
            )

    def tick(self, elapsed_sec: float, raw_mono_gap: Optional[float] = None) -> None:
        """核心单步状态推进函数（支持系统休眠/现代待机墙钟断层检测与抗鼠标微抖离席累积）。"""
        with self._lock:
            # 始终在进锁顶部排空 UDP 队列，避免阅读/锁屏/弹窗期间积压旧包或误报假离线
            self.eeg_listener.poll()

            now = self.clock_fn()
            locked = self.locked_fn()
            idle_sec = self.idle_fn()

            # 0.0 全局守夜人多窗口电源栅栏轮询（锁屏/夜间睡眠期间也必须正常运转！全屏模态期如午休则暂缓）
            mono_now_poll = self.mono_fn()
            if (mono_now_poll - self._last_job_poll_mono) >= 5.0 and self.active_modal is None:
                self._last_job_poll_mono = mono_now_poll
                self._poll_nightwatch_power_barrier_locked(now, locked, idle_sec)

            # 0.1 语音定时备忘轮询（每 5s 检查一次，即使锁屏/离键也能准点出声播报；全屏模态期间暂缓防打断语音）
            memo_dispatched = False
            if (mono_now_poll - self._last_memo_poll_mono) >= 5.0 and self.active_modal is None:
                self._last_memo_poll_mono = mono_now_poll
                memo_dispatched = self._poll_voice_memos_locked(now)

            # 0.2 使用 try/finally 保证 25m 自由活动到期提醒在休眠断层清理及全屏模态判定之后收尾：
            # - 若本 tick 触发了全屏模态，active_modal 已非 None，自动让路绝不叠窗掐麦；
            # - 若本 tick 已播报备忘/午休浮窗语音，则暂延至下 1s tick 再播 FREE_REST_DONE，杜绝同 tick 掐麦。
            toast_voiced_this_tick = memo_dispatched
            try:
                if self._tick_body_locked(elapsed_sec, raw_mono_gap, now, locked, idle_sec):
                    toast_voiced_this_tick = True
            finally:
                if self.active_modal is None:
                    self._maybe_dispatch_free_rest_done_locked(now, defer_voice=toast_voiced_this_tick)

    def _poll_nightwatch_power_barrier_locked(self, now: datetime, locked: bool, idle_sec: float) -> None:
        if not os.path.exists(self.job_repo.filepath):
            return
        try:
            power_ready = self.job_repo.consume_ready_power_action(now=now)
        except Exception:
            logging.error("轮询守夜人电源栅栏异常", exc_info=True)
            return
        if power_ready is None:
            return
        mode = str(power_ready["mode"])
        jobs_done = power_ready.get("jobs", [])
        if locked:
            # 锁屏态：90s 缓冲 + idle_guard=85s（确保刚 Win+L 锁屏即交卷也能稳定放行）
            logging.info("全部守夜人工单已交卷且系统已锁屏，启动统一安全电源收尾: mode=%s, jobs=%d", mode, len(jobs_done))
            self.power_launcher(mode, 90, 85.0)
        elif idle_sec >= 90.0:
            # 离席无人态：90s 缓冲 + 默认 120s 键鼠保护（90+90=180s >= 120s）
            logging.info("全部守夜人工单已交卷且无人离席，启动统一安全电源收尾: mode=%s, jobs=%d", mode, len(jobs_done))
            self.power_launcher(mode, 90, 120.0)
        else:
            # 主人正在电脑前 -> 弹出 60s 可视化倒计时取消条，绝不突袭黑屏
            self.ui_dispatcher(
                "NIGHTWATCH_POWER_PROMPT",
                {"mode": mode, "countdown_sec": 60, "jobs": jobs_done},
            )

    def _poll_voice_memos_locked(self, now: datetime) -> bool:
        if not os.path.exists(self.memo_repo.filepath):
            return False
        try:
            due_memos = self.memo_repo.consume_due_memos(now=now)
        except Exception:
            logging.error("轮询语音定时备忘异常", exc_info=True)
            return False
        if not due_memos:
            return False
        self._cached_memos_sig = None
        self.ui_dispatcher("VOICE_MEMO_ALERT", {"memos": due_memos})
        return True

    def _maybe_dispatch_free_rest_done_locked(self, now: datetime, defer_voice: bool = False) -> bool:
        """单轨 25 分钟自由离屏活动到期检测（已过休眠清理与模态让路，绝不叠窗掐麦）。"""
        if self._free_rest_until is None or now < self._free_rest_until:
            return False
        if defer_voice:
            return False
        expired_overdue_sec = (now - self._free_rest_until).total_seconds()
        self._reset_cycle_state_locked(
            work_remaining_sec=float(self.work_total_sec),
            pre_alert_sent=False,
            clear_free_rest=True,
        )
        # 隔夜或休眠跨越超 1 个整周期（> 50m）的陈旧自由期静默重置，绝不弹出昨日过期提醒
        stale_cutoff = max(1800.0, float(self.free_rest_duration_sec + self.work_total_sec))
        if expired_overdue_sec > stale_cutoff:
            return False
        if self._is_before_work_start_locked(now) or self._is_in_evening_or_night_locked(now):
            return False
        pending_cnt = 0
        running_cnt = 0
        top_titles = []
        if os.path.exists(self.job_repo.filepath):
            try:
                grouped = self.job_repo.list_jobs(now=now)
                pend = grouped.get("pending", [])
                pending_cnt = len(pend)
                running_cnt = len(grouped.get("running", []))
                top_titles = [f"[{j.get('project', '')}] {j.get('title', '')}" for j in pend[:3]]
            except Exception:
                logging.debug("自由活动结束查询收件箱异常", exc_info=True)
        self.ui_dispatcher(
            "FREE_REST_DONE",
            {
                "work_minutes": max(1, int(round(self.work_total_sec / 60.0))),
                "free_rest_minutes": max(1, int(round(self.free_rest_duration_sec / 60.0))),
                "pending_count": pending_cnt,
                "running_count": running_cnt,
                "top_titles": top_titles,
            },
        )
        return True

    def _tick_body_locked(
        self,
        elapsed_sec: float,
        raw_mono_gap: Optional[float],
        now: datetime,
        locked: bool,
        idle_sec: float,
    ) -> bool:
        """tick 主体推进（返回本 tick 是否已派发语音浮窗，供 finally 中 FREE_REST_DONE 错峰让路）。"""
        voiced_toast = False

        # 0. 系统睡眠/现代待机（Modern Standby / S3）挂起断层检测
        suspend_out = self._away_tracker.check_suspend(
            now=now,
            elapsed_sec=elapsed_sec,
            raw_mono_gap=raw_mono_gap,
            locked=locked,
            idle_sec=idle_sec,
            idle_reset_sec=float(self.idle_reset_sec),
        )
        skip_work_tick = suspend_out.skip_work_tick
        if suspend_out.reset_reason:
            self._reset_work_cycle_for_away_locked(
                suspend_out.reset_reason,
                suspend_out.away_sec,
                mark_logged=suspend_out.should_return,
            )
        if suspend_out.should_return:
            return False

        # 处于拉伸/午休等主动全屏模态期间，不后台累加离席时钟
        if self.active_modal is not None:
            return False

        # 1. 锁屏/长离席累计 & 6 秒抗鼠标微抖复工观察期
        away_out = self._away_tracker.check_away_or_return(
            elapsed_sec=elapsed_sec,
            locked=locked,
            idle_sec=idle_sec,
            idle_reset_sec=float(self.idle_reset_sec),
        )
        if away_out.reset_reason:
            self._reset_work_cycle_for_away_locked(away_out.reset_reason, away_out.away_sec)
        if away_out.should_return:
            return False
        if away_out.skip_work_tick:
            skip_work_tick = True

        sleep_cfg = self.cfg["sleep"]
        cur_time = now.time()
        calm_t = parse_hhmm(sleep_cfg.get("calm_time", "20:30"), dt_time(20, 30))
        bath_t = parse_hhmm(sleep_cfg.get("bath_time", "21:00"), dt_time(21, 0))
        wind_down_t = parse_hhmm(sleep_cfg.get("wind_down_time", "21:30"), dt_time(21, 30))
        scan_t = parse_hhmm(sleep_cfg.get("scan_time", "21:50"), dt_time(21, 50))
        bedtime_t = parse_hhmm(sleep_cfg.get("target_bedtime", "22:00"), dt_time(22, 0))
        curfew_start_t = parse_hhmm(sleep_cfg.get("curfew_start", "22:30"), dt_time(22, 30))
        dawn_start_t = parse_hhmm(sleep_cfg.get("dawn_guard_start", "03:00"), dt_time(3, 0))
        curfew_end_t = parse_hhmm(sleep_cfg.get("curfew_end", "06:00"), dt_time(6, 0))

        logical_date = get_logical_date_str(now, sleep_cfg["curfew_end"])
        day_rec = self.repo.get_day_record(logical_date, self.cfg)

        # 2. 06:00 解禁后的晨起真实睡眠确认
        pending_info = self.repo.needs_morning_checkin(now)
        if pending_info and self._morning_prompted_for_date != pending_info["sleep_date"]:
            self._morning_prompted_for_date = pending_info["sleep_date"]
            epoch = self._enter_modal_locked("MORNING")
            self.ui_dispatcher(
                "MORNING_CHECKIN",
                {
                    "modal_epoch": epoch,
                    "sleep_date": pending_info["sleep_date"],
                    "elephant_note": pending_info["elephant_note"],
                    "target_bedtime": sleep_cfg["target_bedtime"],
                },
            )
            return False

        # 2.5 午后黄金小憩护航窗（12:45 ~ 13:55，柔和浮窗邀请 20 分钟 Power Nap）
        nap_cfg = self.cfg.get("nap", {})
        if bool(nap_cfg.get("enabled", True)):
            nap_start_t = parse_hhmm(nap_cfg.get("start_time", "12:45"), dt_time(12, 45))
            nap_end_t = parse_hhmm(nap_cfg.get("window_end", "13:55"), dt_time(13, 55))
            nap_rec = day_rec.get("nap", {})
            in_nap_window = is_time_in_window(cur_time, nap_start_t, nap_end_t)
            nap_snoozed = (self._nap_snooze_until is not None) and (now < self._nap_snooze_until)
            if (
                in_nap_window
                and not nap_rec.get("completed", False)
                and not nap_rec.get("skipped", False)
                and (not nap_rec.get("prompted", False) or (self._nap_snooze_until is not None and not nap_snoozed))
            ):
                self._nap_snooze_until = None
                self.repo.mark_nap_prompted(logical_date)
                voiced_toast = True
                self.ui_dispatcher(
                    "NAP_PROMPT",
                    {
                        "start_time": nap_cfg.get("start_time", "12:45"),
                        "window_end": nap_cfg.get("window_end", "13:55"),
                        "duration_minutes": int(nap_cfg.get("duration_minutes", 20)),
                        "snooze_minutes": int(nap_cfg.get("snooze_minutes", 15)),
                    },
                )

        # 3. 夜间脱屏着陆与防早醒防线
        in_dawn_guard = is_time_in_window(cur_time, dawn_start_t, curfew_end_t)
        in_night_curfew = is_time_in_window(cur_time, curfew_start_t, dawn_start_t)
        in_bedtime = is_time_in_window(cur_time, bedtime_t, curfew_start_t)
        in_scan = is_time_in_window(cur_time, scan_t, bedtime_t)
        in_wind_down = is_time_in_window(cur_time, wind_down_t, scan_t)
        in_bath = is_time_in_window(cur_time, bath_t, wind_down_t)
        in_calm = is_time_in_window(cur_time, calm_t, bath_t)

        if in_dawn_guard or in_night_curfew or in_bedtime:
            if self._sleep_suppress_until is None or now >= self._sleep_suppress_until:
                if in_dawn_guard:
                    mode = "dawn_guard"
                    self.repo.increment_dawn_intercept(logical_date)
                elif in_night_curfew:
                    mode = "curfew"
                else:
                    mode = "bedtime"

                can_snooze = (mode == "bedtime") and (not day_rec["sleep"].get("snooze_used", False))
                epoch = self._enter_modal_locked("BEDTIME")
                self.ui_dispatcher(
                    "SLEEP_BEDTIME",
                    {
                        "modal_epoch": epoch,
                        "mode": mode,
                        "logical_date": logical_date,
                        "target_bedtime": sleep_cfg["target_bedtime"],
                        "curfew_end": sleep_cfg["curfew_end"],
                        "can_snooze": can_snooze,
                        "snooze_minutes": int(sleep_cfg.get("snooze_minutes", 15)),
                        "existing_note": str(day_rec["sleep"].get("elephant_note", "") or ""),
                        "stretch_done": int(day_rec["stretch"].get("completed_count", 0)),
                        "stretch_target": int(day_rec["stretch"].get("target_count", self.cfg["stretch"]["daily_target"])),
                    },
                )
                return False

        elif in_scan:
            if not day_rec["sleep"].get("scan_notified", False):
                self.repo.mark_scan_notified(logical_date)
                self.ui_dispatcher(
                    "SLEEP_SCAN",
                    {"scan_time": sleep_cfg.get("scan_time", "21:50"), "target_bedtime": sleep_cfg["target_bedtime"]},
                )
        elif in_wind_down:
            if not day_rec["sleep"].get("wind_down_notified", False):
                self.repo.mark_wind_down_notified(logical_date)
                self.ui_dispatcher(
                    "SLEEP_WIND_DOWN",
                    {"wind_down_time": sleep_cfg["wind_down_time"], "target_bedtime": sleep_cfg["target_bedtime"]},
                )
        elif in_bath:
            if not day_rec["sleep"].get("bath_notified", False):
                self.repo.mark_bath_notified(logical_date)
                self.ui_dispatcher(
                    "SLEEP_BATH",
                    {"bath_time": sleep_cfg.get("bath_time", "21:00"), "wind_down_time": sleep_cfg["wind_down_time"]},
                )
        elif in_calm:
            if not day_rec["sleep"].get("calm_notified", False):
                self.repo.mark_calm_notified(logical_date)
                self.ui_dispatcher(
                    "SLEEP_CALM",
                    {"calm_time": sleep_cfg["calm_time"], "bath_time": sleep_cfg.get("bath_time", "21:00")},
                )

        # 4. 日间脑电哨兵热反应联动 + 单轨 15m 工作倒计时
        eeg_status = self.eeg_listener.get_live_status()

        if self.manual_paused or skip_work_tick:
            return voiced_toast

        pre_bed_dt = datetime.combine(now.date(), bedtime_t) - timedelta(minutes=5)
        near_or_past_bedtime = (
            in_dawn_guard
            or in_night_curfew
            or in_bedtime
            or is_time_in_window(cur_time, pre_bed_dt.time(), bedtime_t)
        )
        if near_or_past_bedtime:
            return voiced_toast

        # 09:00 前静默不开启日间工作/带练节拍；25 分钟自由离屏期同样完全免打扰
        if self._is_before_work_start_locked(now) or self._free_rest_until is not None:
            return voiced_toast

        # 联动 1：仅在真实佩戴头环（wearing_active=True）且触发热反应红灯熔断时接管灭火
        mono_now = self.mono_fn()
        wearing_active = bool(eeg_status.get("wearing_active", False))
        if (
            wearing_active
            and eeg_status["state"] == "cooling_recovery"
            and mono_now >= self._eeg_firefight_cooldown_until
        ):
            self._eeg_firefight_cooldown_until = mono_now + 60.0
            self._flow_deferred_sec = 0.0
            self._pause_wait_sec = 0.0
            self._dispatch_stretch_session_locked(
                day_rec=day_rec,
                routine=COOLING_FIREFIGHT_ROUTINE,
                duration_sec=self.firefight_duration_sec,
                is_eeg_firefight=True,
                extra_fields={"eeg_strain": eeg_status["strain"]},
            )
            return False

        if not wearing_active:
            self._flow_deferred_sec = 0.0
            self._pause_wait_sec = 0.0

        prev_rem = self.work_remaining_sec
        self.work_remaining_sec -= elapsed_sec

        # 柔和预告机制：在常规拉伸前 60 秒弹出非抢焦点微胶囊，给用户体面收尾封单
        if (
            self.pre_alert_sec > 0
            and not self._pre_alert_sent_for_cycle
            and 0.0 < self.work_remaining_sec <= float(self.pre_alert_sec)
        ):
            eeg_cfg = self.cfg.get("eeg", {})
            in_deep_flow_preview = (
                wearing_active
                and eeg_status["state"] == "flow_green"
                and eeg_status["strain"] < float(eeg_cfg.get("flow_strain_max", 45.0))
                and eeg_status["bucket_pct"] < float(eeg_cfg.get("flow_bucket_max", 20.0))
                and self._flow_deferred_sec < float(eeg_cfg.get("max_flow_defer_seconds", 900))
            )
            if not in_deep_flow_preview:
                self._pre_alert_sent_for_cycle = True
                next_routine = get_routine_by_index(self._routine_cursor)
                self.ui_dispatcher(
                    "STRETCH_PRE_ALERT",
                    {
                        "seconds_left": max(5, int(round(self.work_remaining_sec))),
                        "routine_title": next_routine.get("title", "语音带练"),
                        "stretch_minutes": max(1, int(round(self.stretch_duration_sec / 60.0))),
                        "snooze_minutes": max(1, int(round(self.stretch_snooze_sec / 60.0))),
                    },
                )

        if self.work_remaining_sec <= 0:
            defer_inc = elapsed_sec if prev_rem <= 0 else max(0.0, elapsed_sec - prev_rem)
            eeg_cfg = self.cfg.get("eeg", {})
            if wearing_active:
                flow_strain_max = float(eeg_cfg.get("flow_strain_max", 45.0))
                flow_bucket_max = float(eeg_cfg.get("flow_bucket_max", 20.0))
                max_defer_sec = float(eeg_cfg.get("max_flow_defer_seconds", 900))
                pause_sec = float(eeg_cfg.get("natural_pause_seconds", 2.5))

                in_deep_flow = (
                    eeg_status["state"] == "flow_green"
                    and eeg_status["strain"] < flow_strain_max
                    and eeg_status["bucket_pct"] < flow_bucket_max
                )
                if in_deep_flow and self._flow_deferred_sec < max_defer_sec:
                    self._flow_deferred_sec += defer_inc
                    self.work_remaining_sec = 0.0
                    return voiced_toast
                if idle_sec < pause_sec and (self._pause_wait_sec + defer_inc) < 25.0:
                    self._pause_wait_sec += defer_inc
                    self.work_remaining_sec = 0.0
                    return voiced_toast

            self._flow_deferred_sec = 0.0
            self._pause_wait_sec = 0.0
            self._dispatch_stretch_session_locked(
                day_rec=day_rec,
                routine=get_routine_by_index(self._routine_cursor),
                duration_sec=self.stretch_duration_sec,
            )
            return False

        return voiced_toast

    def invalidate_memo_cache(self) -> None:
        """供外部 UI / 托盘改动 voice_memos.json 后主动失效备忘计数缓存。"""
        with self._lock:
            self._cached_memos_sig = None

    def _get_job_counts_cached_locked(self, now: datetime) -> Dict[str, int]:
        """基于 (mtime_ns, size) 签名的 O(1) 工单计数缓存，避免托盘菜单与 3s 看板刷新频繁跨进程锁读盘。"""
        fpath = self.job_repo.filepath
        try:
            st = os.stat(fpath)
            sig: Optional[Tuple[int, int]] = (st.st_mtime_ns, st.st_size)
        except OSError:
            self._cached_jobs_sig = None
            self._cached_job_counts = {"running": 0, "pending": 0}
            return dict(self._cached_job_counts)
        if sig != self._cached_jobs_sig:
            try:
                self._cached_job_counts = self.job_repo.get_counts(now=now)
                self._cached_jobs_sig = sig
            except Exception:
                logging.debug("读取工单计数异常，沿用缓存", exc_info=True)
        return dict(self._cached_job_counts)

    def _get_memo_count_cached_locked(self) -> int:
        """基于 (mtime_ns, size) 签名的 O(1) 语音备忘计数缓存，避免托盘与看板高频跨进程读盘。"""
        fpath = self.memo_repo.filepath
        try:
            st = os.stat(fpath)
            sig: Optional[Tuple[int, int]] = (st.st_mtime_ns, st.st_size)
        except OSError:
            self._cached_memos_sig = None
            self._cached_memos_active = 0
            return 0
        if sig != self._cached_memos_sig:
            try:
                self._cached_memos_active = self.memo_repo.get_active_count()
                self._cached_memos_sig = sig
            except Exception:
                logging.debug("读取语音备忘计数异常，沿用缓存", exc_info=True)
        return self._cached_memos_active

    @staticmethod
    def _resolve_safe_power_script(home_dir: Optional[str] = None) -> Optional[str]:
        """优先定位现代 /riding 五重门禁安全电源脚本，并保留旧 nightwatch 路径作为平滑兜底。"""
        base = home_dir or os.path.expanduser("~")
        candidates = (
            os.path.join(base, ".gemini", "config", "skills", "riding", "scripts", "safe_power_off.py"),
            os.path.join(base, ".gemini", "config", "skills", "nightwatch", "scripts", "safe_power_off.py"),
        )
        for cand in candidates:
            if os.path.isfile(cand):
                return cand
        return None

    @staticmethod
    def _launch_safe_power_off(mode: str, delay_sec: int = 90, idle_guard_sec: float = 120.0) -> bool:
        """统一调用经独立安全审计的 /riding 五重门禁电源脚本（--detach 非阻塞）。"""
        script_path = HealthScheduler._resolve_safe_power_script()
        if not script_path:
            logging.error("未找到 /riding 安全电源脚本，取消电源动作")
            return False
        python_exe = sys.executable
        if python_exe.lower().endswith("pythonw.exe"):
            cand = python_exe[:-11] + "python.exe"
            if os.path.exists(cand):
                python_exe = cand
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
        try:
            subprocess.Popen(
                [
                    python_exe,
                    script_path,
                    "--mode",
                    mode,
                    "--delay",
                    str(max(0, int(delay_sec))),
                    "--idle-guard",
                    f"{max(5.0, float(idle_guard_sec)):.1f}",
                    "--detach",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=flags,
            )
            return True
        except OSError:
            logging.error("拉起安全电源收尾脚本失败", exc_info=True)
            return False

    def execute_confirmed_power_off(
        self,
        mode: str,
        delay_sec: int = 5,
        idle_guard_sec: float = 55.0,
    ) -> bool:
        """供桌面 60s 倒计时取消条到期未取消时触发最终安全门禁电源收尾（idle_guard=55s 与 60s 倒计时严丝合缝）。"""
        logging.info(
            "桌面倒计时条未被取消，移交安全门禁电源脚本执行: mode=%s, delay=%ds, idle_guard=%.0fs",
            mode,
            delay_sec,
            idle_guard_sec,
        )
        return self.power_launcher(mode, delay_sec, idle_guard_sec)

    def _get_eeg_retro_payload(self, minutes: float = 15.0) -> Dict[str, Any]:
        eeg_cfg = self.cfg.get("eeg", {})
        if not bool(eeg_cfg.get("enabled", True)):
            return {}
        live_online = bool(self.eeg_listener.get_live_status().get("online", False))
        return get_recent_eeg_retrospective(
            sdk_root=str(eeg_cfg.get("sdk_root", r"X:\eeg\eeg_alg_sdk")),
            minutes=minutes,
            host=str(eeg_cfg.get("udp_host", "127.0.0.1")),
            ctrl_port=int(eeg_cfg.get("ctrl_port", 9198)),
            prefer_live=live_online,
        )

    def _dispatch_stretch_session_locked(
        self,
        day_rec: Dict[str, Any],
        routine: Dict[str, Any],
        duration_sec: int,
        is_eeg_firefight: bool = False,
        extra_fields: Optional[Dict[str, Any]] = None,
    ) -> None:
        """统一构建并派发 `STRETCH_SESSION` 载荷（常规带练 / 专享降压 / 脑电灭火共用）。"""
        self._active_is_firefight = bool(is_eeg_firefight)
        self._pre_alert_sent_for_cycle = False
        epoch = self._enter_modal_locked("STRETCH")
        emergency_max = 3
        emergency_used = int(day_rec["stretch"].get("emergency_resets_used", 0))
        payload: Dict[str, Any] = {
            "modal_epoch": epoch,
            "routine": routine,
            "duration_sec": int(duration_sec),
            "stretch_done": int(day_rec["stretch"].get("completed_count", 0)),
            "stretch_target": int(day_rec["stretch"].get("target_count", self.cfg["stretch"]["daily_target"])),
            "target_bedtime": self.cfg["sleep"]["target_bedtime"],
            "is_eeg_firefight": bool(is_eeg_firefight),
            "eeg_retro_15m": self._get_eeg_retro_payload(15.0),
            "quick_snooze_seconds": int(self.stretch_quick_snooze_sec),
            "emergency_resets_left": max(0, emergency_max - emergency_used),
            "emergency_resets_max": emergency_max,
        }
        if extra_fields:
            payload.update(extra_fields)
        self.ui_dispatcher("STRETCH_SESSION", payload)

    def trigger_stretch_now(self) -> None:
        with self._lock:
            if self.active_modal is not None:
                return
            now = self.clock_fn()
            logical_date = get_logical_date_str(now, self.cfg["sleep"]["curfew_end"])
            day_rec = self.repo.get_day_record(logical_date, self.cfg)
            self._dispatch_stretch_session_locked(
                day_rec=day_rec,
                routine=get_routine_by_index(self._routine_cursor),
                duration_sec=self.stretch_duration_sec,
            )

    def trigger_bp_relief_now(self) -> None:
        """手动立即开启 10 分钟循证血管减压带练（4 套医学降压流轮换）。"""
        with self._lock:
            if self.active_modal is not None:
                return
            now = self.clock_fn()
            logical_date = get_logical_date_str(now, self.cfg["sleep"]["curfew_end"])
            day_rec = self.repo.get_day_record(logical_date, self.cfg)
            self._dispatch_stretch_session_locked(
                day_rec=day_rec,
                routine=get_bp_relief_routine(self._bp_relief_cursor),
                duration_sec=self.stretch_duration_sec,
            )

    def trigger_nap_now(self, duration_minutes: Optional[int] = None) -> None:
        """进入黄金午休 20 分钟陪伴模式（期间完全静默久坐提醒与常规脑电打断）。"""
        with self._lock:
            if self.active_modal is not None:
                return
            dur_sec = (
                max(60, int(duration_minutes) * 60)
                if duration_minutes is not None
                else int(self.nap_duration_sec)
            )
            self._pre_alert_sent_for_cycle = False
            self._nap_snooze_until = None
            epoch = self._enter_modal_locked("NAP")
            self.ui_dispatcher(
                "NAP_SESSION",
                {
                    "modal_epoch": epoch,
                    "duration_sec": dur_sec,
                    "target_bedtime": self.cfg["sleep"]["target_bedtime"],
                },
            )

    def on_nap_snoozed(self) -> None:
        with self._lock:
            mins = int(self.cfg.get("nap", {}).get("snooze_minutes", 15))
            self._nap_snooze_until = self.clock_fn() + timedelta(minutes=mins)
            logging.info("午休提醒已推迟 %d 分钟", mins)

    def on_nap_skipped(self) -> None:
        with self._lock:
            self._nap_snooze_until = None
            self.repo.record_nap_result(completed=False, skipped=True, now=self.clock_fn())
            logging.info("用户跳过今日午休提醒")

    def on_nap_finished(self, completed: bool, actual_minutes: int = 0) -> None:
        with self._lock:
            try:
                now = self.clock_fn()
                self.repo.record_nap_result(
                    completed=completed,
                    duration_minutes=actual_minutes,
                    skipped=not completed,
                    now=now,
                )
            except Exception:
                logging.error("处理午休结束回调异常", exc_info=True)
            finally:
                self._reset_cycle_state_locked(
                    work_remaining_sec=float(self.work_total_sec),
                    pre_alert_sent=False,
                    clear_free_rest=True,
                    release_modal=True,
                )
                logging.info("午休模式结束: completed=%s, actual_minutes=%d", completed, actual_minutes)

    def trigger_bedtime_preview(self) -> None:
        with self._lock:
            if self.active_modal is not None:
                return
            now = self.clock_fn()
            logical_date = get_logical_date_str(now, self.cfg["sleep"]["curfew_end"])
            day_rec = self.repo.get_day_record(logical_date, self.cfg)
            epoch = self._enter_modal_locked("BEDTIME")
            self.ui_dispatcher(
                "SLEEP_BEDTIME",
                {
                    "modal_epoch": epoch,
                    "mode": "bedtime",
                    "logical_date": logical_date,
                    "target_bedtime": self.cfg["sleep"]["target_bedtime"],
                    "curfew_end": self.cfg["sleep"]["curfew_end"],
                    "can_snooze": True,
                    "snooze_minutes": int(self.cfg["sleep"].get("snooze_minutes", 15)),
                    "existing_note": str(day_rec["sleep"].get("elephant_note", "") or ""),
                    "stretch_done": int(day_rec["stretch"].get("completed_count", 0)),
                    "stretch_target": int(day_rec["stretch"].get("target_count", self.cfg["stretch"]["daily_target"])),
                },
            )

    def on_stretch_finished(self, completed: bool, routine_id: str) -> None:
        with self._lock:
            is_firefight = False
            try:
                now = self.clock_fn()
                is_firefight = (routine_id == COOLING_FIREFIGHT_ROUTINE["id"]) or self._active_is_firefight
                self.repo.record_stretch(completed=completed, routine_id=routine_id, now=now)
                if completed:
                    if routine_id in BP_RELIEF_ROUTINE_IDS:
                        self._bp_relief_cursor += 1
                    if not is_firefight:
                        self._routine_cursor += 1
                if is_firefight:
                    self._eeg_firefight_cooldown_until = self.mono_fn() + 60.0
                    if completed:
                        eeg_cfg = self.cfg.get("eeg", {})
                        send_jitai_ack_break_async(
                            host=str(eeg_cfg.get("udp_host", "127.0.0.1")),
                            ctrl_port=int(eeg_cfg.get("ctrl_port", 9198)),
                        )
            except Exception:
                logging.error("处理拉伸结束回调异常", exc_info=True)
            finally:
                self._reset_cycle_state_locked(
                    work_remaining_sec=float(self.work_total_sec),
                    pre_alert_sent=False,
                    clear_free_rest=True,
                    release_modal=True,
                )
                if completed and (not is_firefight) and self.free_rest_duration_sec > 0:
                    self._free_rest_until = self.clock_fn() + timedelta(seconds=self.free_rest_duration_sec)
                logging.info("拉伸轮次结束: completed=%s, routine=%s", completed, routine_id)

    def _is_before_work_start_locked(self, now: datetime) -> bool:
        """判断是否处于 06:00 ~ work_start_time(09:00) 的晨间静默窗（test_mode 下不拦截）。"""
        if self.test_mode:
            return False
        curfew_end_t = parse_hhmm(self.cfg["sleep"].get("curfew_end", "06:00"), dt_time(6, 0))
        work_start_t = parse_hhmm(self.work_start_time_str, dt_time(9, 0))
        if work_start_t <= curfew_end_t:
            return False
        return is_time_in_window(now.time(), curfew_end_t, work_start_t)

    def _is_in_evening_or_night_locked(self, now: datetime) -> bool:
        """判断是否已进入晚间脱屏或夜间禁区（20:30 ~ 06:00）。"""
        sleep_cfg = self.cfg["sleep"]
        calm_t = parse_hhmm(sleep_cfg.get("calm_time", "20:30"), dt_time(20, 30))
        curfew_end_t = parse_hhmm(sleep_cfg.get("curfew_end", "06:00"), dt_time(6, 0))
        return is_time_in_window(now.time(), calm_t, curfew_end_t)

    def extend_free_rest(self, minutes: Optional[int] = None) -> None:
        """续杯一轮 25 分钟完全离屏自由活动（模态激活期间忽略，杜绝绕过模态隔离）。"""
        with self._lock:
            if self.active_modal is not None:
                return
            dur = (
                max(60, int(minutes) * 60)
                if minutes is not None
                else max(0, int(self.free_rest_duration_sec))
            )
            if dur <= 0:
                return
            self._reset_cycle_state_locked(
                work_remaining_sec=float(self.work_total_sec),
                pre_alert_sent=False,
                clear_free_rest=False,
            )
            self._free_rest_until = self.clock_fn() + timedelta(seconds=dur)
            logging.info("已续杯自由离屏活动 %d 分钟", dur // 60)

    def start_work_cycle_now(self) -> None:
        """结束自由活动，立即开启新一轮 15 分钟工作计时（模态激活期间忽略）。"""
        with self._lock:
            if self.active_modal is not None:
                return
            self._reset_cycle_state_locked(
                work_remaining_sec=float(self.work_total_sec),
                pre_alert_sent=False,
                clear_free_rest=True,
            )
            logging.info("已开启新一轮 %.0f 分钟工作节拍", self.work_total_sec / 60.0)

    def on_stretch_pre_alert_snoozed(self) -> None:
        """仅处理 60 秒预告胶囊上的「推迟 2m」：严格不触碰其他活动模态（如 BEDTIME/NAP/MORNING）。"""
        with self._lock:
            if self.active_modal not in (None, "STRETCH"):
                logging.info("当前已有模态 %s 激活，忽略滞后预告胶囊推迟操作", self.active_modal)
                return
            try:
                self._eeg_firefight_cooldown_until = max(
                    self._eeg_firefight_cooldown_until,
                    self.mono_fn() + float(self.stretch_snooze_sec),
                )
                eeg_cfg = self.cfg.get("eeg", {})
                if bool(eeg_cfg.get("enabled", True)):
                    snooze_mins = max(1, int(round(self.stretch_snooze_sec / 60.0)))
                    notify_eeg_sentinel(
                        "snooze",
                        host=str(eeg_cfg.get("udp_host", "127.0.0.1")),
                        ctrl_port=int(eeg_cfg.get("ctrl_port", 9198)),
                        minutes=snooze_mins,
                    )
            except Exception:
                logging.error("处理预告胶囊推迟联动异常", exc_info=True)
            finally:
                was_stretch = self.active_modal == "STRETCH"
                self._reset_cycle_state_locked(
                    work_remaining_sec=float(self.stretch_snooze_sec),
                    pre_alert_sent=False,
                    clear_free_rest=True,
                    release_modal=was_stretch,
                )
                if was_stretch:
                    self._modal_epoch += 1
                logging.info("已通过 60s 预告胶囊推迟拉伸 %d 秒", self.stretch_snooze_sec)

    def on_stretch_snoozed(self) -> None:
        """全屏拉伸窗 Esc 短暂紧急操作放行（默认 60 秒，不复弹预告胶囊，防陷入连环续杯）。"""
        with self._lock:
            try:
                self._eeg_firefight_cooldown_until = max(
                    self._eeg_firefight_cooldown_until,
                    self.mono_fn() + float(self.stretch_quick_snooze_sec),
                )
                eeg_cfg = self.cfg.get("eeg", {})
                if bool(eeg_cfg.get("enabled", True)):
                    snooze_mins = max(1, int(round(self.stretch_quick_snooze_sec / 60.0)))
                    ok = notify_eeg_sentinel(
                        "snooze",
                        host=str(eeg_cfg.get("udp_host", "127.0.0.1")),
                        ctrl_port=int(eeg_cfg.get("ctrl_port", 9198)),
                        minutes=snooze_mins,
                    )
                    if ok:
                        logging.info("已同步通知脑电哨兵短暂放行 %d 分钟", snooze_mins)
            except Exception:
                logging.error("处理拉伸推迟联动异常", exc_info=True)
            finally:
                self._reset_cycle_state_locked(
                    work_remaining_sec=float(self.stretch_quick_snooze_sec),
                    pre_alert_sent=True,
                    clear_free_rest=True,
                    release_modal=True,
                )
                logging.info("已启用短暂紧急操作放行 %d 秒", self.stretch_quick_snooze_sec)

    def on_stretch_emergency_reset(self, routine_id: str) -> None:
        """紧急跳过本轮并重置整轮久坐倒计时（每日限 3 次，不点亮今日勋章）。"""
        with self._lock:
            left = 0
            try:
                now = self.clock_fn()
                left = self.repo.record_stretch_emergency_reset(now=now, daily_limit=3)
                self._eeg_firefight_cooldown_until = max(
                    self._eeg_firefight_cooldown_until,
                    self.mono_fn() + float(self.work_total_sec),
                )
                eeg_cfg = self.cfg.get("eeg", {})
                if bool(eeg_cfg.get("enabled", True)):
                    reset_mins = max(1, int(round(self.work_total_sec / 60.0)))
                    notify_eeg_sentinel(
                        "snooze",
                        host=str(eeg_cfg.get("udp_host", "127.0.0.1")),
                        ctrl_port=int(eeg_cfg.get("ctrl_port", 9198)),
                        minutes=reset_mins,
                    )
            except Exception:
                logging.error("处理拉伸紧急重置回调异常", exc_info=True)
            finally:
                self._reset_cycle_state_locked(
                    work_remaining_sec=float(self.work_total_sec),
                    pre_alert_sent=False,
                    clear_free_rest=True,
                    release_modal=True,
                )
                logging.info("已触发紧急整轮重置(不亮勋章): routine=%s, 今日剩余配额=%d", routine_id, left)

    def on_bedtime_confirm_sleep(self, elephant_note: Optional[str] = None) -> bool:
        """用户寄存明早大象任务并点击『晚安，立即锁屏去冥想』。返回是否调用系统锁屏。"""
        with self._lock:
            try:
                now = self.clock_fn()
                self.repo.record_bedtime_lock(elephant_note=elephant_note, now=now)
                self._sleep_suppress_until = now + timedelta(minutes=3)
                return bool(self.cfg["sleep"].get("auto_lock_screen", True))
            finally:
                self._free_rest_until = None
                self._away_tracker.clear()
                self.active_modal = None

    def on_bedtime_snooze(self) -> None:
        with self._lock:
            try:
                now = self.clock_fn()
                logical_date = get_logical_date_str(now, self.cfg["sleep"]["curfew_end"])
                self.repo.mark_bedtime_snooze_used(logical_date)
                mins = int(self.cfg["sleep"].get("snooze_minutes", 15))
                self._sleep_suppress_until = now + timedelta(minutes=mins)
                logging.info("已启用睡前紧急收尾延时 %d 分钟", mins)
            finally:
                self._away_tracker.clear()
                self.active_modal = None

    def on_bedtime_dismissed_in_curfew(self) -> None:
        with self._lock:
            try:
                now = self.clock_fn()
                interval = int(self.cfg["sleep"].get("curfew_interval_minutes", 10))
                if self.test_mode:
                    interval = 1
                self._sleep_suppress_until = now + timedelta(minutes=interval)
                logging.info("宵禁/防早醒劝睡暂时关闭，%d 分钟后将再次提醒", interval)
            finally:
                self._away_tracker.clear()
                self.active_modal = None

    def on_morning_checkin_done(self, sleep_date: str, tier: Optional[str]) -> None:
        with self._lock:
            try:
                if tier in ("on_time", "slightly_late", "late"):
                    self.repo.record_morning_sleep_checkin(sleep_date, tier)
                    logging.info("昨夜(%s)真实睡眠确认完成: %s", sleep_date, tier)
            finally:
                self._away_tracker.clear()
                self.active_modal = None
