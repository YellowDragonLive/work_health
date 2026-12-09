"""首月四阶进度头 + 第一周「驯象整觉 22:00~06:00 × 久坐语音拉伸」7日双轨热力看板。"""

import threading
import time
import tkinter as tk
from datetime import datetime, time as dt_time
from typing import Any, Callable, Dict, Optional

from core.config import HEAVY_SCAN_VOICE_SCRIPT, MONTH1_STAGE_META
from core.eeg_bridge import (
    EEG_STATE_LABELS,
    EegSentinelListener,
    WEARING_ACTIVE_STATES,
    get_recent_eeg_retrospective,
    query_eeg_sentinel_status,
    read_today_eeg_summary,
)
from core.media import VoiceAnnouncer
from core.store import HabitRepository, parse_hhmm
from ui.theme import DayTheme as C, Fonts as F, NapTheme as NP

_active_board: Optional["Week1Dashboard"] = None


def open_week1_dashboard(
    parent: tk.Tk,
    repo: HabitRepository,
    voice: VoiceAnnouncer,
    on_trigger_stretch: Callable[[], None],
    on_trigger_bedtime: Callable[[], None],
    eeg_listener: Optional[EegSentinelListener] = None,
    on_trigger_nap: Optional[Callable[[], None]] = None,
    get_status_snapshot: Optional[Callable[[], Dict[str, Any]]] = None,
    on_trigger_bp_relief: Optional[Callable[[], None]] = None,
    on_open_ai_planner: Optional[Callable[[], None]] = None,
    on_open_review_inbox: Optional[Callable[[], None]] = None,
    on_open_memo_manager: Optional[Callable[[], None]] = None,
    on_play_meditation: Optional[Callable[[], None]] = None,
) -> None:
    """单例化打开或置顶第一周筑基看板。"""
    global _active_board
    if _active_board is not None and _active_board.is_alive():
        _active_board.refresh_and_focus()
        return
    _active_board = Week1Dashboard(
        parent=parent,
        repo=repo,
        voice=voice,
        on_trigger_stretch=on_trigger_stretch,
        on_trigger_bedtime=on_trigger_bedtime,
        eeg_listener=eeg_listener,
        on_trigger_nap=on_trigger_nap,
        get_status_snapshot=get_status_snapshot,
        on_trigger_bp_relief=on_trigger_bp_relief,
        on_open_ai_planner=on_open_ai_planner,
        on_open_review_inbox=on_open_review_inbox,
        on_open_memo_manager=on_open_memo_manager,
        on_play_meditation=on_play_meditation,
    )
    _active_board.show()


def refresh_active_dashboard_if_open() -> None:
    """若看板当前处于打开状态，原地刷新其数据展示（供派单舱保存后回调）。"""
    if _active_board is not None and _active_board.is_alive():
        _active_board._render_content()


class Week1Dashboard:
    """全天昼夜节律指挥舱 + 7 日睡眠/午休/拉伸可视化反馈看板。"""

    def __init__(
        self,
        parent: tk.Tk,
        repo: HabitRepository,
        voice: VoiceAnnouncer,
        on_trigger_stretch: Callable[[], None],
        on_trigger_bedtime: Callable[[], None],
        eeg_listener: Optional[EegSentinelListener] = None,
        on_trigger_nap: Optional[Callable[[], None]] = None,
        get_status_snapshot: Optional[Callable[[], Dict[str, Any]]] = None,
        on_trigger_bp_relief: Optional[Callable[[], None]] = None,
        on_open_ai_planner: Optional[Callable[[], None]] = None,
        on_open_review_inbox: Optional[Callable[[], None]] = None,
        on_open_memo_manager: Optional[Callable[[], None]] = None,
        on_play_meditation: Optional[Callable[[], None]] = None,
    ):
        self.parent = parent
        self.repo = repo
        self.voice = voice
        self.on_trigger_stretch = on_trigger_stretch
        self.on_trigger_bedtime = on_trigger_bedtime
        self.on_trigger_nap = on_trigger_nap
        self.on_trigger_bp_relief = on_trigger_bp_relief
        self.on_open_ai_planner = on_open_ai_planner
        self.on_open_review_inbox = on_open_review_inbox
        self.on_open_memo_manager = on_open_memo_manager
        self.on_play_meditation = on_play_meditation
        self.get_status_snapshot = get_status_snapshot
        self.eeg_listener = eeg_listener
        self.win: Optional[tk.Toplevel] = None
        self.body_frame: Optional[tk.Frame] = None
        self._retro_dlg: Optional[tk.Toplevel] = None
        self._eeg_bar_host: Optional[tk.Frame] = None
        self._eeg_bar_frame: Optional[tk.Frame] = None
        self._eeg_top_row: Optional[tk.Frame] = None
        self._eeg_left_lbl: Optional[tk.Label] = None
        self._eeg_right_lbl: Optional[tk.Label] = None
        self._eeg_retro_lbl: Optional[tk.Label] = None
        self._live_pill_lbl: Optional[tk.Label] = None
        self._eeg_refresh_job: Optional[str] = None
        self._closed: bool = False
        self._bg_lock = threading.Lock()
        self._bg_fetching: bool = False
        self._bg_last_fetch_ts: float = 0.0
        self._bg_eeg_cache: Dict[str, Any] = {
            "eeg_enabled": True,
            "work_mins": 35,
            "probe_st": None,
            "eeg_sum": {"nfb_count": 0, "nfb_minutes": 0, "micro_cues": 0, "recovered_breaks": 0, "hard_breaks": 0},
            "retro": {},
        }

    def is_alive(self) -> bool:
        return bool(self.win and self.win.winfo_exists())

    def refresh_and_focus(self) -> None:
        if not self.is_alive():
            return
        self._render_content()
        assert self.win is not None
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def show(self) -> None:
        self.win = tk.Toplevel(self.parent)
        self.win.title("Work Health · 首周生理节律筑基看板")
        self.win.configure(bg=C.BG_ROOT)
        w, h = 1040, 770
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        self.win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        self.win.minsize(960, 720)
        self.win.protocol("WM_DELETE_WINDOW", self._on_close)

        self.body_frame = tk.Frame(self.win, bg=C.BG_ROOT, padx=28, pady=16)
        self.body_frame.pack(fill=tk.BOTH, expand=True)

        self._render_content()
        self._schedule_eeg_refresh()

    def _on_close(self) -> None:
        self._closed = True
        if self._eeg_refresh_job and self.win:
            try:
                self.win.after_cancel(self._eeg_refresh_job)
            except tk.TclError:
                pass
            self._eeg_refresh_job = None
        if self.win:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None

    def _schedule_eeg_refresh(self) -> None:
        if self._closed or not self.is_alive() or not self.win:
            return
        if self._eeg_refresh_job:
            try:
                self.win.after_cancel(self._eeg_refresh_job)
            except tk.TclError:
                pass
        self._eeg_refresh_job = self.win.after(3000, self._tick_eeg_bar_refresh)

    def _tick_eeg_bar_refresh(self) -> None:
        self._eeg_refresh_job = None
        if self._closed or not self.is_alive() or not self._eeg_bar_host or not self._eeg_bar_host.winfo_exists():
            return
        self._apply_eeg_bar_inplace()
        self._refresh_live_pill()
        self._trigger_async_eeg_io_refresh(force=False)
        self._schedule_eeg_refresh()

    def _trigger_async_eeg_io_refresh(self, force: bool = False) -> None:
        """将磁盘 JSONL 扫描与 UDP 9198 探测移至后台守护线程（15 秒节流），彻底消除主线程卡顿。"""
        now_m = time.monotonic()
        with self._bg_lock:
            if self._closed or self._bg_fetching:
                return
            if not force and (now_m - self._bg_last_fetch_ts) < 15.0:
                return
            self._bg_fetching = True

        live_online_hint = False
        if self.eeg_listener is not None:
            try:
                live_online_hint = bool(self.eeg_listener.get_live_status().get("online", False))
            except Exception:
                live_online_hint = False

        def _worker() -> None:
            try:
                cfg = self.repo.load_config()
                eeg_cfg = cfg.get("eeg", {})
                eeg_enabled = bool(eeg_cfg.get("enabled", True))
                sdk_root = str(eeg_cfg.get("sdk_root", r"X:\eeg\eeg_alg_sdk"))
                udp_host = str(eeg_cfg.get("udp_host", "127.0.0.1"))
                ctrl_port = int(eeg_cfg.get("ctrl_port", 9198))
                work_mins = int(cfg.get("stretch", {}).get("work_minutes", 35))

                probe_st = None
                if eeg_enabled and not live_online_hint:
                    live_9198 = query_eeg_sentinel_status(
                        minutes=0.0, host=udp_host, ctrl_port=ctrl_port, timeout=0.08
                    )
                    if isinstance(live_9198, dict) and live_9198.get("state"):
                        st_str = str(live_9198.get("state") or "idle")
                        probe_st = {
                            "online": True,
                            "wearing_active": bool(live_9198.get("ble_active")) and (st_str in WEARING_ACTIVE_STATES),
                            "state": st_str,
                            "state_label": EEG_STATE_LABELS.get(st_str, st_str),
                            "strain": float(live_9198.get("strain_score", 0.0) or 0.0),
                        }

                eeg_sum = read_today_eeg_summary(sdk_root=sdk_root)
                retro = get_recent_eeg_retrospective(
                    sdk_root=sdk_root,
                    minutes=15.0,
                    host=udp_host,
                    ctrl_port=ctrl_port,
                    prefer_live=bool(live_online_hint or (probe_st and probe_st.get("online"))),
                )
                with self._bg_lock:
                    self._bg_eeg_cache = {
                        "eeg_enabled": eeg_enabled,
                        "work_mins": work_mins,
                        "probe_st": probe_st,
                        "eeg_sum": eeg_sum,
                        "retro": retro,
                    }
                    self._bg_last_fetch_ts = time.monotonic()
            except Exception:
                pass
            finally:
                with self._bg_lock:
                    self._bg_fetching = False

        threading.Thread(target=_worker, daemon=True, name="DashboardEegIo").start()

    def _refresh_live_pill(self) -> None:
        if not self._live_pill_lbl or not self._live_pill_lbl.winfo_exists():
            return
        if self.get_status_snapshot is None:
            return
        try:
            snap = self.get_status_snapshot()
        except Exception:
            return
        mins, secs = divmod(int(snap.get("work_remaining_sec", 0)), 60)
        if snap.get("manual_paused"):
            st_txt = "⏸️ 久坐计时已暂停"
        else:
            st_txt = f"⏱ 距下次拉伸 {mins:02d}:{secs:02d}"
        nap_txt = "☁️ 今日已午休" if snap.get("nap_completed") else "☁️ 午休待开启"
        resets_left = max(0, 3 - int(snap.get("emergency_resets_used", 0)))
        jobs_pending = int(snap.get("jobs_pending", 0))
        jobs_running = int(snap.get("jobs_running", 0))
        extra_parts = [st_txt, nap_txt, f"急救余 {resets_left}/3"]
        if jobs_running > 0:
            extra_parts.insert(0, f"🦉 运行中 {jobs_running}")
        if jobs_pending > 0:
            extra_parts.insert(0, f"📥 待拍板 {jobs_pending}")
        self._live_pill_lbl.configure(text="   ·   ".join(extra_parts))

    def _render_content(self) -> None:
        if not self.body_frame:
            return
        for child in self.body_frame.winfo_children():
            child.destroy()

        summary = self.repo.get_recent_summary(days_count=7)
        cur_week = summary["current_week"]
        stage_meta = MONTH1_STAGE_META.get(cur_week, MONTH1_STAGE_META[1])

        self._build_month_roadmap(self.body_frame, cur_week, stage_meta)
        self._build_sleep_protocol_strip(self.body_frame, summary)
        self._build_eeg_sentinel_bar(self.body_frame)
        self._build_kpi_cards(self.body_frame, summary)
        self._build_7day_matrix(self.body_frame, summary)
        self._build_footer_actions(self.body_frame, summary)

    def _build_month_roadmap(self, parent: tk.Frame, cur_week: int, stage_meta: dict) -> None:
        head = tk.Frame(parent, bg=C.BG_ROOT)
        head.pack(fill=tk.X, pady=(0, 10))

        tk.Label(
            head,
            text=f"🧭 {stage_meta['title']}",
            font=F.H1,
            fg=C.FG_MAIN,
            bg=C.BG_ROOT,
        ).pack(side=tk.LEFT)

        tk.Label(
            head,
            text=stage_meta["subtitle"],
            font=F.BODY,
            fg=C.ACCENT_BRIGHT,
            bg=C.BG_ROOT,
        ).pack(side=tk.LEFT, padx=(16, 0))

        self._live_pill_lbl = tk.Label(
            head,
            text="",
            font=F.SMALL,
            fg=C.CYAN,
            bg=C.BG_ROOT,
        )
        self._live_pill_lbl.pack(side=tk.RIGHT)
        self._refresh_live_pill()

        stage_bar = tk.Frame(parent, bg=C.BG_CARD, padx=14, pady=8, highlightbackground=C.BORDER, highlightthickness=1)
        stage_bar.pack(fill=tk.X, pady=(0, 12))

        labels = [
            (1, "第1周 · 整觉与拉伸"),
            (2, "第2周 · 体征趋势"),
            (3, "第3周 · 专注诚实"),
            (4, "第4周 · 价值信条"),
        ]
        for wk, text in labels:
            is_cur = wk == cur_week
            fg = "#041c13" if is_cur else (C.ACCENT if wk < cur_week else C.FG_MUTED)
            bg = C.ACCENT_BRIGHT if is_cur else C.BG_STEP_IDLE
            prefix = "● " if is_cur else ("✓ " if wk < cur_week else "🔒 ")
            tk.Label(
                stage_bar,
                text=f" {prefix}{text} ",
                font=F.SMALL,
                fg=fg,
                bg=bg,
                padx=8,
                pady=3,
            ).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=4)

    def _build_sleep_protocol_strip(self, parent: tk.Frame, summary: dict) -> None:
        """血压双峰友好 · 全天 24 小时 6 站动态节律条（自动高亮此刻时段 + 护血管工作强度导航）。"""
        strip = tk.Frame(
            parent,
            bg="#0e1e29",
            highlightbackground=C.CYAN,
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        strip.pack(fill=tk.X, pady=(0, 12))

        now_t = datetime.now().time()
        nap_start_t = parse_hhmm(summary.get("nap_start_time", "12:45"), dt_time(12, 45))
        nap_end_t = parse_hhmm(summary.get("nap_window_end", "13:55"), dt_time(13, 55))
        bp_relief_str = str(summary.get("bp_relief_time", "16:45"))
        bp_relief_t = parse_hhmm(bp_relief_str, dt_time(16, 45))
        ai_prep_str = str(summary.get("ai_prep_time", "19:30"))
        ai_prep_t = parse_hhmm(ai_prep_str, dt_time(19, 30))
        dawn_end_t = parse_hhmm(summary.get("curfew_end", "06:00"), dt_time(6, 0))

        # 按「06:00派AI+晨峰散步 ➔ 09:30验AI成果+攻坚 ➔ 12:45午休 ➔ 14:00稳态推进 ➔ 16:45降压操+降档 ➔ 19:30拟AI单·脱屏整觉」切分
        if now_t < dawn_end_t or now_t >= ai_prep_t:
            cur_phase = 5
        elif now_t >= bp_relief_t:
            cur_phase = 4
        elif now_t >= nap_end_t:
            cur_phase = 3
        elif now_t >= nap_start_t:
            cur_phase = 2
        elif now_t >= dt_time(9, 30):
            cur_phase = 1
        else:
            cur_phase = 0

        today_item = summary["history"][-1]
        nap_tag = "✓已午休" if today_item.get("nap_completed") else f"{summary.get('nap_start_time', '12:45')} 午休{summary.get('nap_duration_minutes', 20)}m"
        nodes = [
            ("🌅 06:00 派AI+晨峰散步", C.AMBER),
            ("⚡ 09:30 验AI成果+攻坚", C.ACCENT_BRIGHT),
            (f"☁️ {nap_tag}", NP.INDIGO_SOFT),
            ("🌿 14:00 稳态推进", C.ACCENT_BRIGHT),
            (f"💓 {bp_relief_str} 降压操+降档", C.AMBER),
            (f"🤖 {ai_prep_str} 拟AI单·整觉", C.CYAN),
        ]

        phase_guides = [
            "🌅 晨峰零动脑护血管：起床一键复制昨晚拟好的 AI 派单让它干活，自己去户外平路散步，绝不在晨峰烧脑",
            "⚡ 09:30 黄金稳态窗：晨峰已退、血管最稳！坐回电脑直接验收 AI 成果并集中攻克核心难题（保持 35m 拉伸）",
            "☁️ 午后降压低谷：午餐随餐服 Q10+牛磺酸多维，建议开启 20 分钟黄金午休，14:15 前醒来护夜睡",
            "🌿 下午稳态窗：午休回血完毕，适合推进常规联调与验证，准备迎接傍晚降压松解",
            f"💓 傍晚血压小峰：{bp_relief_str} 起身做 3 分钟靠墙浅蹲/迷走握拳血管减压操，17:30 后不新开烧脑硬坑",
            f"🤖 晚间错峰备单：{ai_prep_str} 花 10m 与 AI 拟好明早 06:00 派单 ➔ {summary['calm_time']} 茶氨酸 ➔ {summary['bath_time']} 泡脚 ➔ {summary['wind_down_time']} 镁+纸书 ➔ {summary['target_bedtime']} 整觉",
        ]

        row = tk.Frame(strip, bg="#0e1e29")
        row.pack(fill=tk.X)
        for idx, (txt, active_bg) in enumerate(nodes):
            is_now = idx == cur_phase
            if is_now:
                bg = active_bg
                fg = "#041c13"
                prefix = "▶ "
            elif idx < cur_phase:
                bg = C.BG_STEP_IDLE
                fg = C.ACCENT
                prefix = "✓ "
            else:
                bg = C.BG_CARD
                fg = C.FG_MUTED
                prefix = ""
            tk.Label(
                row,
                text=f" {prefix}{txt} ",
                font=F.SMALL,
                fg=fg,
                bg=bg,
                padx=5,
                pady=3,
            ).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)

        tk.Label(
            strip,
            text=phase_guides[cur_phase],
            font=F.SMALL,
            fg=C.FG_MAIN,
            bg="#0e1e29",
        ).pack(anchor="w", pady=(6, 0))

        has_next_ai = bool(str(summary.get("today_ai_plan", "") or "").strip())
        ai_badge = "🤖 明早06:00派单：✓已备妥" if has_next_ai else f"🤖 明早06:00派单：待 {ai_prep_str} 拟定"
        sub_txt = (
            f"{ai_badge}  |  💊 午间随餐 Q10+牛磺酸多维  |  "
            f"{summary['calm_time']} 茶氨酸 ➔ "
            f"{summary['bath_time']} 泡脚+颂钵 ➔ "
            f"{summary['wind_down_time']} 甘氨酸镁(1-2粒)+纸书 ➔ {summary['target_bedtime']} 整觉"
        )
        tk.Label(
            strip,
            text=sub_txt,
            font=F.SMALL,
            fg=C.FG_SUB,
            bg="#0e1e29",
        ).pack(anchor="w", pady=(3, 0))

    def _build_eeg_sentinel_bar(self, parent: tk.Frame) -> None:
        """一次性构建脑电哨兵状态条固定控件骨架，后续仅原地 .configure() 刷新（零闪烁、不丢按钮点击）。"""
        self._eeg_bar_host = tk.Frame(parent, bg=C.BG_ROOT)
        self._eeg_bar_host.pack(fill=tk.X, pady=(0, 10))

        bar = tk.Frame(
            self._eeg_bar_host,
            bg=C.BG_CARD,
            highlightbackground=C.BORDER,
            highlightthickness=1,
            padx=14,
            pady=7,
        )
        bar.pack(fill=tk.X)
        self._eeg_bar_frame = bar

        top_row = tk.Frame(bar, bg=C.BG_CARD)
        top_row.pack(fill=tk.X)
        self._eeg_top_row = top_row

        self._eeg_left_lbl = tk.Label(
            top_row,
            text="",
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_CARD,
        )
        self._eeg_left_lbl.pack(side=tk.LEFT)

        tk.Button(
            top_row,
            text="📈 近15m回溯",
            command=self._open_eeg_retro_dialog,
            font=F.SMALL,
            fg=C.CYAN,
            bg=C.BG_STEP_IDLE,
            activebackground=C.BG_HOVER,
            activeforeground=C.FG_MAIN,
            relief="flat",
            padx=8,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(10, 0))

        self._eeg_right_lbl = tk.Label(
            top_row,
            text="",
            font=F.SMALL,
            fg=C.FG_MUTED,
            bg=C.BG_CARD,
        )
        self._eeg_right_lbl.pack(side=tk.RIGHT)

        self._eeg_retro_lbl = tk.Label(
            bar,
            text="",
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_CARD,
        )

        # 用当前内存状态秒级渲染，同时异步拉取磁盘汇总与 9198 探测（不阻塞 UI 开窗）
        cfg = self.repo.load_config()
        with self._bg_lock:
            self._bg_eeg_cache["eeg_enabled"] = bool(cfg.get("eeg", {}).get("enabled", True))
            self._bg_eeg_cache["work_mins"] = int(cfg.get("stretch", {}).get("work_minutes", 35))
        self._apply_eeg_bar_inplace()
        self._trigger_async_eeg_io_refresh(force=True)

    def _apply_eeg_bar_inplace(self) -> None:
        """纯内存 O(1) 原地刷新脑电状态条，严禁销毁重建子控件，耗时 < 0.5ms。"""
        if not self._eeg_bar_frame or not self._eeg_bar_frame.winfo_exists():
            return

        with self._bg_lock:
            cache = dict(self._bg_eeg_cache)

        eeg_enabled = bool(cache.get("eeg_enabled", True))
        work_mins = int(cache.get("work_mins", 35))
        eeg_sum = cache.get("eeg_sum") or {"nfb_count": 0, "nfb_minutes": 0, "micro_cues": 0, "recovered_breaks": 0, "hard_breaks": 0}
        retro = cache.get("retro") or {}
        probe_st = cache.get("probe_st")

        if self.eeg_listener is not None:
            self.eeg_listener.poll()
            eeg_st = self.eeg_listener.get_live_status()
        else:
            eeg_st = {
                "online": False,
                "wearing_active": False,
                "state": "offline",
                "state_label": "待机离线",
                "strain": 0.0,
            }

        if eeg_enabled and not eeg_st.get("online") and isinstance(probe_st, dict) and probe_st.get("online"):
            eeg_st = probe_st

        if eeg_st.get("wearing_active"):
            is_red = eeg_st.get("state") == "cooling_recovery"
            bar_bg = "#2a1418" if is_red else "#0d221c"
            border_col = C.DANGER if is_red else C.ACCENT_BRIGHT
            fg_col = C.DANGER if is_red else C.ACCENT_BRIGHT
            left_txt = (
                f"🧠 头环佩戴接管中：{eeg_st['state_label']} · 紧绷度 {eeg_st['strain']:.1f}"
            )
        elif eeg_st.get("online"):
            bar_bg = C.BG_CARD
            border_col = C.BORDER
            fg_col = C.FG_SUB
            left_txt = (
                f"🧠 头环已摘下({eeg_st['state_label']}) · 已解耦切回 {work_mins}m 常规计时"
            )
        elif not eeg_enabled:
            bar_bg = C.BG_CARD
            border_col = C.BORDER
            fg_col = C.FG_MUTED
            left_txt = f"🧠 脑电接管已关闭 · 独立运行 {work_mins}m 常规计时"
        else:
            bar_bg = C.BG_CARD
            border_col = C.BORDER
            fg_col = C.FG_SUB
            left_txt = f"🧠 脑电哨兵待机未开启 · 独立运行 {work_mins}m 常规计时"

        right_txt = (
            f"今日脑电：静息 {eeg_sum['nfb_count']}场({eeg_sum['nfb_minutes']}m) · "
            f"微提醒 {eeg_sum['micro_cues']} · 灭火 {eeg_sum['recovered_breaks']}/{eeg_sum['hard_breaks']}"
        )

        self._eeg_bar_frame.configure(bg=bar_bg, highlightbackground=border_col)
        if self._eeg_top_row and self._eeg_top_row.winfo_exists():
            self._eeg_top_row.configure(bg=bar_bg)
        if self._eeg_left_lbl and self._eeg_left_lbl.winfo_exists():
            self._eeg_left_lbl.configure(text=left_txt, fg=fg_col, bg=bar_bg)
        if self._eeg_right_lbl and self._eeg_right_lbl.winfo_exists():
            self._eeg_right_lbl.configure(text=right_txt, bg=bar_bg)

        if self._eeg_retro_lbl and self._eeg_retro_lbl.winfo_exists():
            if int(retro.get("sample_count", 0) or 0) > 0 and float(retro.get("worn_seconds", 0.0) or 0.0) > 0.0:
                worn_m = float(retro.get("worn_seconds", 0.0) or 0.0) / 60.0
                retro_line = (
                    f"📊 近15m轨迹(佩戴 {worn_m:.1f}m)："
                    f"紧绷 {float(retro.get('start_strain', 0.0)):.0f}➔{float(retro.get('end_strain', 0.0)):.0f}"
                    f"(峰{float(retro.get('peak_strain', 0.0)):.0f}/均{float(retro.get('mean_strain', 0.0)):.0f}) · "
                    f"α={float(retro.get('mean_alpha', 0.0)):.1f}% β={float(retro.get('mean_beta', 0.0)):.1f}% "
                    f"γ={float(retro.get('mean_gamma', 0.0)):.1f}% · "
                    f"松弛比 {float(retro.get('mean_calm_ratio', 0.0)):.2f} · "
                    f"体动 {float(retro.get('motion_active_pct', 0.0)):.0f}%"
                )
                self._eeg_retro_lbl.configure(text=retro_line, bg=bar_bg)
                if not self._eeg_retro_lbl.winfo_ismapped():
                    self._eeg_retro_lbl.pack(anchor="w", pady=(4, 0))
            else:
                if self._eeg_retro_lbl.winfo_ismapped():
                    self._eeg_retro_lbl.pack_forget()

    def _open_eeg_retro_dialog(self) -> None:
        if not self.win:
            return
        if self._retro_dlg is not None and self._retro_dlg.winfo_exists():
            self._retro_dlg.deiconify()
            self._retro_dlg.lift()
            self._retro_dlg.focus_force()
            return
        cfg = self.repo.load_config()
        eeg_cfg = cfg.get("eeg", {})
        sdk_root = str(eeg_cfg.get("sdk_root", r"X:\eeg\eeg_alg_sdk"))
        host = str(eeg_cfg.get("udp_host", "127.0.0.1"))
        ctrl_port = int(eeg_cfg.get("ctrl_port", 9198))

        dlg = tk.Toplevel(self.win)
        self._retro_dlg = dlg
        dlg.title("📈 近 15 分钟脑电与体动连续回溯")
        dlg.configure(bg=C.BG_ROOT)
        w, h = 720, 460
        sw = dlg.winfo_screenwidth()
        sh = dlg.winfo_screenheight()
        dlg.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        dlg.minsize(640, 380)

        box = tk.Frame(dlg, bg=C.BG_ROOT, padx=20, pady=16)
        box.pack(fill=tk.BOTH, expand=True)

        hdr = tk.Frame(box, bg=C.BG_ROOT)
        hdr.pack(fill=tk.X, pady=(0, 10))
        tk.Label(
            hdr,
            text="📈 近 15 分钟连续脑电行车记录仪（每 10 秒落盘聚合）",
            font=F.H3,
            fg=C.ACCENT_BRIGHT,
            bg=C.BG_ROOT,
        ).pack(side=tk.LEFT)

        summary_lbl = tk.Label(
            box,
            text="",
            font=F.BODY,
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
            highlightbackground=C.BORDER,
            highlightthickness=1,
            padx=14,
            pady=10,
            justify="left",
            anchor="w",
        )
        summary_lbl.pack(fill=tk.X, pady=(0, 10))

        txt_box = tk.Text(
            box,
            font=("Consolas", 10),
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
            relief="flat",
            highlightbackground=C.BORDER,
            highlightthickness=1,
            padx=12,
            pady=10,
            state="disabled",
        )
        txt_box.pack(fill=tk.BOTH, expand=True)

        def _populate() -> None:
            data = get_recent_eeg_retrospective(
                sdk_root=sdk_root,
                minutes=15.0,
                host=host,
                ctrl_port=ctrl_port,
                prefer_live=True,
            )
            cnt = int(data.get("sample_count", 0) or 0)
            if cnt <= 0:
                summary_lbl.configure(
                    text="最近 15 分钟暂无头环佩戴遥测记录（佩戴头环并开启独立哨兵后每 10 秒自动记录）。"
                )
                lines = ["（无逐分钟切片数据）"]
            else:
                worn_s = float(data.get("worn_seconds", 0.0) or 0.0)
                summary_lbl.configure(
                    text=(
                        f"样本 {cnt} 帧（有效佩戴 {worn_s:.0f}s / {worn_s / 60.0:.1f}m）  |  "
                        f"均SQI {float(data.get('mean_sqi', 0.0)):.1f}  |  "
                        f"体动占比 {float(data.get('motion_active_pct', 0.0)):.1f}%\n"
                        f"紧绷轨迹：{float(data.get('start_strain', 0.0)):.1f} ➔ {float(data.get('end_strain', 0.0)):.1f}"
                        f"（峰值 {float(data.get('peak_strain', 0.0)):.1f}，均值 {float(data.get('mean_strain', 0.0)):.1f}）  |  "
                        f"α={float(data.get('mean_alpha', 0.0)):.1f}%  β={float(data.get('mean_beta', 0.0)):.1f}%  "
                        f"γ={float(data.get('mean_gamma', 0.0)):.1f}%  |  松弛比 {float(data.get('mean_calm_ratio', 0.0)):.2f}"
                    )
                )
                lines = [
                    "时间    | SQI   | 体动%  |  α%    β%    γ%  | 松弛比 | 紧绷  | 状态",
                    "-" * 74,
                ]
                for m in data.get("minute_timeline", []):
                    st_raw = str(m.get("state", ""))
                    st_lbl = EEG_STATE_LABELS.get(st_raw, st_raw)
                    lines.append(
                        f"{str(m.get('minute', '')):<7} | "
                        f"{float(m.get('sqi', 0.0)):5.1f} | "
                        f"{float(m.get('motion_pct', 0.0)):5.1f}% | "
                        f"{float(m.get('alpha', 0.0)):4.1f}  "
                        f"{float(m.get('beta', 0.0)):4.1f}  "
                        f"{float(m.get('gamma', 0.0)):4.1f} | "
                        f"{float(m.get('calm_ratio', 0.0)):6.2f} | "
                        f"{float(m.get('strain', 0.0)):5.1f} | {st_lbl}"
                    )
            txt_box.configure(state="normal")
            txt_box.delete("1.0", tk.END)
            txt_box.insert("1.0", "\n".join(lines))
            txt_box.configure(state="disabled")

        tk.Button(
            hdr,
            text="🔄 刷新",
            command=_populate,
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_CARD,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        _populate()

    def _build_kpi_cards(self, parent: tk.Frame, summary: dict) -> None:
        row = tk.Frame(parent, bg=C.BG_ROOT)
        row.pack(fill=tk.X, pady=(0, 14))
        row.grid_columnconfigure((0, 1, 2), weight=1)

        today_item = summary["history"][-1]
        work_mins = int(summary.get("work_minutes", 35))
        nap_done_str = (
            f"已完成 ({today_item.get('nap_duration_minutes', 20)}m)"
            if today_item.get("nap_completed")
            else f"待小憩 ({summary.get('nap_start_time', '12:45')} 提醒)"
        )
        resets_left = max(0, 3 - int(today_item.get("emergency_resets_used", 0)))
        kpis = [
            (
                "🌙 天然睡意锁屏 & 黎明解禁",
                f"{summary['target_bedtime']} ➔ {summary['curfew_end']}",
                f"连续准点整觉：{summary['sleep_streak']} 天 · 今日午休：{nap_done_str}",
                C.AMBER,
            ),
            (
                "🌿 今日爬山互补拉伸",
                f"{today_item['stretch_done']} / {today_item['stretch_target']} 次",
                f"满 {work_mins}m 提前 30s 柔和预告 · 急救重置余 {resets_left}/3",
                C.ACCENT_BRIGHT,
            ),
            (
                "🏆 本周双达标筑基进度",
                f"{summary['dual_achieved_days']} / 7 天",
                "满 5 天双达标即可稳步前移或晋级第 2 周",
                C.CYAN,
            ),
        ]

        for col, (title, val, sub, color) in enumerate(kpis):
            card = tk.Frame(
                row,
                bg=C.BG_CARD,
                highlightbackground=C.BORDER,
                highlightthickness=1,
                padx=18,
                pady=12,
            )
            card.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 8, 0 if col == 2 else 8))

            tk.Label(card, text=title, font=F.SMALL, fg=C.FG_SUB, bg=C.BG_CARD).pack(anchor="w")
            tk.Label(card, text=val, font=F.H2, fg=color, bg=C.BG_CARD).pack(anchor="w", pady=(4, 4))
            tk.Label(card, text=sub, font=F.SMALL, fg=C.FG_MUTED, bg=C.BG_CARD).pack(anchor="w")

    def _build_7day_matrix(self, parent: tk.Frame, summary: dict) -> None:
        matrix = tk.Frame(
            parent,
            bg=C.BG_CARD,
            highlightbackground=C.BORDER,
            highlightthickness=1,
            padx=18,
            pady=14,
        )
        matrix.pack(fill=tk.BOTH, expand=True, pady=(0, 14))

        tk.Label(
            matrix,
            text="📅 最近 7 日「22:00 顺势整觉 × 久坐拉伸」诚实记录矩阵",
            font=F.H3,
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
        ).pack(anchor="w", pady=(0, 12))

        grid = tk.Frame(matrix, bg=C.BG_CARD)
        grid.pack(fill=tk.BOTH, expand=True)
        for col in range(7):
            grid.grid_columnconfigure(col, weight=1)

        for col, item in enumerate(summary["history"]):
            border_col = C.ACCENT_BRIGHT if item["is_today"] else C.BORDER
            cell = tk.Frame(
                grid,
                bg=C.BG_STEP_IDLE,
                highlightbackground=border_col,
                highlightthickness=2 if item["is_today"] else 1,
                padx=8,
                pady=10,
            )
            cell.grid(row=0, column=col, sticky="nsew", padx=4)

            day_tag = "今天" if item["is_today"] else item["weekday"]
            tk.Label(
                cell,
                text=f"{day_tag}\n{item['date'][5:]}",
                font=F.SMALL,
                fg=C.FG_MAIN if item["is_today"] else C.FG_SUB,
                bg=C.BG_STEP_IDLE,
                justify="center",
            ).pack(pady=(0, 8))

            achieved = item["sleep_achieved"]
            tier = item["sleep_tier"]
            if achieved is True:
                s_txt, s_fg = "🌙 准时睡", C.ACCENT_BRIGHT
            elif tier == "slightly_late":
                s_txt, s_fg = "🌙 稍偏晚", C.AMBER
            elif achieved is False:
                s_txt, s_fg = "🦉 熬夜了", C.DANGER
            else:
                s_txt, s_fg = "· 待入睡", C.FG_MUTED

            tk.Label(cell, text=s_txt, font=F.BODY, fg=s_fg, bg=C.BG_STEP_IDLE).pack(pady=3)

            lock_hint = f"锁屏 {item['pc_lock_time'][:5]}" if item["pc_lock_time"] else "尚无锁屏记录"
            tk.Label(cell, text=lock_hint, font=F.SMALL, fg=C.FG_MUTED, bg=C.BG_STEP_IDLE).pack(pady=(0, 8))

            done = item["stretch_done"]
            target = item["stretch_target"]
            st_fg = C.ACCENT_BRIGHT if done >= target else (C.CYAN if done > 0 else C.FG_MUTED)
            tk.Label(
                cell,
                text=f"🌿 拉伸 {done}/{target}",
                font=F.BODY,
                fg=st_fg,
                bg=C.BG_STEP_IDLE,
            ).pack(pady=2)

            nap_ok = bool(item.get("nap_completed", False))
            nap_m = int(item.get("nap_duration_minutes", 0))
            tk.Label(
                cell,
                text=f"☁️ 午休 {nap_m}m" if nap_ok else "· 未记午休",
                font=F.SMALL,
                fg=NP.INDIGO_SOFT if nap_ok else C.FG_MUTED,
                bg=C.BG_STEP_IDLE,
            ).pack(pady=(2, 0))

    def _build_footer_actions(self, parent: tk.Frame, summary: dict) -> None:
        footer = tk.Frame(parent, bg=C.BG_ROOT)
        footer.pack(fill=tk.X)

        tk.Button(
            footer,
            text="🧘 语音拉伸",
            command=self._start_stretch_from_board,
            font=F.BTN_SUB,
            fg="#041c13",
            bg=C.ACCENT_BRIGHT,
            relief="flat",
            padx=14,
            pady=8,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 8))

        if self.on_trigger_bp_relief is not None:
            tk.Button(
                footer,
                text="💓 3分钟血管减压操",
                command=self._start_bp_relief_from_board,
                font=F.BTN_SUB,
                fg="#041c13",
                bg=C.CYAN,
                relief="flat",
                padx=14,
                pady=8,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

        if self.on_open_review_inbox is not None:
            pending_cnt = 0
            running_cnt = 0
            if self.get_status_snapshot is not None:
                try:
                    snap_j = self.get_status_snapshot()
                    pending_cnt = int(snap_j.get("jobs_pending", 0))
                    running_cnt = int(snap_j.get("jobs_running", 0))
                except Exception:
                    pass
            inbox_txt = (
                f"📥 待我确认({pending_cnt})"
                if pending_cnt > 0
                else (f"🦉 守夜中({running_cnt})" if running_cnt > 0 else "📥 待确认(0)")
            )
            tk.Button(
                footer,
                text=inbox_txt,
                command=self._open_review_inbox_from_board,
                font=F.BTN_SUB,
                fg="#041c13" if pending_cnt > 0 else C.CYAN,
                bg=C.CYAN if pending_cnt > 0 else C.BG_CARD,
                relief="flat",
                padx=12,
                pady=8,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

        if self.on_open_memo_manager is not None:
            memo_cnt = 0
            if self.get_status_snapshot is not None:
                try:
                    memo_cnt = int(self.get_status_snapshot().get("memos_active", 0))
                except Exception:
                    pass
            tk.Button(
                footer,
                text=f"⏰ 语音备忘({memo_cnt})",
                command=self._open_memo_manager_from_board,
                font=F.BTN_SUB,
                fg=C.AMBER if memo_cnt > 0 else C.FG_SUB,
                bg=C.BG_CARD,
                relief="flat",
                padx=12,
                pady=8,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

        if self.on_open_ai_planner is not None:
            has_plan = bool(str(summary.get("today_ai_plan", "") or "").strip())
            tk.Button(
                footer,
                text="🤖 AI派单舱(✓已备)" if has_plan else "🤖 明日06:00 AI派单舱",
                command=self._open_ai_planner_from_board,
                font=F.BTN_SUB,
                fg="#1f1202" if has_plan else C.AMBER,
                bg=C.AMBER if has_plan else C.BG_CARD,
                relief="flat",
                padx=14,
                pady=8,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

        if self.on_trigger_nap is not None:
            tk.Button(
                footer,
                text=f"😴 午休({summary.get('nap_duration_minutes', 20)}m)",
                command=self._start_nap_from_board,
                font=F.BTN_SUB,
                fg="#080c17",
                bg=NP.INDIGO_SOFT,
                relief="flat",
                padx=12,
                pady=8,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(
            footer,
            text=f"🌙 预览{summary['target_bedtime']}锁屏",
            command=self._preview_bedtime_from_board,
            font=F.BTN_SUB,
            fg=C.AMBER,
            bg=C.BG_CARD,
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(
            footer,
            text="🌌 盲盒助眠冥想(4套)",
            command=self._play_meditation_from_board,
            font=F.BTN_SUB,
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        ).pack(side=tk.LEFT)

        tk.Button(
            footer,
            text="🔄 刷新",
            command=self._render_content,
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_ROOT,
            relief="flat",
            padx=10,
            pady=8,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

    def _start_stretch_from_board(self) -> None:
        self._on_close()
        self.on_trigger_stretch()

    def _start_bp_relief_from_board(self) -> None:
        self._on_close()
        if self.on_trigger_bp_relief is not None:
            self.on_trigger_bp_relief()

    def _open_ai_planner_from_board(self) -> None:
        if self.on_open_ai_planner is not None:
            self.on_open_ai_planner()

    def _open_review_inbox_from_board(self) -> None:
        if self.on_open_review_inbox is not None:
            self.on_open_review_inbox()

    def _open_memo_manager_from_board(self) -> None:
        if self.on_open_memo_manager is not None:
            self.on_open_memo_manager()

    def _play_meditation_from_board(self) -> None:
        if self.on_play_meditation is not None:
            self.on_play_meditation()
        else:
            self.voice.speak(HEAVY_SCAN_VOICE_SCRIPT, rate_override=-2)

    def _start_nap_from_board(self) -> None:
        self._on_close()
        if self.on_trigger_nap is not None:
            self.on_trigger_nap()

    def _preview_bedtime_from_board(self) -> None:
        self._on_close()
        self.on_trigger_bedtime()
