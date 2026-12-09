"""午后黄金小憩（Power Nap / NSDR）与拉伸 30 秒柔和预告胶囊 UI 组件。

业界 UE 原则：
1. 预告不突袭：拉伸前 30 秒在右下角弹出非抢焦点微型胶囊，给大脑体面收尾当前代码/文字。
2. 午休克制邀请：12:45~13:55 弹出柔和邀请卡（绝不粗暴锁屏），20 分钟限时既能降压补能又不进入 N3 透支夜睡。
3. 优雅闭环：关闭任何浮窗同步停播对应语音；午休结束采用极慢温和唤醒语音，绝不惊扰血压。
"""

import tkinter as tk
from typing import Callable, Optional

from core.config import (
    BP_RELIEF_PROMPT_VOICE_SCRIPT,
    FREE_REST_DONE_VOICE_SCRIPT,
    NAP_PROMPT_VOICE_SCRIPT,
    NAP_START_VOICE_SCRIPT,
    NAP_WAKE_VOICE_SCRIPT,
    STRETCH_PRE_ALERT_VOICE_SCRIPT,
)
from core.media import BgmPlayer, VoiceAnnouncer, pause_external_media
from core.meditation_player import MeditationBlindBoxPlayer
from ui.theme import DayTheme as DC, Fonts as F, NapTheme as NP

_active_pre_alert: Optional[tk.Toplevel] = None
_active_nap_prompt: Optional[tk.Toplevel] = None
_active_bp_prompt: Optional[tk.Toplevel] = None
_active_free_rest_toast: Optional[tk.Toplevel] = None


def dismiss_active_free_rest_toast() -> None:
    """立即销毁残留的 25 分钟自由活动结束浮窗。"""
    global _active_free_rest_toast
    win = _active_free_rest_toast
    _active_free_rest_toast = None
    if win is not None:
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass


def dismiss_active_pre_alert() -> None:
    """立即销毁残留的 30 秒拉伸预告胶囊（全屏弹窗展开或推迟时调用，杜绝叠窗）。"""
    global _active_pre_alert
    win = _active_pre_alert
    _active_pre_alert = None
    if win is not None:
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass


def dismiss_active_nap_prompt() -> None:
    """立即销毁残留的午休邀请浮窗。"""
    global _active_nap_prompt
    win = _active_nap_prompt
    _active_nap_prompt = None
    if win is not None:
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass


def dismiss_active_bp_prompt() -> None:
    """立即销毁残留的全天护血管减压操邀请浮窗。"""
    global _active_bp_prompt
    win = _active_bp_prompt
    _active_bp_prompt = None
    if win is not None:
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass


def show_stretch_pre_alert_toast(
    parent: tk.Tk,
    seconds_left: int,
    routine_title: str,
    snooze_minutes: int,
    on_start_now: Callable[[], None],
    on_snooze: Callable[[], None],
    voice: Optional[VoiceAnnouncer] = None,
    stretch_minutes: int = 10,
) -> None:
    """带练前 60 秒非抢焦点微型预告胶囊（右下角，不打断打字与当前窗口焦点）。"""
    global _active_pre_alert
    dismiss_active_pre_alert()
    if voice is not None:
        voice.speak(STRETCH_PRE_ALERT_VOICE_SCRIPT)

    toast = tk.Toplevel(parent)
    _active_pre_alert = toast
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    toast.configure(bg=DC.ACCENT)

    w, h = 440, 86
    sw = toast.winfo_screenwidth()
    sh = toast.winfo_screenheight()
    toast.geometry(f"{w}x{h}+{sw - w - 24}+{sh - h - 68}")

    inner = tk.Frame(toast, bg=DC.BG_CARD, padx=16, pady=12)
    inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

    top_row = tk.Frame(inner, bg=DC.BG_CARD)
    top_row.pack(fill=tk.X)

    remain = [max(3, int(seconds_left))]
    s_mins = max(1, int(stretch_minutes))
    lbl_title = tk.Label(
        top_row,
        text=f"🌿 {remain[0]} 秒后开启 {s_mins} 分钟降压语音带练",
        font=F.BODY,
        fg=DC.ACCENT_BRIGHT,
        bg=DC.BG_CARD,
    )
    lbl_title.pack(side=tk.LEFT)

    def _close_pre() -> None:
        if voice is not None:
            voice.stop()
        dismiss_active_pre_alert()

    tk.Button(
        top_row,
        text="✕",
        command=_close_pre,
        font=F.SMALL,
        fg=DC.FG_MUTED,
        bg=DC.BG_CARD,
        relief="flat",
        bd=0,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    bot_row = tk.Frame(inner, bg=DC.BG_CARD)
    bot_row.pack(fill=tk.X, pady=(6, 0))

    tk.Label(
        bot_row,
        text=f"即将松解：{routine_title}",
        font=F.SMALL,
        fg=DC.FG_SUB,
        bg=DC.BG_CARD,
    ).pack(side=tk.LEFT)

    def _do_snooze() -> None:
        if voice is not None:
            voice.stop()
        dismiss_active_pre_alert()
        on_snooze()

    def _do_start() -> None:
        if voice is not None:
            voice.stop()
        dismiss_active_pre_alert()
        on_start_now()

    tk.Button(
        bot_row,
        text=f"推迟 {snooze_minutes}m",
        command=_do_snooze,
        font=F.SMALL,
        fg=DC.FG_SUB,
        bg=DC.BG_STEP_IDLE,
        activebackground=DC.BG_HOVER,
        activeforeground=DC.FG_MAIN,
        relief="flat",
        padx=10,
        pady=2,
        cursor="hand2",
    ).pack(side=tk.RIGHT, padx=(6, 0))

    tk.Button(
        bot_row,
        text="立即开始",
        command=_do_start,
        font=F.SMALL,
        fg="#041c13",
        bg=DC.ACCENT_BRIGHT,
        activebackground=DC.ACCENT,
        activeforeground="#041c13",
        relief="flat",
        padx=10,
        pady=2,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    def _tick() -> None:
        if _active_pre_alert is not toast or not toast.winfo_exists():
            return
        remain[0] -= 1
        if remain[0] <= 0:
            dismiss_active_pre_alert()
            return
        lbl_title.configure(text=f"🌿 {remain[0]} 秒后开启 {s_mins} 分钟降压语音带练")
        toast.after(1000, _tick)

    toast.after(1000, _tick)


def show_free_rest_done_toast(
    parent: tk.Tk,
    work_minutes: int,
    free_rest_minutes: int,
    pending_count: int,
    top_titles: list,
    voice: VoiceAnnouncer,
    on_start_work: Callable[[], None],
    on_extend_free_rest: Callable[[], None],
    on_open_inbox: Optional[Callable[[], None]] = None,
) -> None:
    """25 分钟自由离屏活动结束时的柔和提醒卡（顺带播报收件箱待批阅数量，支持一键续休 25m）。"""
    global _active_free_rest_toast
    dismiss_active_free_rest_toast()

    if pending_count > 0:
        speech = (
            f"二十五分钟自由活动结束了，收件箱里有 {pending_count} 项新交付物，"
            f"可以回桌开启新一轮十五分钟工作啦。"
        )
    else:
        speech = FREE_REST_DONE_VOICE_SCRIPT
    voice.speak(speech)

    toast = tk.Toplevel(parent)
    _active_free_rest_toast = toast
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    toast.configure(bg=DC.ACCENT)

    w = 480
    h = 164 if pending_count > 0 else 132
    sw = toast.winfo_screenwidth()
    sh = toast.winfo_screenheight()
    toast.geometry(f"{w}x{h}+{sw - w - 24}+{sh - h - 68}")

    inner = tk.Frame(toast, bg=DC.BG_CARD, padx=18, pady=14)
    inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

    top_row = tk.Frame(inner, bg=DC.BG_CARD)
    top_row.pack(fill=tk.X)
    tk.Label(
        top_row,
        text=f"🛋️ {free_rest_minutes} 分钟自由活动结束 · 可开启新一轮 {work_minutes}m 工作",
        font=F.BODY,
        fg=DC.ACCENT_BRIGHT,
        bg=DC.BG_CARD,
    ).pack(side=tk.LEFT)

    def _close_only() -> None:
        voice.stop()
        dismiss_active_free_rest_toast()

    tk.Button(
        top_row,
        text="✕",
        command=_close_only,
        font=F.SMALL,
        fg=DC.FG_MUTED,
        bg=DC.BG_CARD,
        relief="flat",
        bd=0,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    if pending_count > 0:
        preview = "  |  ".join(str(t) for t in top_titles[:2])
        body_txt = f"📥 收件箱有 {pending_count} 项待批阅：{preview}"
    else:
        body_txt = "📭 收件箱暂无新交付物，若想继续离屏放松可直接续休 25 分钟。"
    tk.Label(
        inner,
        text=body_txt,
        font=F.SMALL,
        fg=DC.FG_SUB,
        bg=DC.BG_CARD,
        wraplength=w - 40,
        justify="left",
    ).pack(anchor="w", pady=(8, 12))

    btn_row = tk.Frame(inner, bg=DC.BG_CARD)
    btn_row.pack(fill=tk.X)

    def _start_round() -> None:
        voice.stop()
        dismiss_active_free_rest_toast()
        on_start_work()
        if pending_count > 0 and on_open_inbox is not None:
            on_open_inbox()

    def _extend_rest() -> None:
        voice.stop()
        dismiss_active_free_rest_toast()
        on_extend_free_rest()

    tk.Button(
        btn_row,
        text=f"🛋️ 再自由放松 {free_rest_minutes} 分钟",
        command=_extend_rest,
        font=F.SMALL,
        fg=DC.FG_SUB,
        bg=DC.BG_STEP_IDLE,
        activebackground=DC.BG_HOVER,
        activeforeground=DC.FG_MAIN,
        relief="flat",
        padx=12,
        pady=4,
        cursor="hand2",
    ).pack(side=tk.RIGHT, padx=(8, 0))

    start_label = (
        f"📥 看收件箱并开 {work_minutes}m 工作"
        if pending_count > 0
        else f"🚀 开启新一轮 {work_minutes}m 工作"
    )
    tk.Button(
        btn_row,
        text=start_label,
        command=_start_round,
        font=F.SMALL,
        fg="#041c13",
        bg=DC.ACCENT_BRIGHT,
        activebackground=DC.ACCENT,
        activeforeground="#041c13",
        relief="flat",
        padx=12,
        pady=4,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    toast.after(45000, lambda: _active_free_rest_toast is toast and dismiss_active_free_rest_toast())
    toast.update_idletasks()
    req_h = max(h, toast.winfo_reqheight() + 4)
    toast.geometry(f"{w}x{req_h}+{sw - w - 24}+{sh - req_h - 68}")


def show_nap_prompt_toast(
    parent: tk.Tk,
    start_time: str,
    window_end: str,
    duration_minutes: int,
    snooze_minutes: int,
    voice: VoiceAnnouncer,
    on_start_nap: Callable[[], None],
    on_snooze_nap: Callable[[], None],
    on_skip_nap: Callable[[], None],
) -> None:
    """12:45~13:55 午后黄金小憩邀请卡（柔和不锁屏，关闭即停语音）。"""
    global _active_nap_prompt
    dismiss_active_nap_prompt()

    voice.speak(NAP_PROMPT_VOICE_SCRIPT, rate_override=-1)

    toast = tk.Toplevel(parent)
    _active_nap_prompt = toast
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    toast.configure(bg=NP.INDIGO)

    w, h = 508, 194
    sw = toast.winfo_screenwidth()
    toast.geometry(f"{w}x{h}+{sw - w - 28}+36")

    inner = tk.Frame(toast, bg=NP.BG_CARD, padx=20, pady=15)
    inner.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

    top_row = tk.Frame(inner, bg=NP.BG_CARD)
    top_row.pack(fill=tk.X)

    tk.Label(
        top_row,
        text=f"☁️ {start_time} 午后黄金小憩窗 · 建议 {duration_minutes} 分钟 Power Nap",
        font=F.H3,
        fg=NP.INDIGO_SOFT,
        bg=NP.BG_CARD,
    ).pack(side=tk.LEFT)

    def _close_quiet() -> None:
        voice.stop()
        dismiss_active_nap_prompt()

    tk.Button(
        top_row,
        text="✕",
        command=_close_quiet,
        font=F.SMALL,
        fg=NP.FG_MUTED,
        bg=NP.BG_CARD,
        activebackground=NP.BG_HOVER,
        activeforeground=NP.FG_MAIN,
        relief="flat",
        bd=0,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    tk.Label(
        inner,
        text=(
            f"限时 {duration_minutes} 分钟闭眼静息/NSDR（{window_end} 前最宜）：降压补能且不透支今晚 22:00 睡意。\n"
            f"💊 午间随餐检查：辅酶 Q10 + 牛磺酸多维（白天随含油正餐服，绝不拖到晚间）。"
        ),
        font=F.BODY,
        fg=NP.FG_SUB,
        bg=NP.BG_CARD,
        wraplength=460,
        justify="left",
    ).pack(anchor="w", pady=(8, 12))

    btn_row = tk.Frame(inner, bg=NP.BG_CARD)
    btn_row.pack(fill=tk.X)

    def _go_nap() -> None:
        voice.stop()
        dismiss_active_nap_prompt()
        on_start_nap()

    def _go_snooze() -> None:
        voice.stop()
        dismiss_active_nap_prompt()
        on_snooze_nap()

    def _go_skip() -> None:
        voice.stop()
        dismiss_active_nap_prompt()
        on_skip_nap()

    tk.Button(
        btn_row,
        text=f"😴 开启 {duration_minutes} 分钟黄金午休",
        command=_go_nap,
        font=F.SMALL,
        fg="#080c17",
        bg=NP.INDIGO_SOFT,
        activebackground=NP.INDIGO,
        activeforeground="#080c17",
        relief="flat",
        padx=14,
        pady=5,
        cursor="hand2",
    ).pack(side=tk.LEFT, padx=(0, 8))

    tk.Button(
        btn_row,
        text=f"⏰ {snooze_minutes} 分钟后再提醒",
        command=_go_snooze,
        font=F.SMALL,
        fg=NP.FG_MAIN,
        bg=NP.BG_ELEVATED,
        activebackground=NP.BG_HOVER,
        activeforeground=NP.FG_MAIN,
        relief="flat",
        padx=12,
        pady=5,
        cursor="hand2",
    ).pack(side=tk.LEFT, padx=(0, 8))

    tk.Button(
        btn_row,
        text="今日跳过",
        command=_go_skip,
        font=F.SMALL,
        fg=NP.FG_MUTED,
        bg=NP.BG_CARD,
        activebackground=NP.BG_HOVER,
        activeforeground=NP.FG_SUB,
        relief="flat",
        padx=10,
        pady=5,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    toast.after(35000, lambda: toast.winfo_exists() and dismiss_active_nap_prompt())


def show_bp_relief_prompt_toast(
    parent: tk.Tk,
    bp_relief_time: str,
    routine_title: str,
    voice: VoiceAnnouncer,
    on_start_bp_relief: Callable[[], None],
) -> None:
    """傍晚 16:45 护血管加餐：3 分钟循证血管减压操（靠墙浅蹲/迷走握拳/太阳穴共振/扩胸抖动）柔和邀请卡。"""
    global _active_bp_prompt
    dismiss_active_bp_prompt()

    voice.speak(BP_RELIEF_PROMPT_VOICE_SCRIPT, rate_override=-1)

    toast = tk.Toplevel(parent)
    _active_bp_prompt = toast
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    toast.configure(bg=DC.ACCENT_BRIGHT)

    w, h = 508, 190
    sw = toast.winfo_screenwidth()
    toast.geometry(f"{w}x{h}+{sw - w - 28}+36")

    inner = tk.Frame(toast, bg=DC.BG_CARD, padx=20, pady=15)
    inner.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

    top_row = tk.Frame(inner, bg=DC.BG_CARD)
    top_row.pack(fill=tk.X)

    tk.Label(
        top_row,
        text=f"💓 {bp_relief_time} 护血管减压加餐 · 3 分钟循证减压操",
        font=F.H3,
        fg=DC.ACCENT_BRIGHT,
        bg=DC.BG_CARD,
    ).pack(side=tk.LEFT)

    def _close_quiet() -> None:
        voice.stop()
        dismiss_active_bp_prompt()

    tk.Button(
        top_row,
        text="✕",
        command=_close_quiet,
        font=F.SMALL,
        fg=DC.FG_MUTED,
        bg=DC.BG_CARD,
        activebackground=DC.BG_HOVER,
        activeforeground=DC.FG_MAIN,
        relief="flat",
        bd=0,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    tk.Label(
        inner,
        text=(
            f"本轮专享：{routine_title}\n"
            "4 套医学降压流轮换（靠墙浅蹲 / 迷走握拳 / 太阳穴松颌共振 / 扩胸抖动），慢呼气严禁憋气，给舒张压松绑。"
        ),
        font=F.BODY,
        fg=DC.FG_SUB,
        bg=DC.BG_CARD,
        wraplength=460,
        justify="left",
    ).pack(anchor="w", pady=(8, 12))

    btn_row = tk.Frame(inner, bg=DC.BG_CARD)
    btn_row.pack(fill=tk.X)

    def _go_bp() -> None:
        voice.stop()
        dismiss_active_bp_prompt()
        on_start_bp_relief()

    tk.Button(
        btn_row,
        text="💓 立即跟练 3 分钟血管减压操",
        command=_go_bp,
        font=F.SMALL,
        fg="#041c13",
        bg=DC.ACCENT_BRIGHT,
        activebackground=DC.ACCENT,
        activeforeground="#041c13",
        relief="flat",
        padx=14,
        pady=5,
        cursor="hand2",
    ).pack(side=tk.LEFT, padx=(0, 8))

    tk.Button(
        btn_row,
        text="稍后在看板/托盘开启",
        command=_close_quiet,
        font=F.SMALL,
        fg=DC.FG_MUTED,
        bg=DC.BG_STEP_IDLE,
        activebackground=DC.BG_HOVER,
        activeforeground=DC.FG_MAIN,
        relief="flat",
        padx=12,
        pady=5,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    toast.after(35000, lambda: toast.winfo_exists() and dismiss_active_bp_prompt())


class NapSessionWindow:
    """午后 20 分钟黄金小憩 / NSDR 护航全屏窗（静谧深靛暮光 + 轻柔颂钵可选 + 温和唤醒）。"""

    def __init__(
        self,
        parent: tk.Tk,
        duration_sec: int,
        target_bedtime: str,
        voice: VoiceAnnouncer,
        bgm: BgmPlayer,
        on_finish: Callable[[bool, int], None],
        meditation_player: Optional[MeditationBlindBoxPlayer] = None,
    ):
        self.parent = parent
        self.total_sec = max(60, int(duration_sec))
        self.remaining_sec = self.total_sec
        self.target_bedtime = target_bedtime
        self.voice = voice
        self.bgm = bgm
        self.on_finish = on_finish
        self.meditation_player = meditation_player

        self.win: Optional[tk.Toplevel] = None
        self._closed = False
        self._ambient_on = True
        self._timer_job: Optional[str] = None
        self._ambient_faded = False
        self._meditation_active = False
        self._meditation_music_ramp_started = False

    def show(self) -> None:
        dismiss_active_pre_alert()
        dismiss_active_nap_prompt()
        dismiss_active_bp_prompt()
        dismiss_active_free_rest_toast()
        pause_external_media()

        # 启动极轻柔 Delta 颂钵护航：有冥想人声时以极低 0.10 托底，播毕后再上浮至 0.18 陪伴并缓慢淡出至静音
        dur_mins = max(1, int(round(self.total_sec / 60.0)))
        has_meditation = bool(self.meditation_player is not None and self.meditation_player.list_tracks())
        self._ambient_on = self.bgm.play_nap_ambient(
            duration_minutes=dur_mins,
            volume=0.10 if has_meditation else 0.16,
        )

        self.win = tk.Toplevel(self.parent)
        self.win.title("午后黄金小憩 · Power Nap")
        self.win.configure(bg=NP.BG_ROOT)
        self.win.attributes("-fullscreen", True)
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self._exit_early)

        center = tk.Frame(self.win, bg=NP.BG_ROOT, padx=64, pady=40)
        center.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(
            center,
            text=f"  ☁️ 黄金午休 · {dur_mins} 分钟 Power Nap / NSDR  ",
            font=F.H3,
            fg="#080c17",
            bg=NP.INDIGO_SOFT,
            padx=14,
            pady=5,
        ).pack(pady=(0, 18))

        tk.Label(
            center,
            text="闭眼静息，不必强求睡着 · 到点轻声唤醒，守护今晚 22:00 睡意",
            font=F.BODY_LG,
            fg=NP.FG_SUB,
            bg=NP.BG_ROOT,
        ).pack(pady=(0, 26))

        self.ring_canvas = tk.Canvas(
            center,
            width=280,
            height=280,
            bg=NP.BG_ROOT,
            highlightthickness=0,
        )
        self.ring_canvas.pack(pady=(0, 20))

        self.lbl_breath = tk.Label(
            center,
            text="🌿 呼吸节律：轻吸 4 秒  ·  缓慢长呼 6 秒  ·  眉心下巴自然卸力",
            font=F.BODY,
            fg=NP.TEAL_SOFT,
            bg=NP.BG_ROOT,
        )
        self.lbl_breath.pack(pady=(0, 28))

        ctrl = tk.Frame(center, bg=NP.BG_ROOT)
        ctrl.pack()

        self.btn_ambient = tk.Button(
            ctrl,
            text="🔔 轻柔颂钵：开" if self._ambient_on else "🔕 纯静音小憩",
            command=self._toggle_ambient,
            font=F.BTN_SUB,
            fg=NP.INDIGO_SOFT if self._ambient_on else NP.FG_MUTED,
            bg=NP.BG_CARD,
            activebackground=NP.BG_HOVER,
            activeforeground=NP.FG_MAIN,
            relief="flat",
            padx=18,
            pady=10,
            cursor="hand2",
        )
        self.btn_ambient.pack(side=tk.LEFT, padx=8)

        tk.Button(
            ctrl,
            text="⏹️ 提前醒来并返回工作  (Esc)",
            command=self._exit_early,
            font=F.BTN_SUB,
            fg=NP.FG_SUB,
            bg=NP.BG_CARD,
            activebackground=NP.BG_HOVER,
            activeforeground=NP.FG_MAIN,
            relief="flat",
            padx=20,
            pady=10,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=8)

        self.win.bind("<Escape>", lambda _e: self._exit_early())
        self.win.lift()
        self.win.focus_force()

        chosen_track = None
        if self.meditation_player is not None:
            chosen_track = self.meditation_player.play_random(context="nap")
        if chosen_track is not None:
            self._meditation_active = True
            self.lbl_breath.configure(
                text=f"🌌 盲盒助眠冥想：{chosen_track.get('name', '')} · 播毕转轻柔音乐并缓慢淡入寂静",
                fg=NP.TEAL_SOFT,
            )
        else:
            self._meditation_active = False
            self.voice.speak(NAP_START_VOICE_SCRIPT, rate_override=-2)
        self._tick()

    def _toggle_ambient(self) -> None:
        if self._ambient_on:
            self._ambient_on = False
            self.bgm.stop_sleep_ambient(fade_ms=800)
            self.btn_ambient.configure(text="🔕 纯静音小憩", fg=NP.FG_MUTED)
        else:
            dur_mins = max(1, int((self.remaining_sec + 59) // 60))
            ok = self.bgm.play_nap_ambient(duration_minutes=dur_mins, volume=0.16)
            self._ambient_on = ok
            self.btn_ambient.configure(
                text="🔔 轻柔颂钵：开" if ok else "🔕 音频未就绪",
                fg=NP.INDIGO_SOFT if ok else NP.FG_MUTED,
            )

    def _draw_ring(self) -> None:
        c = self.ring_canvas
        c.delete("all")
        pad = 22
        size = 280
        c.create_oval(pad, pad, size - pad, size - pad, outline=NP.BG_ELEVATED, width=12)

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
            outline=NP.INDIGO_SOFT,
            width=12,
        )
        mins, secs = divmod(max(0, self.remaining_sec), 60)
        c.create_text(
            size // 2,
            size // 2 - 8,
            text=f"{mins:02d}:{secs:02d}",
            font=("Consolas", 42, "bold"),
            fill=NP.FG_MAIN,
        )
        c.create_text(
            size // 2,
            size // 2 + 36,
            text="午休期间已静默久坐打扰",
            font=F.SMALL,
            fill=NP.FG_MUTED,
        )

    def _tick(self) -> None:
        if self._closed or not self.win or not self.win.winfo_exists():
            return
        self._draw_ring()

        # 冥想语音播毕后：自动切入「温润音乐托底 (~2.5m) -> 极慢淡出 (~3.5m) -> 彻底静音沉睡」
        if (
            self._meditation_active
            and not self._meditation_music_ramp_started
            and self.meditation_player is not None
            and not self.meditation_player.is_playing()
        ):
            self._meditation_music_ramp_started = True
            if self._ambient_on and self.remaining_sec > 20:
                rem = float(self.remaining_sec)
                hold_s = min(150.0, max(10.0, rem * 0.20))
                fade_s = min(210.0, max(15.0, rem * 0.28))
                self.bgm.ramp_sleep_ambient_to_silence(
                    hold_sec=hold_s,
                    fade_sec=fade_s,
                    peak_volume=0.18,
                    swell_sec=4.0,
                )
                self.lbl_breath.configure(
                    text="🎵 冥想语结束 · 轻柔音乐托底后正缓慢淡入彻底寂静，安心沉睡…",
                    fg=NP.INDIGO_SOFT,
                )

        # 到点前 6 秒温和淡出颂钵底噪与冥想音轨，让唤醒语音在极静背景里缓慢浮现
        if self.remaining_sec <= 6 and not self._ambient_faded:
            self._ambient_faded = True
            if self._ambient_on:
                self.bgm.stop_sleep_ambient(fade_ms=3000)
            if self.meditation_player is not None:
                self.meditation_player.stop(fade_ms=2000)

        if self.remaining_sec <= 0:
            self.lbl_breath.configure(
                text="✨ 二十分钟黄金午休完成！轻轻伸展双肩，即将满血恢复下午工作…",
                fg=NP.INDIGO_SOFT,
            )
            self.voice.speak(NAP_WAKE_VOICE_SCRIPT, rate_override=-1)
            dur_mins = max(1, int(round(self.total_sec / 60.0)))
            self._timer_job = self.win.after(4200, lambda: self._finish(completed=True, actual_minutes=dur_mins))
            return

        self.remaining_sec -= 1
        self._timer_job = self.win.after(1000, self._tick)

    def _exit_early(self) -> None:
        elapsed_sec = max(0, self.total_sec - self.remaining_sec)
        actual_mins = int(round(elapsed_sec / 60.0))
        # 休满 10 分钟以上即视为有效午休
        self._finish(completed=(elapsed_sec >= 600), actual_minutes=max(1, actual_mins) if elapsed_sec >= 60 else 0)

    def _finish(self, completed: bool, actual_minutes: int) -> None:
        if self._closed:
            return
        self._cleanup(stop_voice=not completed)
        self.on_finish(completed, actual_minutes)

    def _cleanup(self, stop_voice: bool = True) -> None:
        self._closed = True
        if self._timer_job and self.win:
            try:
                self.win.after_cancel(self._timer_job)
            except tk.TclError:
                pass
            self._timer_job = None
        if stop_voice:
            self.voice.stop()
        if self.meditation_player is not None:
            self.meditation_player.stop(fade_ms=800)
        self.bgm.stop_sleep_ambient(fade_ms=800)
        if self.win:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None
