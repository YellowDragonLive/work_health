"""全屏语音引导久坐拉伸窗口 (Week 1 核心组件)。

特性：
- 专为「每日运动 + 电脑久坐」设计：自动按倒计时三等分切换 3 个拉伸步骤。
- 每次步骤切换自动调用离线中文 TTS 播报动作要领，离开座椅闭眼也能跟练。
- 诚实打卡设计：唯有用户真实起身并点击『我已离开椅子完成拉伸』才点亮今日勋章。
"""

import tkinter as tk
from typing import Any, Callable, Dict, List, Optional

from core.eeg_bridge import EegSentinelListener
from core.media import BgmPlayer, VoiceAnnouncer, pause_external_media
from core.runtime import get_idle_seconds
from ui.nap_window import (
    dismiss_active_bp_prompt,
    dismiss_active_free_rest_toast,
    dismiss_active_nap_prompt,
    dismiss_active_pre_alert,
)
from ui.theme import DayTheme as C, Fonts as F


class StretchSessionWindow:
    """全屏沉浸式分步语音拉伸窗口（支持外部脑电红灯灭火模式与绿区自动销假）。"""

    def __init__(
        self,
        parent: tk.Tk,
        routine: Dict[str, Any],
        duration_sec: int,
        stretch_done: int,
        stretch_target: int,
        target_bedtime: str,
        voice: VoiceAnnouncer,
        bgm: BgmPlayer,
        on_finish: Callable[[bool, str], None],
        on_snooze: Callable[[], None],
        on_emergency_reset: Optional[Callable[[str], None]] = None,
        eeg_listener: Optional[EegSentinelListener] = None,
        is_eeg_firefight: bool = False,
        eeg_retro_15m: Optional[Dict[str, Any]] = None,
        idle_provider: Callable[[], float] = get_idle_seconds,
        quick_snooze_seconds: int = 60,
        emergency_resets_left: int = 0,
        emergency_resets_max: int = 3,
    ):
        self.parent = parent
        self.routine = routine
        self.total_sec = max(15, int(duration_sec))
        self.remaining_sec = self.total_sec
        self.stretch_done = stretch_done
        self.stretch_target = stretch_target
        self.target_bedtime = target_bedtime
        self.voice = voice
        self.bgm = bgm
        self.on_finish = on_finish
        self.on_snooze = on_snooze
        self.on_emergency_reset = on_emergency_reset
        self.eeg_listener = eeg_listener
        self.is_eeg_firefight = bool(is_eeg_firefight)
        self.eeg_retro_15m = eeg_retro_15m if isinstance(eeg_retro_15m, dict) else {}
        self._idle_provider = idle_provider
        self.quick_snooze_seconds = max(15, int(quick_snooze_seconds))
        self.emergency_resets_left = max(0, int(emergency_resets_left))
        self.emergency_resets_max = max(1, int(emergency_resets_max))

        self.win: Optional[tk.Toplevel] = None
        self._closed = False
        self._auto_recovered = False
        self._settled_result: Optional[bool] = None
        self._muted_this_round = False
        self._bgm_muted_only = False
        self._current_step_idx = -1
        self._timer_job: Optional[str] = None
        self._hold_job: Optional[str] = None
        self._hold_elapsed_ms: int = 0
        self._hold_active: bool = False
        self._lbl_emergency_reset: Optional[tk.Label] = None
        self._step_frames: List[tk.Frame] = []
        self._step_badges: List[tk.Label] = []
        self._step_prog_bars: List[tk.Canvas] = []
        self._mid_cue_spoken_steps: set[int] = set()
        self._current_bgm_name: str = ""
        self._last_idle_ok: bool = True
        # 键鼠动作辅助判定统计（跳过开场 5s 推椅起身/切歌缓冲）
        self._hands_off_sec: int = 0
        self._active_input_sec: int = 0

    def show(self) -> None:
        dismiss_active_pre_alert()
        dismiss_active_nap_prompt()
        dismiss_active_bp_prompt()
        dismiss_active_free_rest_toast()
        pause_external_media()
        self._current_bgm_name = self.bgm.play_soft_chime() or ""

        self.win = tk.Toplevel(self.parent)
        self.win.title("久坐语音拉伸")
        self.win.configure(bg=C.BG_ROOT)
        self.win.attributes("-fullscreen", True)
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", lambda: self._close_with_snooze())

        container = tk.Frame(self.win, bg=C.BG_ROOT, padx=64, pady=36)
        container.pack(fill=tk.BOTH, expand=True)

        self._build_top_bar(container)
        self._build_center_stage(container)
        self._build_bottom_controls(container)

        self.win.bind("<Escape>", lambda _e: self._close_with_snooze())

        self.win.lift()
        self.win.focus_force()

        # 立即激活第 0 步并播报开场+第一步语音
        self._activate_step(0, include_intro=True)
        self._tick_countdown()

    def _build_top_bar(self, parent: tk.Frame) -> None:
        bar = tk.Frame(parent, bg=C.BG_ROOT)
        bar.pack(fill=tk.X, pady=(0, 20))

        tk.Label(
            bar,
            text="🌿 Work Health   |   运动互补 · 久坐语音松解",
            font=F.H3,
            fg=C.ACCENT_BRIGHT,
            bg=C.BG_ROOT,
        ).pack(side=tk.LEFT)

        bolts = "⚡" * min(self.stretch_done, self.stretch_target) + "⚪" * max(
            0, self.stretch_target - self.stretch_done
        )
        status_txt = f"今日拉伸：{bolts} ({self.stretch_done}/{self.stretch_target})    🌙 今晚 {self.target_bedtime} 熄灯"
        tk.Label(
            bar,
            text=status_txt,
            font=F.BODY_LG,
            fg=C.FG_SUB,
            bg=C.BG_ROOT,
        ).pack(side=tk.RIGHT)

        tk.Frame(parent, bg=C.BORDER, height=1).pack(fill=tk.X, pady=(0, 24))

    def _build_center_stage(self, parent: tk.Frame) -> None:
        stage = tk.Frame(parent, bg=C.BG_ROOT)
        stage.pack(fill=tk.BOTH, expand=True)
        stage.grid_columnconfigure(0, weight=3)
        stage.grid_columnconfigure(1, weight=2)
        stage.grid_rowconfigure(0, weight=1)

        # 左侧：本轮分步拉伸动作卡片列
        left_card = tk.Frame(
            stage,
            bg=C.BG_CARD,
            highlightbackground=C.BORDER,
            highlightthickness=1,
            padx=36,
            pady=28,
        )
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 20))

        header_row = tk.Frame(left_card, bg=C.BG_CARD)
        header_row.pack(fill=tk.X, pady=(0, 8))

        tk.Label(
            header_row,
            text=self.routine["title"],
            font=F.H1,
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
        ).pack(side=tk.LEFT)

        tag_lbl = tk.Label(
            header_row,
            text=f"  {self.routine['tag']}  ",
            font=F.SMALL,
            fg=C.BG_ROOT,
            bg=C.ACCENT,
            padx=8,
            pady=3,
        )
        tag_lbl.pack(side=tk.LEFT, padx=(16, 0))

        # 语音控制小按钮组
        voice_ctrl = tk.Frame(header_row, bg=C.BG_CARD)
        voice_ctrl.pack(side=tk.RIGHT)

        tk.Button(
            voice_ctrl,
            text="🔊 重听本步",
            command=self._replay_current_step_voice,
            font=F.SMALL,
            fg=C.ACCENT_BRIGHT,
            bg=C.BG_STEP_IDLE,
            activebackground=C.BG_HOVER,
            activeforeground=C.FG_MAIN,
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 6))

        self.btn_bgm_toggle = tk.Button(
            voice_ctrl,
            text="🎵 音乐:开",
            command=self._toggle_bgm_only,
            font=F.SMALL,
            fg=C.CYAN,
            bg=C.BG_STEP_IDLE,
            activebackground=C.BG_HOVER,
            activeforeground=C.FG_MAIN,
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.btn_bgm_toggle.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_mute = tk.Button(
            voice_ctrl,
            text="🔇 全静音",
            command=self._toggle_round_mute,
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_STEP_IDLE,
            activebackground=C.BG_HOVER,
            activeforeground=C.FG_MAIN,
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.btn_mute.pack(side=tk.LEFT)

        tk.Label(
            left_card,
            text="💡 无需盯屏：推开椅子闭眼跟听即可（教练开口时背景乐会自动轻压避让，绝不盖过人声）",
            font=F.BODY,
            fg=C.CYAN,
            bg=C.BG_CARD,
        ).pack(anchor="w", pady=(0, 18))

        steps = self.routine.get("steps", [])
        for idx, step in enumerate(steps):
            s_frame = tk.Frame(
                left_card,
                bg=C.BG_STEP_IDLE,
                highlightbackground=C.BORDER,
                highlightthickness=1,
                padx=22,
                pady=14,
            )
            s_frame.pack(fill=tk.X, pady=8)

            top_s = tk.Frame(s_frame, bg=C.BG_STEP_IDLE)
            top_s.pack(fill=tk.X)

            title_lbl = tk.Label(
                top_s,
                text=step["name"],
                font=F.STEP_TITLE,
                fg=C.FG_MAIN,
                bg=C.BG_STEP_IDLE,
            )
            title_lbl.pack(side=tk.LEFT)

            badge = tk.Label(
                top_s,
                text="等待中",
                font=F.SMALL,
                fg=C.FG_MUTED,
                bg=C.BG_STEP_IDLE,
            )
            badge.pack(side=tk.RIGHT)

            detail_lbl = tk.Label(
                s_frame,
                text=step["detail"],
                font=F.BODY_LG,
                fg=C.FG_SUB,
                bg=C.BG_STEP_IDLE,
                wraplength=680,
                justify="left",
            )
            detail_lbl.pack(anchor="w", pady=(8, 10))

            # 步骤内精细进度条（双边动作自带 50% 换边刻度点）
            prog = tk.Canvas(
                s_frame,
                height=5,
                bg=C.BG_ROOT,
                highlightthickness=0,
            )
            prog.pack(fill=tk.X)

            s_frame._children_labels = (top_s, title_lbl, badge, detail_lbl)  # type: ignore[attr-defined]
            self._step_frames.append(s_frame)
            self._step_badges.append(badge)
            self._step_prog_bars.append(prog)

        # 右侧：大号环形进度倒计时
        right_card = tk.Frame(
            stage,
            bg=C.BG_CARD,
            highlightbackground=C.BORDER,
            highlightthickness=1,
            padx=28,
            pady=28,
        )
        right_card.grid(row=0, column=1, sticky="nsew")

        tk.Label(
            right_card,
            text="本轮松解倒计时",
            font=F.H2,
            fg=C.FG_SUB,
            bg=C.BG_CARD,
        ).pack(pady=(12, 16))

        self.ring_canvas = tk.Canvas(
            right_card,
            width=240,
            height=240,
            bg=C.BG_CARD,
            highlightthickness=0,
        )
        self.ring_canvas.pack(expand=True)
        self._draw_ring_progress()

        self.lbl_step_hint = tk.Label(
            right_card,
            text="正在播报第 1 步动作引导...",
            font=F.BODY_LG,
            fg=C.ACCENT_BRIGHT,
            bg=C.BG_CARD,
        )
        self.lbl_step_hint.pack(pady=(10, 4))

        self.lbl_sensor_hint = tk.Label(
            right_card,
            text="✋ 离键鼠自动感应已就绪",
            font=F.SMALL,
            fg=C.FG_MUTED,
            bg=C.BG_CARD,
        )
        self.lbl_sensor_hint.pack(pady=(0, 6))

        self.lbl_eeg_live = tk.Label(
            right_card,
            text="",
            font=F.SMALL,
            fg=C.CYAN,
            bg=C.BG_CARD,
        )
        self.lbl_eeg_live.pack(pady=(0, 6))

        retro_txt = self._format_eeg_retro_text()
        self.lbl_eeg_retro = tk.Label(
            right_card,
            text=retro_txt,
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_CARD,
            justify="center",
        )
        if retro_txt:
            self.lbl_eeg_retro.pack(pady=(0, 8))

        # 本轮惊喜原声盲盒彩蛋条 + 音量微调 + 一键再抽一首
        bgm_row = tk.Frame(right_card, bg=C.BG_CARD)
        bgm_row.pack(fill=tk.X, pady=(6, 0))
        self.lbl_bgm_surprise = tk.Label(
            bgm_row,
            text=f"🎵 惊喜原声：{self._current_bgm_name}" if self._current_bgm_name else "",
            font=F.SMALL,
            fg=C.AMBER,
            bg=C.BG_CARD,
            wraplength=220,
            justify="left",
        )
        self.lbl_bgm_surprise.pack(side=tk.LEFT)
        if self._current_bgm_name:
            tk.Button(
                bgm_row,
                text="🔀",
                command=self._reroll_surprise_bgm,
                font=F.SMALL,
                fg=C.CYAN,
                bg=C.BG_STEP_IDLE,
                activebackground=C.BG_HOVER,
                activeforeground=C.FG_MAIN,
                relief="flat",
                padx=7,
                pady=2,
                cursor="hand2",
            ).pack(side=tk.RIGHT, padx=(4, 0))
            tk.Button(
                bgm_row,
                text="🔊",
                command=lambda: self._nudge_bgm_volume(+0.04),
                font=F.SMALL,
                fg=C.FG_SUB,
                bg=C.BG_STEP_IDLE,
                activebackground=C.BG_HOVER,
                activeforeground=C.FG_MAIN,
                relief="flat",
                padx=6,
                pady=2,
                cursor="hand2",
            ).pack(side=tk.RIGHT, padx=(4, 0))
            tk.Button(
                bgm_row,
                text="🔉",
                command=lambda: self._nudge_bgm_volume(-0.04),
                font=F.SMALL,
                fg=C.FG_SUB,
                bg=C.BG_STEP_IDLE,
                activebackground=C.BG_HOVER,
                activeforeground=C.FG_MAIN,
                relief="flat",
                padx=6,
                pady=2,
                cursor="hand2",
            ).pack(side=tk.RIGHT)

    def _nudge_bgm_volume(self, delta: float) -> None:
        if self._bgm_muted_only:
            self._toggle_bgm_only()
        new_vol = self.bgm.adjust_daytime_volume(delta)
        if hasattr(self, "lbl_sensor_hint"):
            self.lbl_sensor_hint.configure(
                text=f"🎵 背景原声音量 {int(round(new_vol * 100))}%（播报时自动压低至 18%）",
                fg=C.CYAN,
            )

    def _toggle_bgm_only(self) -> None:
        self._bgm_muted_only = not self._bgm_muted_only
        if self._bgm_muted_only:
            self.bgm.stop()
            if hasattr(self, "btn_bgm_toggle"):
                self.btn_bgm_toggle.configure(text="🎵 音乐:关", fg=C.FG_MUTED)
        else:
            self._muted_this_round = False
            if hasattr(self, "btn_mute"):
                self.btn_mute.configure(text="🔇 全静音", fg=C.FG_SUB)
            name = self.bgm.play_soft_chime() or ""
            self._current_bgm_name = name
            if hasattr(self, "lbl_bgm_surprise"):
                self.lbl_bgm_surprise.configure(text=f"🎵 惊喜原声：{name}" if name else "")
            if hasattr(self, "btn_bgm_toggle"):
                self.btn_bgm_toggle.configure(text="🎵 音乐:开", fg=C.CYAN)

    def _reroll_surprise_bgm(self) -> None:
        self._muted_this_round = False
        self._bgm_muted_only = False
        if hasattr(self, "btn_mute"):
            self.btn_mute.configure(text="🔇 全静音", fg=C.FG_SUB)
        if hasattr(self, "btn_bgm_toggle"):
            self.btn_bgm_toggle.configure(text="🎵 音乐:开", fg=C.CYAN)
        name = self.bgm.play_soft_chime() or ""
        self._current_bgm_name = name
        if hasattr(self, "lbl_bgm_surprise"):
            self.lbl_bgm_surprise.configure(text=f"🎵 惊喜原声：{name}" if name else "")

    def _format_eeg_retro_text(self) -> str:
        r = self.eeg_retro_15m
        if not r or int(r.get("sample_count", 0) or 0) <= 0 or float(r.get("worn_seconds", 0.0) or 0.0) <= 0.0:
            return ""
        worn_min = float(r.get("worn_seconds", 0.0) or 0.0) / 60.0
        return (
            f"📊 近15m脑波：紧绷 {float(r.get('start_strain', 0.0)):.0f}➔{float(r.get('end_strain', 0.0)):.0f}"
            f"(峰{float(r.get('peak_strain', 0.0)):.0f}) · α/β松弛 {float(r.get('mean_calm_ratio', 0.0)):.2f}\n"
            f"体动/拉伸占比 {float(r.get('motion_active_pct', 0.0)):.0f}% · 有效佩戴 {worn_min:.1f}m"
        )

    def _build_bottom_controls(self, parent: tk.Frame) -> None:
        bottom = tk.Frame(parent, bg=C.BG_ROOT)
        bottom.pack(fill=tk.X, pady=(26, 0))

        btn_box = tk.Frame(bottom, bg=C.BG_ROOT)
        btn_box.pack()

        tk.Label(
            btn_box,
            text="🌿 无需任何按键：离座跟随语音做完倒计时，自动检测脱手并点亮勋章",
            font=F.SMALL,
            fg=C.ACCENT,
            bg=C.BG_ROOT,
        ).pack(side=tk.LEFT, padx=(0, 24))

        btn_snooze = tk.Button(
            btn_box,
            text=f"⚡  短暂紧急操作，{self.quick_snooze_seconds} 秒后继续拉伸  (Esc)",
            command=self._close_with_snooze,
            font=F.BTN_SUB,
            fg=C.FG_SUB,
            bg=C.BG_CARD,
            activebackground=C.BG_HOVER,
            activeforeground=C.FG_MAIN,
            relief="flat",
            padx=24,
            pady=12,
            cursor="hand2",
        )
        btn_snooze.pack(side=tk.LEFT)

        # 右下角极低调隐身逃生阀：仅在今日剩余急救配额 > 0 时渲染，需长按 3 秒蓄力触发整轮重置
        if self.emergency_resets_left > 0 and self.on_emergency_reset is not None and self.win:
            lbl = tk.Label(
                self.win,
                text=self._emergency_idle_text(),
                font=("Microsoft YaHei UI", 9),
                fg="#2c3e4c",
                bg=C.BG_ROOT,
                padx=8,
                pady=4,
                cursor="hand2",
            )
            lbl.place(relx=1.0, rely=1.0, anchor="se", x=-20, y=-12)
            lbl.bind("<Enter>", self._on_emergency_hover_in)
            lbl.bind("<Leave>", self._on_emergency_leave)
            lbl.bind("<ButtonPress-1>", self._on_emergency_press)
            lbl.bind("<ButtonRelease-1>", self._on_emergency_release)
            self._lbl_emergency_reset = lbl

    def _emergency_idle_text(self) -> str:
        return f"紧急重置 ({self.emergency_resets_left}/{self.emergency_resets_max})"

    def _on_emergency_hover_in(self, _e: Any = None) -> None:
        if self._lbl_emergency_reset and not self._hold_active:
            self._lbl_emergency_reset.configure(fg="#6d8394")

    def _on_emergency_leave(self, _e: Any = None) -> None:
        if self._hold_active:
            self._cancel_emergency_hold(notify_hint=True)
        elif self._lbl_emergency_reset:
            self._lbl_emergency_reset.configure(fg="#2c3e4c")

    def _on_emergency_press(self, _e: Any = None) -> None:
        if self._closed or not self.win or self.emergency_resets_left <= 0:
            return
        if self._hold_job:
            try:
                self.win.after_cancel(self._hold_job)
            except tk.TclError:
                pass
            self._hold_job = None
        self._hold_active = True
        self._hold_elapsed_ms = 0
        self._tick_emergency_hold()

    def _on_emergency_release(self, _e: Any = None) -> None:
        if self._hold_active:
            self._cancel_emergency_hold(notify_hint=True)

    def _tick_emergency_hold(self) -> None:
        if self._closed or not self.win or not self.win.winfo_exists() or not self._hold_active:
            return
        hold_total_ms = 3000
        if self._hold_elapsed_ms >= hold_total_ms:
            self._hold_active = False
            self._hold_job = None
            self._trigger_emergency_reset()
            return
        remain_s = max(0.1, (hold_total_ms - self._hold_elapsed_ms) / 1000.0)
        if self._lbl_emergency_reset:
            self._lbl_emergency_reset.configure(
                text=f"按住确认紧急重置 {remain_s:.1f}s…",
                fg=C.AMBER,
            )
        self._hold_elapsed_ms += 100
        self._hold_job = self.win.after(100, self._tick_emergency_hold)

    def _cancel_emergency_hold(self, notify_hint: bool = False) -> None:
        self._hold_active = False
        self._hold_elapsed_ms = 0
        if self._hold_job and self.win:
            try:
                self.win.after_cancel(self._hold_job)
            except tk.TclError:
                pass
            self._hold_job = None
        if self._lbl_emergency_reset:
            self._lbl_emergency_reset.configure(text=self._emergency_idle_text(), fg="#2c3e4c")
        if notify_hint and hasattr(self, "lbl_step_hint"):
            self.lbl_step_hint.configure(
                text="已取消：需持续按住右下角 3 秒才会紧急重置本轮（不亮勋章）",
                fg=C.FG_SUB,
            )

    def _trigger_emergency_reset(self) -> None:
        if self._closed:
            return
        cb = self.on_emergency_reset
        rid = self.routine["id"]
        self._cleanup_window()
        if cb is not None:
            cb(rid)

    def _draw_ring_progress(self) -> None:
        c = self.ring_canvas
        c.delete("all")
        pad = 20
        size = 240
        c.create_oval(pad, pad, size - pad, size - pad, outline=C.BG_STEP_IDLE, width=12)

        ratio = max(0.0, min(1.0, self.remaining_sec / float(self.total_sec)))
        extent = ratio * 359.9
        c.create_arc(
            pad,
            pad,
            size - pad,
            size - pad,
            start=90,
            extent=-extent,
            style=tk.ARC,
            outline=C.ACCENT_BRIGHT,
            width=12,
        )

        mins, secs = divmod(max(0, self.remaining_sec), 60)
        c.create_text(
            size // 2,
            size // 2 - 8,
            text=f"{mins:02d}:{secs:02d}",
            font=F.TIMER,
            fill=C.FG_MAIN,
        )
        c.create_text(
            size // 2,
            size // 2 + 34,
            text="站立呼吸 · 舒展筋膜",
            font=F.SMALL,
            fill=C.FG_SUB,
        )

    def _activate_step(self, step_idx: int, include_intro: bool = False) -> None:
        steps = self.routine.get("steps", [])
        if not steps or step_idx >= len(steps):
            return
        self._current_step_idx = step_idx

        for idx, frame in enumerate(self._step_frames):
            top_s, title_lbl, badge, detail_lbl = frame._children_labels  # type: ignore[attr-defined]
            if idx == step_idx:
                bg = C.BG_STEP_ACTIVE
                border = C.ACCENT_BRIGHT
                badge_txt = "🔊 当前进行中"
                badge_fg = C.ACCENT_BRIGHT
                title_fg = C.FG_MAIN
            elif idx < step_idx:
                bg = C.BG_STEP_IDLE
                border = C.BORDER
                badge_txt = "✓ 已完成"
                badge_fg = C.ACCENT
                title_fg = C.FG_SUB
            else:
                bg = C.BG_STEP_IDLE
                border = C.BORDER
                badge_txt = "等待中"
                badge_fg = C.FG_MUTED
                title_fg = C.FG_SUB

            frame.configure(bg=bg, highlightbackground=border)
            top_s.configure(bg=bg)
            title_lbl.configure(bg=bg, fg=title_fg)
            badge.configure(bg=bg, text=badge_txt, fg=badge_fg)
            detail_lbl.configure(bg=bg)

        if hasattr(self, "lbl_step_hint"):
            self.lbl_step_hint.configure(text=f"当前进行：第 {step_idx + 1} / {len(steps)} 步")

        if not self._muted_this_round:
            step_voice = steps[step_idx].get("voice", "")
            if include_intro:
                speech = f"{self.routine.get('intro_voice', '')} {step_voice}"
            else:
                speech = step_voice
            self.voice.speak(speech)

    def _replay_current_step_voice(self) -> None:
        steps = self.routine.get("steps", [])
        if 0 <= self._current_step_idx < len(steps):
            self._muted_this_round = False
            self.btn_mute.configure(text="🔇 全静音", fg=C.FG_SUB)
            cur = steps[self._current_step_idx]
            # 若本步已进入后半程（已换边），重听时精准重播后半程指令
            if self._current_step_idx in self._mid_cue_spoken_steps and cur.get("mid_voice"):
                self.voice.speak(cur["mid_voice"])
            else:
                self.voice.speak(cur.get("voice", ""))

    def _toggle_round_mute(self) -> None:
        self._muted_this_round = not self._muted_this_round
        if self._muted_this_round:
            self.voice.stop()
            self.bgm.stop()
            self.btn_mute.configure(text="🔈 已静音(恢复)", fg=C.AMBER)
        else:
            self.btn_mute.configure(text="🔇 全静音", fg=C.FG_SUB)
            if not self._bgm_muted_only:
                self._current_bgm_name = self.bgm.play_soft_chime() or self._current_bgm_name
            self._replay_current_step_voice()

    def _render_step_progress_bars(self, active_idx: int, step_ratio: float) -> None:
        steps = self.routine.get("steps", [])
        for idx, bar in enumerate(self._step_prog_bars):
            try:
                w = max(120, bar.winfo_width())
                h = max(5, bar.winfo_height())
            except tk.TclError:
                continue
            bar.delete("all")
            bar.create_rectangle(0, 0, w, h, fill=C.BG_ROOT, outline="")
            if idx < active_idx:
                bar.create_rectangle(0, 0, w, h, fill=C.ACCENT, outline="")
            elif idx == active_idx:
                fill_w = max(2, int(w * max(0.0, min(1.0, step_ratio))))
                bar.create_rectangle(0, 0, fill_w, h, fill=C.ACCENT_BRIGHT, outline="")
                if idx < len(steps) and steps[idx].get("is_bilateral"):
                    mid_x = w // 2
                    bar.create_rectangle(mid_x - 1, 0, mid_x + 1, h, fill=C.AMBER, outline="")

    def _tick_countdown(self) -> None:
        if self._closed or not self.win or not self.win.winfo_exists():
            return

        self._draw_ring_progress()

        # 仅当外部脑电头环处于佩戴接管态时刷新客观读数；红灯灭火模式下监测到退回绿区自动闭环销假
        # 若中途摘下头环（away）或服务离线，则隐藏读数并按常规倒计时走完
        elapsed = self.total_sec - self.remaining_sec
        # 键鼠动作辅助采样（跳过开场 5s 起身/点换一首缓冲，每秒检测双手是否真正离开键鼠）
        if elapsed >= 5:
            try:
                idle_sec = float(self._idle_provider())
            except Exception:
                idle_sec = 0.0
            if idle_sec >= 2.0:
                self._hands_off_sec += 1
                self._last_idle_ok = True
            else:
                self._active_input_sec += 1
                self._last_idle_ok = False
        if self.eeg_listener is not None:
            self.eeg_listener.poll()
            eeg_st = self.eeg_listener.get_live_status()
            if eeg_st.get("wearing_active"):
                self.lbl_eeg_live.configure(
                    text=f"🧠 外部脑电哨兵：{eeg_st['state_label']} · 紧绷度 {eeg_st['strain']:.1f}",
                    fg=C.ACCENT_BRIGHT if eeg_st["state"] == "flow_green" else C.AMBER,
                )
                if (
                    self.is_eeg_firefight
                    and not self._auto_recovered
                    and elapsed >= 15
                    and eeg_st["state"] == "flow_green"
                ):
                    self._auto_recovered = True
                    self._settled_result = True
                    self.lbl_step_hint.configure(
                        text="✅ 脑电哨兵确认前额紧绷已退回绿区，自动销假完成！",
                        fg=C.ACCENT_BRIGHT,
                    )
                    if not self._muted_this_round:
                        self.voice.speak("脑电哨兵确认你的前额紧绷已退回绿区，物理灭火完成！")
                    self._timer_job = self.win.after(1600, lambda: self._finish_and_close(completed=True, preserve_voice=True))
                    return
            else:
                self.lbl_eeg_live.configure(text="")

        steps = self.routine.get("steps", [])
        if steps:
            step_span = max(1.0, self.total_sec / float(len(steps)))
            target_idx = min(len(steps) - 1, int(elapsed // step_span))
            if target_idx != self._current_step_idx:
                self._activate_step(target_idx, include_intro=False)

            # 半程自动语音报时换边（彻底解放眼睛，无需自己盯倒计时）
            step_elapsed = elapsed - target_idx * step_span
            step_rem_sec = max(0, int(round(step_span - step_elapsed)))
            self._render_step_progress_bars(target_idx, step_elapsed / step_span)
            if hasattr(self, "lbl_sensor_hint") and elapsed >= 5:
                if self._last_idle_ok:
                    self.lbl_sensor_hint.configure(
                        text=f"本步余 {step_rem_sec:02d}s · ✋ 离键鼠拉伸感应正常",
                        fg=C.FG_SUB,
                    )
                else:
                    self.lbl_sensor_hint.configure(
                        text=f"本步余 {step_rem_sec:02d}s · ⌨️ 检测到键鼠操作，请放松起身",
                        fg=C.AMBER,
                    )
            cur_step = steps[target_idx]
            mid_voice = cur_step.get("mid_voice", "")
            if (
                mid_voice
                and target_idx not in self._mid_cue_spoken_steps
                and step_elapsed >= (step_span * 0.5)
            ):
                self._mid_cue_spoken_steps.add(target_idx)
                is_bi = bool(cur_step.get("is_bilateral", False))
                if target_idx < len(self._step_badges):
                    self._step_badges[target_idx].configure(
                        text="🔄 已换边 · 后半程" if is_bi else "🔊 已过半 · 继续保持",
                        fg=C.CYAN if is_bi else C.ACCENT_BRIGHT,
                    )
                if hasattr(self, "lbl_step_hint"):
                    self.lbl_step_hint.configure(
                        text=(
                            f"🔄 第 {target_idx + 1} / {len(steps)} 步已过半：请换另一边（语音已播报）"
                            if is_bi
                            else f"🌿 第 {target_idx + 1} / {len(steps)} 步已过半：保持深呼吸"
                        )
                    )
                if not self._muted_this_round:
                    self.voice.speak(mid_voice)

        if self.remaining_sec <= 0:
            # 倒计时自然走完：结合键鼠脱手率自动判定，离座拉伸直接点亮勋章，副屏持续敲键盘则不冒领
            self._auto_complete_on_countdown_end()
            return

        self.remaining_sec -= 1
        self._timer_job = self.win.after(1000, self._tick_countdown)

    def _compute_hands_off_ratio(self) -> float:
        sampled = self._hands_off_sec + self._active_input_sec
        if sampled <= 0:
            return 1.0
        return self._hands_off_sec / float(sampled)

    def _auto_complete_on_countdown_end(self) -> None:
        if self._closed or not self.win or not self.win.winfo_exists():
            return
        ratio = self._compute_hands_off_ratio()
        pct = int(round(ratio * 100.0))
        hands_off_ok = ratio >= 0.70
        # 一旦进入终点结算态立即锁定结果，后续缓冲期内按 Esc 不再误改判为推迟吞掉勋章
        self._settled_result = hands_off_ok

        if hands_off_ok:
            for frame in self._step_frames:
                top_s, title_lbl, badge, detail_lbl = frame._children_labels  # type: ignore[attr-defined]
                frame.configure(bg=C.BG_STEP_IDLE, highlightbackground=C.BORDER)
                top_s.configure(bg=C.BG_STEP_IDLE)
                title_lbl.configure(bg=C.BG_STEP_IDLE, fg=C.FG_SUB)
                badge.configure(bg=C.BG_STEP_IDLE, text="✓ 已完成", fg=C.ACCENT)
                detail_lbl.configure(bg=C.BG_STEP_IDLE)
            self.lbl_step_hint.configure(
                text=f"✅ 检测到离键鼠带练（脱手 {pct}%），已自动点亮今日勋章！即将进入 25 分钟自由活动…",
                fg=C.ACCENT_BRIGHT,
            )
            if not self._muted_this_round:
                self.voice.speak("本轮十分钟带练完成，已为你点亮勋章，现在进入二十五分钟自由活动时间，去好好放松吧。")
            self._timer_job = self.win.after(2200, lambda: self._finish_and_close(completed=True, preserve_voice=True))
        else:
            self.lbl_step_hint.configure(
                text=f"⚠️ 本轮期间键鼠仍在持续操作（脱手仅 {pct}%），本次记为普通休息，即将返回工作",
                fg=C.AMBER,
            )
            if not self._muted_this_round:
                self.voice.speak("休息时间结束。检测到期间仍在操作键鼠，本次未自动点亮勋章。")
            self._timer_job = self.win.after(3500, lambda: self._finish_and_close(completed=False, preserve_voice=True))

    def _finish_and_close(self, completed: bool, preserve_voice: bool = False) -> None:
        if self._closed:
            return
        self._cleanup_window(stop_voice=not preserve_voice)
        self.on_finish(completed, self.routine["id"])

    def _close_with_snooze(self) -> None:
        if self._closed:
            return
        # 若已完成倒计时结算，缓冲期内按 Esc 直接提前收窗保留既得结果，绝不误判为推迟
        if self._settled_result is not None:
            self._finish_and_close(completed=self._settled_result, preserve_voice=False)
            return
        self._cleanup_window(stop_voice=True)
        self.on_snooze()

    def _cleanup_window(self, stop_voice: bool = True) -> None:
        self._closed = True
        self._hold_active = False
        if self._hold_job and self.win:
            try:
                self.win.after_cancel(self._hold_job)
            except tk.TclError:
                pass
            self._hold_job = None
        if self._timer_job and self.win:
            try:
                self.win.after_cancel(self._timer_job)
            except tk.TclError:
                pass
            self._timer_job = None
        if stop_voice:
            self.voice.stop()
        self.bgm.stop()
        if self.win:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None
