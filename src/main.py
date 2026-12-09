"""Work Health v3.0 应用主入口（首月框架 · 第一周『驯象整觉 22:00~06:00 + 语音拉伸』筑基版）。"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

from datetime import datetime
import logging
import queue
import sys
import threading
import time
import tkinter as tk
from typing import Any, Dict, Optional

import pystray
from PIL import Image, ImageDraw

from core.config import (
    ASSETS_DIR,
    HEAVY_SCAN_VOICE_SCRIPT,
    XUNXIANG_MASTER_MINUTES,
    XUNXIANG_MASTER_TIMER_ID,
    XUNXIANG_MASTER_VOICE_SCRIPT,
)
from core.media import BgmPlayer, VoiceAnnouncer
from core.meditation_player import MeditationBlindBoxPlayer
from core.runtime import (
    acquire_singleton_socket,
    hide_console_if_needed,
    is_autostart_enabled,
    set_autostart,
    setup_logging,
)
from core.store import HabitRepository, repo
from engine.scheduler import HealthScheduler
from ui.memo_window import (
    open_voice_memo_manager,
    show_voice_memo_toast,
)
from ui.nap_window import (
    NapSessionWindow,
    dismiss_active_bp_prompt,
    dismiss_active_pre_alert,
    show_bp_relief_prompt_toast,
    show_nap_prompt_toast,
    show_stretch_pre_alert_toast,
)
from ui.review_inbox_window import (
    open_review_inbox,
    refresh_active_inbox_if_open,
    show_power_countdown_toast,
    show_review_inbox_toast,
)
from ui.sleep_window import (
    BedtimeFullscreenWindow,
    MorningCheckinDialog,
    open_ai_dispatch_planner,
    show_ai_prep_toast,
    show_bath_toast,
    show_calm_toast,
    show_scan_toast,
    show_wind_down_toast,
)
from ui.stretch_window import StretchSessionWindow
from ui.week1_board import open_week1_dashboard, refresh_active_dashboard_if_open


class WorkHealthApp:
    """组装主线程 Tkinter 事件泵、双轨调度器、中文语音引擎与系统托盘。"""

    def __init__(self, repository: HabitRepository, test_mode: bool = False):
        self.repo = repository
        self.test_mode = test_mode
        self.cfg = self.repo.load_config()

        self.gui_queue: "queue.Queue[tuple[str, Dict[str, Any]]]" = queue.Queue()
        self.tk_root: Optional[tk.Tk] = None
        self.tray_icon: Optional[pystray.Icon] = None
        self._quitting: bool = False
        self._master_timer_lock = threading.Lock()
        self._master_timer_cache_sig: Optional[tuple] = None
        self._master_timer_cached_memo: Optional[Dict[str, Any]] = None
        self._last_tray_sync_mono: float = 0.0
        self._last_tray_sync_sig: Optional[tuple] = None

        voice_cfg = self.cfg.get("voice", {})
        self.voice = VoiceAnnouncer(
            enabled=bool(voice_cfg.get("enabled", True)),
            rate=int(voice_cfg.get("rate", 0)),
            volume=int(voice_cfg.get("volume", 95)),
        )

        audio_cfg = self.cfg.get("audio", {})
        self.bgm = BgmPlayer(
            enabled=bool(audio_cfg.get("bgm_enabled", True)),
            volume=float(audio_cfg.get("volume", 0.18)),
            custom_path=audio_cfg.get("reminder_bgm_path"),
            surprise_dir=audio_cfg.get("surprise_dir"),
        )
        # 广播级语音闪避接线：语音教练开口瞬间平滑压低背景原声/颂钵，播毕自动丝滑回升
        self.voice.set_speaking_callback(self.bgm.set_ducked)
        self.meditation = MeditationBlindBoxPlayer()

        self.scheduler = HealthScheduler(
            repository=self.repo,
            ui_dispatcher=self.enqueue_ui_event,
            test_mode=self.test_mode,
        )

    def enqueue_ui_event(self, event_type: str, payload: Dict[str, Any]) -> None:
        self.gui_queue.put((event_type, payload))

    def _load_tray_image(self) -> Image.Image:
        icon_path = os.path.join(ASSETS_DIR, "icon.png")
        if os.path.exists(icon_path):
            try:
                return Image.open(icon_path)
            except Exception:
                pass
        img = Image.new("RGBA", (64, 64), (6, 16, 23, 255))
        draw = ImageDraw.Draw(img)
        draw.ellipse((8, 8, 56, 56), fill=(16, 185, 129, 255))
        draw.ellipse((20, 20, 44, 44), fill=(6, 16, 23, 255))
        return img

    def _format_tray_status(self, _item: Any = None) -> str:
        try:
            snap = self.scheduler.get_status_snapshot()
            mins, secs = divmod(snap["work_remaining_sec"], 60)
            prefix = "⏸️ 已暂停" if snap["manual_paused"] else f"🌿 距拉伸 {mins:02d}:{secs:02d}"
            eeg = snap.get("eeg", {})
            eeg_prefix = ""
            if eeg.get("wearing_active"):
                st = eeg.get("state", "")
                strain = float(eeg.get("strain", 0.0) or 0.0)
                if st == "cooling_recovery":
                    eeg_prefix = f"🔥熔断({strain:.0f}) | "
                elif st == "flow_green":
                    eeg_prefix = f"🧠绿区({strain:.0f}) | "
                else:
                    eeg_prefix = f"🧠在岗({strain:.0f}) | "
            jobs_pending = int(snap.get("jobs_pending", 0))
            jobs_running = int(snap.get("jobs_running", 0))
            job_suffix = ""
            if jobs_pending > 0:
                job_suffix += f" | 📥待确认{jobs_pending}"
            if jobs_running > 0:
                job_suffix += f" | 🦉跑{jobs_running}"
            return f"{eeg_prefix}{prefix} | 今日 {snap['stretch_done']}/{snap['stretch_target']} | 🌙{snap['target_bedtime']}锁屏{job_suffix}"
        except Exception:
            logging.debug("托盘状态栏格式化异常", exc_info=True)
            return "🌿 Work Health 运行中"

    def _format_inbox_menu_label(self, _item: Any = None) -> str:
        try:
            snap = self.scheduler.get_status_snapshot()
            pending = int(snap.get("jobs_pending", 0))
            running = int(snap.get("jobs_running", 0))
            if pending > 0:
                return f"📥 待人类确认收件箱 ({pending} 项待拍板)"
            if running > 0:
                return f"🦉 守夜人工单中心 ({running} 项运行中)"
            return "📥 待人类确认收件箱 (空)"
        except Exception:
            return "📥 待人类确认收件箱"

    def _invalidate_master_timer_cache(self) -> None:
        with self._master_timer_lock:
            self._master_timer_cache_sig = None
            self._master_timer_cached_memo = None
        self.scheduler.invalidate_memo_cache()

    def _refresh_tray_menu(self) -> None:
        """显式通知 Windows pystray 重建托盘菜单句柄，防止外部 CLI / 收件箱改态后右键菜单陈旧误操作。"""
        if self._quitting or self.tray_icon is None:
            return
        try:
            self.tray_icon.update_menu()
        except Exception:
            logging.debug("刷新托盘菜单失败", exc_info=True)

    def _sync_memo_state_changed_on_main(self) -> None:
        """主线程统一同步：失效缓存 + 刷新托盘菜单 + 刷新收件箱与看板。"""
        self._invalidate_master_timer_cache()
        self._refresh_tray_menu()
        refresh_active_inbox_if_open()
        refresh_active_dashboard_if_open()

    def _poll_external_tray_sync(self) -> None:
        """每 2s 极轻量检测外部 CLI 改动或倒计时自然到期，实时刷新 Windows 托盘菜单与已打开收件箱。"""
        now_mono = time.monotonic()
        if (now_mono - self._last_tray_sync_mono) < 2.0:
            return
        self._last_tray_sync_mono = now_mono

        def _stat_sig(fpath: str) -> Optional[tuple]:
            try:
                st = os.stat(fpath)
                return (st.st_mtime_ns, st.st_size)
            except OSError:
                return None

        memo_sig = _stat_sig(self.scheduler.memo_repo.filepath)
        job_sig = _stat_sig(self.scheduler.job_repo.filepath)
        active = self._get_active_xunxiang_master_timer()
        master_state = (
            active is not None,
            str(active.get("effective_trigger_at") or active.get("trigger_at", ""))[-5:] if active else "",
        )
        cur_sig = (memo_sig, job_sig, master_state)
        if self._last_tray_sync_sig is None:
            self._last_tray_sync_sig = cur_sig
            return
        if cur_sig != self._last_tray_sync_sig:
            prev_memo_sig, prev_job_sig, prev_master = self._last_tray_sync_sig
            self._last_tray_sync_sig = cur_sig
            if memo_sig != prev_memo_sig:
                self.scheduler.invalidate_memo_cache()
            self._refresh_tray_menu()
            if memo_sig != prev_memo_sig or job_sig != prev_job_sig or master_state != prev_master:
                refresh_active_inbox_if_open()

    def _get_active_xunxiang_master_timer(self) -> Optional[Dict[str, Any]]:
        """带 (mtime_ns, size) 文件签名缓存的轻量查活，避免托盘菜单重建与 2s 心跳高频持文件锁。"""
        memo_path = self.scheduler.memo_repo.filepath
        try:
            st = os.stat(memo_path)
            sig: Optional[tuple] = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None

        with self._master_timer_lock:
            if sig is None:
                self._master_timer_cache_sig = None
                self._master_timer_cached_memo = None
                return None
            if sig != self._master_timer_cache_sig:
                try:
                    self._master_timer_cached_memo = self.scheduler.memo_repo.get_memo(
                        XUNXIANG_MASTER_TIMER_ID
                    )
                except Exception:
                    return None
                self._master_timer_cache_sig = sig
            memo = dict(self._master_timer_cached_memo) if self._master_timer_cached_memo else None

        if memo is None:
            return None
        eff_dt = self.scheduler.memo_repo._is_singleton_active(memo, datetime.now())
        if eff_dt is None:
            return None
        memo["effective_trigger_at"] = eff_dt.strftime("%Y-%m-%d %H:%M")
        return memo

    def _is_xunxiang_master_timer_active(self) -> bool:
        try:
            return self._get_active_xunxiang_master_timer() is not None
        except Exception:
            return False

    def _arm_xunxiang_master_timer(self, skip_if_active: bool = True) -> bool:
        try:
            self.scheduler.memo_repo.arm_singleton_memo(
                memo_id=XUNXIANG_MASTER_TIMER_ID,
                title=f"🐘 总台 {XUNXIANG_MASTER_MINUTES}m 批阅与发包收束",
                minutes=XUNXIANG_MASTER_MINUTES,
                speak_text=XUNXIANG_MASTER_VOICE_SCRIPT,
                skip_if_active=skip_if_active,
            )
            self._invalidate_master_timer_cache()
            self._refresh_tray_menu()
            return True
        except Exception:
            logging.error("启动总台 10m 驯象人沙漏失败", exc_info=True)
            return False

    def _toggle_xunxiang_master_timer(self, _icon: Any = None, _item: Any = None) -> None:
        if self._is_xunxiang_master_timer_active():
            try:
                deleted = self.scheduler.memo_repo.delete_memo(XUNXIANG_MASTER_TIMER_ID)
            except Exception:
                logging.error("销账总台 10m 驯象人沙漏失败", exc_info=True)
                return
            self._invalidate_master_timer_cache()
            self.enqueue_ui_event("REFRESH_INBOX", {})
            if deleted:
                self.voice.speak("总台十分钟批阅沙漏已销账，去放松吧。")
        else:
            if self._arm_xunxiang_master_timer(skip_if_active=False):
                self.enqueue_ui_event("REFRESH_INBOX", {})
                self.voice.speak("总台十分钟批阅与发包沙漏已开启，各子仓请五分钟内聊完封单。")

    def _format_xunxiang_timer_label(self, _item: Any = None) -> str:
        active = self._get_active_xunxiang_master_timer()
        if active is not None:
            hhmm = str(active.get("effective_trigger_at") or active.get("trigger_at", ""))[-5:]
            return f"⏳ 结束总台 {XUNXIANG_MASTER_MINUTES}m 批阅沙漏 (至 {hhmm})"
        return f"🐘 开启总台 {XUNXIANG_MASTER_MINUTES}m 批阅发包沙漏"

    def _format_memo_menu_label(self, _item: Any = None) -> str:
        try:
            snap = self.scheduler.get_status_snapshot()
            cnt = int(snap.get("memos_active", 0))
            if cnt > 0:
                return f"⏰ 语音定时备忘 ({cnt} 条待响)"
            return "⏰ 语音定时备忘 (空)"
        except Exception:
            return "⏰ 语音定时备忘"

    def _toggle_voice(self, _icon: Any, _item: Any) -> None:
        cfg = self.repo.load_config()
        new_state = not bool(cfg.get("voice", {}).get("enabled", True))
        cfg.setdefault("voice", {})["enabled"] = new_state
        self.repo.save_config(cfg)
        self.cfg = cfg
        self.voice.update_settings(
            enabled=new_state,
            rate=int(cfg["voice"].get("rate", 0)),
            volume=int(cfg["voice"].get("volume", 95)),
        )
        if new_state:
            self.voice.speak("语音播报引导已开启。")

    def _toggle_eeg(self, _icon: Any, _item: Any) -> None:
        cfg = self.repo.load_config()
        new_state = not bool(cfg.get("eeg", {}).get("enabled", True))
        cfg.setdefault("eeg", {})["enabled"] = new_state
        self.repo.save_config(cfg)
        self.cfg = cfg
        self.scheduler.reload_config()

    def _toggle_pause(self, _icon: Any, _item: Any) -> None:
        snap = self.scheduler.get_status_snapshot()
        self.scheduler.set_manual_pause(not snap["manual_paused"])

    def _toggle_sleep_ambient(self, _icon: Any, _item: Any) -> None:
        if self.bgm.is_sleep_ambient_playing():
            self.bgm.stop_sleep_ambient(fade_ms=1500)
        else:
            self.bgm.play_sleep_ambient_loop(auto_stop_minutes=75)

    def _toggle_meditation_blindbox(self, _icon: Any = None, _item: Any = None) -> None:
        if self.meditation.is_playing():
            self.meditation.stop(fade_ms=1200)
            return
        track = self.meditation.play_random(context="manual")
        if track is None:
            self.voice.speak(HEAVY_SCAN_VOICE_SCRIPT, rate_override=-2)

    def _toggle_autostart(self, _icon: Any, _item: Any) -> None:
        set_autostart(not is_autostart_enabled())

    def _build_tray_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(self._format_tray_status, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "📊 打开首周筑基看板 (睡眠×拉伸)",
                lambda _i, _m: self.enqueue_ui_event("OPEN_DASHBOARD", {}),
                default=True,
            ),
            pystray.MenuItem(
                "🧘 立即开始语音拉伸",
                lambda _i, _m: self.scheduler.trigger_stretch_now(),
            ),
            pystray.MenuItem(
                "💓 立即做 3 分钟血管减压操 (4套医学降压流轮换)",
                lambda _i, _m: self.scheduler.trigger_bp_relief_now(),
            ),
            pystray.MenuItem(
                "🤖 打开明日 06:00 AI 无人值守派单舱",
                lambda _i, _m: self.enqueue_ui_event("OPEN_AI_PLANNER", {}),
            ),
            pystray.MenuItem(
                self._format_inbox_menu_label,
                lambda _i, _m: self.enqueue_ui_event("OPEN_REVIEW_INBOX", {}),
            ),
            pystray.MenuItem(
                self._format_xunxiang_timer_label,
                self._toggle_xunxiang_master_timer,
                checked=lambda _item: self._is_xunxiang_master_timer_active(),
            ),
            pystray.MenuItem(
                self._format_memo_menu_label,
                lambda _i, _m: self.enqueue_ui_event("OPEN_MEMO_MANAGER", {}),
            ),
            pystray.MenuItem(
                "😴 开启 20 分钟黄金午休 (Power Nap)",
                lambda _i, _m: self.scheduler.trigger_nap_now(),
            ),
            pystray.MenuItem(
                "🌙 预览 22:00 驯象锁屏守护",
                lambda _i, _m: self.scheduler.trigger_bedtime_preview(),
            ),
            pystray.MenuItem(
                "🌌 随机播放助眠冥想 (4套盲盒 · 脑电选优)",
                self._toggle_meditation_blindbox,
                checked=lambda _item: self.meditation.is_playing(),
            ),
            pystray.MenuItem(
                "🔔 晚间 Delta 颂钵助眠音 (21:00自动循环)",
                self._toggle_sleep_ambient,
                checked=lambda _item: self.bgm.is_sleep_ambient_playing(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "🔊 中文语音引导播报",
                self._toggle_voice,
                checked=lambda _item: self.voice.enabled,
            ),
            pystray.MenuItem(
                "🧠 允许佩戴头环时接管休息调度",
                self._toggle_eeg,
                checked=lambda _item: bool(self.cfg.get("eeg", {}).get("enabled", True)),
            ),
            pystray.MenuItem(
                "⏸️ 暂停日间久坐计时",
                self._toggle_pause,
                checked=lambda _item: self.scheduler.manual_paused,
            ),
            pystray.MenuItem(
                "🚀 开机自动启动",
                self._toggle_autostart,
                checked=lambda _item: is_autostart_enabled(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("❌ 退出程序", self._on_quit_clicked),
        )

    def _process_gui_queue(self) -> None:
        if self._quitting or self.tk_root is None:
            return
        try:
            while not self._quitting:
                event_type, payload = self.gui_queue.get_nowait()
                self._dispatch_on_main_thread(event_type, payload)
        except queue.Empty:
            pass
        except Exception:
            logging.error("处理主线程 GUI 事件异常", exc_info=True)
        if not self._quitting and self.tk_root is not None:
            try:
                self._poll_external_tray_sync()
            except Exception:
                logging.debug("轮询外部托盘菜单同步异常", exc_info=True)
            try:
                if self.tk_root.winfo_exists():
                    self.tk_root.after(200, self._process_gui_queue)
            except tk.TclError:
                pass

    def _dispatch_on_main_thread(self, event_type: str, payload: Dict[str, Any]) -> None:
        assert self.tk_root is not None
        if event_type == "OPEN_DASHBOARD":
            open_week1_dashboard(
                parent=self.tk_root,
                repo=self.repo,
                voice=self.voice,
                on_trigger_stretch=self.scheduler.trigger_stretch_now,
                on_trigger_bedtime=self.scheduler.trigger_bedtime_preview,
                eeg_listener=self.scheduler.eeg_listener,
                on_trigger_nap=self.scheduler.trigger_nap_now,
                get_status_snapshot=self.scheduler.get_status_snapshot,
                on_trigger_bp_relief=self.scheduler.trigger_bp_relief_now,
                on_open_ai_planner=lambda: self.enqueue_ui_event("OPEN_AI_PLANNER", {}),
                on_open_review_inbox=lambda: self.enqueue_ui_event("OPEN_REVIEW_INBOX", {}),
                on_open_memo_manager=lambda: self.enqueue_ui_event("OPEN_MEMO_MANAGER", {}),
                on_play_meditation=self._toggle_meditation_blindbox,
            )

        elif event_type == "OPEN_MEMO_MANAGER":
            open_voice_memo_manager(
                parent=self.tk_root,
                memo_repo=self.scheduler.memo_repo,
                voice=self.voice,
                on_changed=self._sync_memo_state_changed_on_main,
            )

        elif event_type == "VOICE_MEMO_ALERT":
            self._sync_memo_state_changed_on_main()
            show_voice_memo_toast(
                parent=self.tk_root,
                memos=list(payload.get("memos", [])),
                voice=self.voice,
                memo_repo=self.scheduler.memo_repo,
                on_changed=self._sync_memo_state_changed_on_main,
                on_open_manager=lambda: self.enqueue_ui_event("OPEN_MEMO_MANAGER", {}),
            )

        elif event_type == "OPEN_REVIEW_INBOX":
            open_review_inbox(
                parent=self.tk_root,
                job_repo=self.scheduler.job_repo,
                on_changed=self._sync_memo_state_changed_on_main,
                memo_repo=self.scheduler.memo_repo,
            )

        elif event_type == "REFRESH_INBOX":
            self._sync_memo_state_changed_on_main()

        elif event_type == "REVIEW_INBOX_PROMPT":
            def _open_morning_inbox() -> None:
                self._arm_xunxiang_master_timer(skip_if_active=True)
                self.enqueue_ui_event("OPEN_REVIEW_INBOX", {})

            show_review_inbox_toast(
                parent=self.tk_root,
                review_time=str(payload.get("review_time", "09:30")),
                pending_count=int(payload.get("pending_count", 0)),
                top_titles=list(payload.get("top_titles", [])),
                voice=self.voice,
                on_open_inbox=_open_morning_inbox,
            )

        elif event_type == "INBOX_DIGEST_PROMPT":
            def _open_inbox_with_master_timer() -> None:
                self._arm_xunxiang_master_timer(skip_if_active=True)
                self.enqueue_ui_event("OPEN_REVIEW_INBOX", {})

            show_review_inbox_toast(
                parent=self.tk_root,
                review_time=str(payload.get("review_time", "")),
                pending_count=int(payload.get("pending_count", 0)),
                top_titles=list(payload.get("top_titles", [])),
                voice=self.voice,
                on_open_inbox=_open_inbox_with_master_timer,
                is_digest=True,
                interval_minutes=int(payload.get("interval_minutes", 35)),
            )

        elif event_type == "NIGHTWATCH_POWER_PROMPT":
            show_power_countdown_toast(
                parent=self.tk_root,
                mode=str(payload.get("mode", "sleep")),
                countdown_sec=int(payload.get("countdown_sec", 60)),
                jobs=list(payload.get("jobs", [])),
                voice=self.voice,
                on_confirm_power=lambda m: self.scheduler.execute_confirmed_power_off(
                    m, delay_sec=5, idle_guard_sec=55.0
                ),
            )

        elif event_type == "OPEN_AI_PLANNER":
            open_ai_dispatch_planner(
                parent=self.tk_root,
                repo=self.repo,
                on_saved=lambda _txt: refresh_active_dashboard_if_open(),
            )

        elif event_type == "BP_RELIEF_PROMPT":
            show_bp_relief_prompt_toast(
                parent=self.tk_root,
                bp_relief_time=str(payload.get("bp_relief_time", "16:45")),
                routine_title=str(payload.get("routine_title", "血管减压操")),
                voice=self.voice,
                on_start_bp_relief=self.scheduler.trigger_bp_relief_now,
            )

        elif event_type == "SLEEP_AI_PREP":
            show_ai_prep_toast(
                parent=self.tk_root,
                ai_prep_time=str(payload.get("ai_prep_time", "19:30")),
                calm_time=str(payload.get("calm_time", "20:30")),
                existing_plan=str(payload.get("existing_plan", "")),
                voice=self.voice,
                on_open_planner=lambda: self.enqueue_ui_event("OPEN_AI_PLANNER", {}),
            )

        elif event_type == "STRETCH_PRE_ALERT":
            show_stretch_pre_alert_toast(
                parent=self.tk_root,
                seconds_left=int(payload.get("seconds_left", 30)),
                routine_title=str(payload.get("routine_title", "语音拉伸")),
                snooze_minutes=int(payload.get("snooze_minutes", 5)),
                on_start_now=self.scheduler.trigger_stretch_now,
                on_snooze=self.scheduler.on_stretch_pre_alert_snoozed,
            )

        elif event_type == "NAP_PROMPT":
            show_nap_prompt_toast(
                parent=self.tk_root,
                start_time=str(payload.get("start_time", "12:45")),
                window_end=str(payload.get("window_end", "13:55")),
                duration_minutes=int(payload.get("duration_minutes", 20)),
                snooze_minutes=int(payload.get("snooze_minutes", 15)),
                voice=self.voice,
                on_start_nap=self.scheduler.trigger_nap_now,
                on_snooze_nap=self.scheduler.on_nap_snoozed,
                on_skip_nap=self.scheduler.on_nap_skipped,
            )

        elif event_type == "NAP_SESSION":
            epoch = payload.get("modal_epoch")
            if not self.scheduler.is_modal_epoch_current("NAP", epoch):
                return
            try:
                dismiss_active_pre_alert()
                dismiss_active_bp_prompt()
                nap_win = NapSessionWindow(
                    parent=self.tk_root,
                    duration_sec=int(payload.get("duration_sec", 1200)),
                    target_bedtime=str(payload.get("target_bedtime", "22:00")),
                    voice=self.voice,
                    bgm=self.bgm,
                    on_finish=self.scheduler.on_nap_finished,
                    meditation_player=self.meditation,
                )
                nap_win.show()
            except Exception:
                self.scheduler.abort_active_modal("NAP", epoch)
                raise

        elif event_type == "STRETCH_SESSION":
            epoch = payload.get("modal_epoch")
            if not self.scheduler.is_modal_epoch_current("STRETCH", epoch):
                return
            try:
                win = StretchSessionWindow(
                    parent=self.tk_root,
                    routine=payload["routine"],
                    duration_sec=payload["duration_sec"],
                    stretch_done=payload["stretch_done"],
                    stretch_target=payload["stretch_target"],
                    target_bedtime=payload["target_bedtime"],
                    voice=self.voice,
                    bgm=self.bgm,
                    on_finish=self.scheduler.on_stretch_finished,
                    on_snooze=self.scheduler.on_stretch_snoozed,
                    on_emergency_reset=self.scheduler.on_stretch_emergency_reset,
                    eeg_listener=self.scheduler.eeg_listener,
                    is_eeg_firefight=bool(payload.get("is_eeg_firefight", False)),
                    eeg_retro_15m=payload.get("eeg_retro_15m"),
                    quick_snooze_seconds=int(payload.get("quick_snooze_seconds", 60)),
                    emergency_resets_left=int(payload.get("emergency_resets_left", 0)),
                    emergency_resets_max=int(payload.get("emergency_resets_max", 3)),
                )
                win.show()
            except Exception:
                self.scheduler.abort_active_modal("STRETCH", epoch)
                raise

        elif event_type == "SLEEP_CALM":
            show_calm_toast(
                parent=self.tk_root,
                calm_time=payload["calm_time"],
                bath_time=payload["bath_time"],
                voice=self.voice,
                on_early_lock=self.scheduler.trigger_bedtime_preview,
            )

        elif event_type == "SLEEP_BATH":
            # 21:00 脱屏泡脚节点自动启动低音量 Delta 颂钵循环外放（22:15 自动渐隐停止）
            self.bgm.play_sleep_ambient_loop(auto_stop_minutes=75)
            show_bath_toast(
                parent=self.tk_root,
                bath_time=payload["bath_time"],
                wind_down_time=payload["wind_down_time"],
                voice=self.voice,
                on_early_lock=self.scheduler.trigger_bedtime_preview,
            )

        elif event_type == "SLEEP_WIND_DOWN":
            show_wind_down_toast(
                parent=self.tk_root,
                wind_down_time=payload["wind_down_time"],
                target_bedtime=payload["target_bedtime"],
                voice=self.voice,
                on_early_lock=self.scheduler.trigger_bedtime_preview,
            )

        elif event_type == "SLEEP_SCAN":
            chosen = self.meditation.play_random(context="sleep") if self.meditation.list_tracks() else None
            show_scan_toast(
                parent=self.tk_root,
                scan_time=payload["scan_time"],
                target_bedtime=payload["target_bedtime"],
                voice=self.voice,
                on_early_lock=self.scheduler.trigger_bedtime_preview,
                custom_track_name=chosen.get("name") if chosen else None,
            )

        elif event_type == "SLEEP_BEDTIME":
            epoch = payload.get("modal_epoch")
            if not self.scheduler.is_modal_epoch_current("BEDTIME", epoch):
                return
            try:
                win_bed = BedtimeFullscreenWindow(
                    parent=self.tk_root,
                    mode=payload["mode"],
                    target_bedtime=payload["target_bedtime"],
                    curfew_end=payload["curfew_end"],
                    can_snooze=payload["can_snooze"],
                    snooze_minutes=payload["snooze_minutes"],
                    existing_note=payload.get("existing_note", ""),
                    stretch_done=payload["stretch_done"],
                    stretch_target=payload["stretch_target"],
                    voice=self.voice,
                    on_confirm_sleep=self.scheduler.on_bedtime_confirm_sleep,
                    on_snooze=self.scheduler.on_bedtime_snooze,
                    on_curfew_dismiss=self.scheduler.on_bedtime_dismissed_in_curfew,
                )
                win_bed.show()
            except Exception:
                self.scheduler.abort_active_modal("BEDTIME", epoch)
                raise

        elif event_type == "MORNING_CHECKIN":
            epoch = payload.get("modal_epoch")
            if not self.scheduler.is_modal_epoch_current("MORNING", epoch):
                return
            try:
                dlg = MorningCheckinDialog(
                    parent=self.tk_root,
                    sleep_date=payload["sleep_date"],
                    elephant_note=payload.get("elephant_note", ""),
                    target_bedtime=payload["target_bedtime"],
                    on_submit=self.scheduler.on_morning_checkin_done,
                )
                dlg.show()
            except Exception:
                self.scheduler.abort_active_modal("MORNING", epoch)
                raise

        elif event_type == "QUIT_APP":
            self._quitting = True
            try:
                self.tk_root.quit()
                self.tk_root.destroy()
            except tk.TclError:
                pass
            self.tk_root = None

    def _on_quit_clicked(self, icon: Any, _item: Any) -> None:
        logging.info("用户请求退出 Work Health v3.0")
        self.scheduler.stop()
        self.voice.shutdown()
        self.meditation.stop(fade_ms=200)
        self.bgm.stop()
        icon.stop()
        self.enqueue_ui_event("QUIT_APP", {})

    def run(self) -> None:
        self.tk_root = tk.Tk()
        self.tk_root.withdraw()

        ico_path = os.path.join(ASSETS_DIR, "icon.ico")
        if os.path.exists(ico_path):
            try:
                self.tk_root.iconbitmap(default=ico_path)
            except tk.TclError:
                pass

        sched_thread = threading.Thread(target=self.scheduler.run_forever, name="HealthScheduler", daemon=True)
        sched_thread.start()

        self.tray_icon = pystray.Icon(
            "WorkHealthV3",
            self._load_tray_image(),
            "Work Health · 22:00整觉守护与久坐语音拉伸",
            menu=self._build_tray_menu(),
        )

        def _on_tray_ready(icon: pystray.Icon) -> None:
            icon.visible = True
            if "--autostart" not in sys.argv:
                try:
                    icon.notify(
                        "AI错峰协同×护血管节律：11:15/16:45血管减压操 ➔ 19:30拟AI单 ➔ 22:00整觉 ➔ 06:00一键派AI",
                        "Work Health 生理与协同引擎已就绪",
                    )
                except Exception:
                    pass

        def _run_tray() -> None:
            try:
                assert self.tray_icon is not None
                self.tray_icon.run(setup=_on_tray_ready)
            except Exception:
                logging.error("系统托盘线程运行异常", exc_info=True)

        tray_thread = threading.Thread(target=_run_tray, name="TrayThread", daemon=True)
        tray_thread.start()

        if "--autostart" not in sys.argv:
            self.tk_root.after(400, lambda: self.enqueue_ui_event("OPEN_DASHBOARD", {}))

        self.tk_root.after(200, self._process_gui_queue)
        self.tk_root.mainloop()


def main() -> None:
    setup_logging()
    hide_console_if_needed()

    singleton_sock = acquire_singleton_socket()
    if singleton_sock is None:
        logging.error("已有实例运行且无法接管端口，退出。")
        sys.exit(1)

    test_mode = "--test" in sys.argv
    logging.info("=== Work Health 启动 (生理节律校准版: 22:00锁屏 / 06:00防早醒, test_mode=%s) ===", test_mode)

    app = WorkHealthApp(repository=repo, test_mode=test_mode)
    try:
        app.run()
    finally:
        app.voice.shutdown()
        try:
            singleton_sock.close()
        except OSError:
            pass


if __name__ == "__main__":
    main()
