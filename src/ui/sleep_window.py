"""AI 错峰异步协同派单舱 + 四阶驯象睡眠守护 UI 组件组。

包含：
1. open_ai_dispatch_planner: 19:30 / 随时打开「明日 06:00 AI 无人值守派单舱」，多行拟单与晨间复拷。
2. show_ai_prep_toast      : 19:30 提醒在 20:30 脱屏前与 AI 拟好明早 06:00 清单，消灭算力空置焦虑。
3. show_calm_toast / show_bath_toast / show_wind_down_toast / show_scan_toast : 20:30~21:50 四阶脱屏着陆。
4. BedtimeFullscreenWindow : 22:00 困意窗口锁屏、深夜宵禁与 03:00~06:00 黎明防早醒零蓝光全屏守护窗。
5. MorningCheckinDialog    : 06:00 后早安脱屏校准 + 一键复制昨晚拟定的 AI 派单指令（去晨峰散步，09:30 验收）。
"""

from datetime import datetime, time as dt_time
import time
import tkinter as tk
from typing import Callable, Optional

from core.config import (
    AI_PREP_VOICE_SCRIPT,
    HEAVY_SCAN_GUIDE_TEXT,
    HEAVY_SCAN_VOICE_SCRIPT,
)
from core.media import VoiceAnnouncer, pause_external_media
from core.runtime import lock_workstation
from core.store import HabitRepository, parse_hhmm
from ui.nap_window import (
    dismiss_active_bp_prompt,
    dismiss_active_nap_prompt,
    dismiss_active_pre_alert,
)
from ui.theme import Fonts as F, NightTheme as NC

_active_ai_planner: Optional["AiDispatchPlannerDialog"] = None


def _show_corner_toast(
    parent: tk.Tk,
    border_color: str,
    title: str,
    body_text: str,
    early_lock_label: Optional[str] = None,
    on_early_lock: Optional[Callable[[], None]] = None,
    on_dismiss: Optional[Callable[[], None]] = None,
    duration_ms: int = 25000,
) -> None:
    toast = tk.Toplevel(parent)
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    toast.configure(bg=border_color)

    w = 488
    h = 172 if (early_lock_label and on_early_lock) else 132
    sw = toast.winfo_screenwidth()
    toast.geometry(f"{w}x{h}+{sw - w - 28}+36")

    inner = tk.Frame(toast, bg=NC.BG_CARD, padx=20, pady=15)
    inner.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

    top_row = tk.Frame(inner, bg=NC.BG_CARD)
    top_row.pack(fill=tk.X)

    tk.Label(
        top_row,
        text=title,
        font=F.H3,
        fg=NC.AMBER_SOFT,
        bg=NC.BG_CARD,
    ).pack(side=tk.LEFT)

    def _close_toast() -> None:
        if on_dismiss is not None:
            on_dismiss()
        if toast.winfo_exists():
            toast.destroy()

    tk.Button(
        top_row,
        text="✕",
        command=_close_toast,
        font=F.SMALL,
        fg=NC.FG_MUTED,
        bg=NC.BG_CARD,
        activebackground=NC.BG_HOVER,
        activeforeground=NC.FG_MAIN,
        relief="flat",
        bd=0,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    tk.Label(
        inner,
        text=body_text,
        font=F.BODY,
        fg=NC.FG_SUB,
        bg=NC.BG_CARD,
        wraplength=440,
        justify="left",
    ).pack(anchor="w", pady=(8, 8))

    if early_lock_label and on_early_lock:
        def _go_lock() -> None:
            if on_dismiss is not None:
                on_dismiss()
            if toast.winfo_exists():
                toast.destroy()
            on_early_lock()

        tk.Button(
            inner,
            text=early_lock_label,
            command=_go_lock,
            font=F.SMALL,
            fg=NC.BG_ROOT,
            bg=NC.AMBER_SOFT,
            activebackground=NC.AMBER,
            activeforeground=NC.BG_ROOT,
            relief="flat",
            padx=12,
            pady=4,
            cursor="hand2",
        ).pack(anchor="w")

    toast.after(duration_ms, lambda: toast.winfo_exists() and toast.destroy())


def show_ai_prep_toast(
    parent: tk.Tk,
    ai_prep_time: str,
    calm_time: str,
    existing_plan: str,
    voice: VoiceAnnouncer,
    on_open_planner: Optional[Callable[[], None]] = None,
) -> None:
    """19:30 节点 0：在 20:30 脱屏前与 AI 一起拟好明早 06:00 无人值守任务单存入派单舱。"""
    voice.speak(AI_PREP_VOICE_SCRIPT, rate_override=-1)
    has_plan = bool((existing_plan or "").strip())
    body = (
        f"✅ 派单舱已有草稿！可趁 {calm_time} 脱屏前最后核对一眼；明早 06:00 起床一键复制发给 AI 干活，09:30 再回来验收。"
        if has_plan
        else f"趁 {calm_time} 脱屏前花 10 分钟和 AI 拟好明早 06:00 任务单存入派单舱 👉 明早零动脑一键派单去散步，09:30 坐享成果！"
    )
    _show_corner_toast(
        parent=parent,
        border_color="#38bdf8",
        title=f"🤖 {ai_prep_time} AI 错峰备单窗 · 让明早算力满载运转",
        body_text=body,
        early_lock_label="📝 打开「明日 06:00 AI 无人值守派单舱」",
        on_early_lock=on_open_planner,
        on_dismiss=voice.stop,
        duration_ms=32000,
    )


def open_ai_dispatch_planner(
    parent: tk.Tk,
    repo: HabitRepository,
    on_saved: Optional[Callable[[str], None]] = None,
) -> "AiDispatchPlannerDialog":
    """单例打开或刷新置顶「明日 06:00 AI 无人值守派单舱」（跨日重开自动刷新最新日期数据）。"""
    global _active_ai_planner
    if _active_ai_planner is not None and _active_ai_planner.is_alive():
        _active_ai_planner._close()
    dlg = AiDispatchPlannerDialog(parent=parent, repo=repo, on_saved=on_saved)
    _active_ai_planner = dlg
    dlg.show()
    return dlg


class AiDispatchPlannerDialog:
    """晚间拟单 · 清晨一键派发：消灭「空闲时 AI 没活干」与早晚动脑焦虑的专用派单舱。"""

    def __init__(
        self,
        parent: tk.Tk,
        repo: HabitRepository,
        on_saved: Optional[Callable[[str], None]] = None,
    ):
        self.parent = parent
        self.repo = repo
        self.on_saved = on_saved
        self.win: Optional[tk.Toplevel] = None
        self.txt_plan: Optional[tk.Text] = None
        self.lbl_status: Optional[tk.Label] = None

    def is_alive(self) -> bool:
        return bool(self.win and self.win.winfo_exists())

    def focus(self) -> None:
        if not self.is_alive():
            return
        assert self.win is not None
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def show(self) -> None:
        from ui.theme import DayTheme as DC

        summary = self.repo.get_recent_summary(days_count=2)
        today_plan = str(summary.get("today_ai_plan", "") or "")
        yesterday_plan = str(summary.get("yesterday_ai_plan", "") or "")
        curfew_end_t = parse_hhmm(str(summary.get("curfew_end", "06:00")), dt_time(6, 0))
        now_t = datetime.now().time()
        # 仅在白天（06:00 ~ 18:00）展示昨夜拟定的今日 06:00 派单复拷卡，杜绝凌晨 00:00~05:59 误展示前天旧单
        show_yesterday_card = bool(yesterday_plan.strip()) and (curfew_end_t <= now_t < dt_time(18, 0))

        self.win = tk.Toplevel(self.parent)
        self.win.title("🤖 AI 错峰异步派单舱 · 19:30 拟单 ➔ 06:00 派发 ➔ 09:30 验收")
        self.win.configure(bg=DC.BG_ROOT)
        w = 680
        h = 540 if show_yesterday_card else 430
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        self.win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        self.win.minsize(600, 390)
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self._close)

        box = tk.Frame(self.win, bg=DC.BG_ROOT, padx=24, pady=18)
        box.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            box,
            text="🤖 AI 错峰无人值守派单舱",
            font=F.H2,
            fg=DC.ACCENT_BRIGHT,
            bg=DC.BG_ROOT,
        ).pack(anchor="w")

        tk.Label(
            box,
            text="晚上不熬夜想架构、早上晨峰不动脑：19:30 和 AI 拟好清单存这里 ➔ 明早 06:00 一键复制喂给 AI ➔ 去散步护血管，09:30 回来直接验收！",
            font=F.SMALL,
            fg=DC.FG_SUB,
            bg=DC.BG_ROOT,
            wraplength=620,
            justify="left",
        ).pack(anchor="w", pady=(4, 12))

        if show_yesterday_card:
            y_card = tk.Frame(
                box,
                bg=DC.BG_CARD,
                highlightbackground=DC.CYAN,
                highlightthickness=1,
                padx=14,
                pady=10,
            )
            y_card.pack(fill=tk.X, pady=(0, 12))

            y_hdr = tk.Frame(y_card, bg=DC.BG_CARD)
            y_hdr.pack(fill=tk.X)
            tk.Label(
                y_hdr,
                text="🌅 昨晚已拟定的今日 06:00 派单（09:30 验收）：",
                font=F.SMALL,
                fg=DC.CYAN,
                bg=DC.BG_CARD,
            ).pack(side=tk.LEFT)

            btn_copy_y = tk.Button(
                y_hdr,
                text="📋 一键复制今日指令",
                font=F.SMALL,
                fg="#041c13",
                bg=DC.CYAN,
                relief="flat",
                padx=10,
                pady=2,
                cursor="hand2",
            )
            btn_copy_y.configure(
                command=lambda: self._copy_to_clipboard(yesterday_plan, btn_copy_y)
            )
            btn_copy_y.pack(side=tk.RIGHT)

            preview = yesterday_plan.strip()
            if len(preview) > 160:
                preview = preview[:160] + "…"
            tk.Label(
                y_card,
                text=preview,
                font=F.SMALL,
                fg=DC.FG_MAIN,
                bg=DC.BG_CARD,
                wraplength=590,
                justify="left",
            ).pack(anchor="w", pady=(6, 0))

        hdr_row = tk.Frame(box, bg=DC.BG_ROOT)
        hdr_row.pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            hdr_row,
            text="📝 下一轮明早 06:00 喂给 AI 的无人值守任务提示词 / 清单（Ctrl+Enter 保存）：",
            font=F.BODY,
            fg=DC.AMBER,
            bg=DC.BG_ROOT,
        ).pack(side=tk.LEFT)

        tk.Button(
            hdr_row,
            text="✨ 插入无人值守派单模板",
            command=self._insert_template,
            font=F.SMALL,
            fg=DC.FG_SUB,
            bg=DC.BG_CARD,
            relief="flat",
            padx=10,
            pady=2,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.txt_plan = tk.Text(
            box,
            height=8,
            font=F.BODY,
            fg=DC.FG_MAIN,
            bg=DC.BG_CARD,
            insertbackground=DC.ACCENT_BRIGHT,
            relief="flat",
            highlightbackground=DC.BORDER,
            highlightthickness=1,
            padx=12,
            pady=10,
            wrap=tk.WORD,
        )
        self.txt_plan.pack(fill=tk.BOTH, expand=True)
        if today_plan:
            self.txt_plan.insert("1.0", today_plan)

        foot = tk.Frame(box, bg=DC.BG_ROOT)
        foot.pack(fill=tk.X, pady=(12, 0))

        self.lbl_status = tk.Label(
            foot,
            text="提示：保存后，明早 06:00 弹窗将自动浮现「一键复制」按钮",
            font=F.SMALL,
            fg=DC.FG_MUTED,
            bg=DC.BG_ROOT,
        )
        self.lbl_status.pack(side=tk.LEFT)

        tk.Button(
            foot,
            text="💾 保存至明早 06:00 派单舱",
            command=self._save_and_close,
            font=F.BTN_SUB,
            fg="#041c13",
            bg=DC.ACCENT_BRIGHT,
            activebackground=DC.ACCENT,
            activeforeground="#041c13",
            relief="flat",
            padx=18,
            pady=7,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(8, 0))

        tk.Button(
            foot,
            text="关闭",
            command=self._close,
            font=F.SMALL,
            fg=DC.FG_SUB,
            bg=DC.BG_CARD,
            relief="flat",
            padx=14,
            pady=7,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.txt_plan.bind("<Control-Return>", self._on_ctrl_return)
        self.win.bind("<Control-Return>", self._on_ctrl_return)
        self.win.bind("<Escape>", lambda _e: self._close())
        self.txt_plan.focus_set()

    def _on_ctrl_return(self, _event: tk.Event) -> str:
        self._save_and_close()
        return "break"

    def _insert_template(self) -> None:
        if not self.txt_plan:
            return
        tpl = (
            "请按自主闭环模式执行以下任务（09:30 我回来直接验收）：\n"
            "1. 目标与范围：\n"
            "2. 验收标准（跑通全部 pytest/单测并做独立 code-reviewer 审查）：\n"
            "3. 边界约束（仅本地分支修改，勿做破坏性操作）："
        )
        cur = self.txt_plan.get("1.0", tk.END).strip()
        if cur:
            self.txt_plan.insert(tk.END, "\n\n" + tpl)
        else:
            self.txt_plan.insert("1.0", tpl)

    def _copy_to_clipboard(self, text: str, btn: tk.Button) -> None:
        if not self.win or not self.win.winfo_exists():
            return
        self.parent.clipboard_clear()
        self.parent.clipboard_append(text.strip())
        self.parent.update_idletasks()
        btn.configure(text="✅ 已复制！快去喂给 AI 吧")

    def _save_and_close(self) -> None:
        val = self.txt_plan.get("1.0", tk.END).strip() if self.txt_plan else ""
        saved = self.repo.save_ai_dispatch_plan(val)
        if self.on_saved is not None:
            self.on_saved(saved)
        self._close()

    def _close(self) -> None:
        if self.win:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None


def show_calm_toast(
    parent: tk.Tk,
    calm_time: str,
    bath_time: str,
    voice: VoiceAnnouncer,
    on_early_lock: Optional[Callable[[], None]] = None,
) -> None:
    """20:30 节点 1：服茶氨酸 + 清桌面备爬山包。"""
    voice.speak(
        f"现在是 {calm_time}，脱屏着陆第一步。请随水服下一粒茶氨酸，不再拆开任何新盲盒。"
        f"接下来半小时可以清理桌面，把明天早上爬山的衣服和水壶准备好。"
    )
    _show_corner_toast(
        parent=parent,
        border_color="#10b981",
        title=f"🍵 {calm_time} 脱屏第1步 · 服茶氨酸 + 备爬山包",
        body_text=f"随水服 1 粒茶氨酸（禁开新坑）👉 线下替代事：整理桌面杂物、备好明早爬山鞋服与水壶，{bath_time} 准备去泡脚洗浴。",
        early_lock_label="🛁 工作已清完，现在就提前寄存锁屏离桌",
        on_early_lock=on_early_lock,
        on_dismiss=voice.stop,
    )


def show_bath_toast(
    parent: tk.Tk,
    bath_time: str,
    wind_down_time: str,
    voice: VoiceAnnouncer,
    on_early_lock: Optional[Callable[[], None]] = None,
) -> None:
    """21:00 节点 2：推荐提前锁屏去温水洗澡/泡脚 + 松解爬山小腿（核心体温降温催困）。"""
    voice.speak(
        f"现在是 {bath_time}，脱屏着陆第二步。强烈建议现在就锁掉电脑离开书房！"
        "去洗个温水澡或泡脚十五分钟，顺便揉按放松今天爬山后的小腿肌肉，让身体自然升温散热产生睡意。"
    )
    _show_corner_toast(
        parent=parent,
        border_color="#38bdf8",
        title=f"🛁 {bath_time} 脱屏第2步 · 温水泡脚 + 小腿筋膜松解",
        body_text=f"线下替代事：离开电脑去洗热水澡或 40°C 泡脚 15 分钟 + 泡沫轴/手揉爬山后的小腿（降核心体温，催生 {wind_down_time} 后的浓厚困意）。",
        early_lock_label="🛁 立即寄存明早任务并锁屏去洗浴泡脚",
        on_early_lock=on_early_lock,
        on_dismiss=voice.stop,
    )


def show_wind_down_toast(
    parent: tk.Tk,
    wind_down_time: str,
    target_bedtime: str,
    voice: VoiceAnnouncer,
    on_early_lock: Optional[Callable[[], None]] = None,
) -> None:
    """21:30 节点 3：服甘氨酸镁 (1~2 粒，120~240mg)，手机留客厅，暖灯翻纸质书。"""
    voice.speak(
        f"现在是 {wind_down_time}，脱屏着陆第三步。请把手机留在客厅充电，随温水服下一到两粒甘氨酸镁，"
        f"拧开床头暖光灯翻十页纸质书，{target_bedtime} 准时关灯冥想入睡。"
    )
    _show_corner_toast(
        parent=parent,
        border_color=NC.AMBER,
        title=f"📖 {wind_down_time} 脱屏第3步 · 服甘氨酸镁 + 暖灯翻纸质书",
        body_text="手机正式留客厅充电！随温水服甘氨酸镁 1~2 粒（120~240mg，松血管稳整觉）👉 线下替代事：床头暖黄小灯下翻 10~15 页纸质闲书。",
        early_lock_label="📖 立即锁屏离开书房，去床头翻纸质书",
        on_early_lock=on_early_lock,
        on_dismiss=voice.stop,
    )


def show_scan_toast(
    parent: tk.Tk,
    scan_time: str,
    target_bedtime: str,
    voice: VoiceAnnouncer,
    on_early_lock: Optional[Callable[[], None]] = None,
    custom_track_name: Optional[str] = None,
) -> None:
    """21:50 节点 4：关灯入眠引导（优先使用 ojousama 随机助眠冥想盲盒，避免与系统 TTS 重叠）。"""
    if custom_track_name:
        body = (
            f"🌌 正在为你播放盲盒冥想：《{custom_track_name}》\n"
            "不扫描身体、不查岗心跳与睡意——把世界交还给宇宙，安心关灯下班。"
        )
        on_dismiss = None
    else:
        voice.speak(HEAVY_SCAN_VOICE_SCRIPT, rate_override=-2)
        body = "关灯躺平，不数数、不查岗心跳与睡意！把耳朵放向窗外夜色，任由身体像暖沙陷进床垫。"
        on_dismiss = voice.stop
    _show_corner_toast(
        parent=parent,
        border_color="#f59e0b",
        title=f"🛌 {scan_time} 脱屏第4步 · 退回寂静（免检入眠）",
        body_text=body,
        early_lock_label=f"🌙 现在锁屏关灯上床（迎合 {target_bedtime} 睡意）",
        on_early_lock=on_early_lock,
        on_dismiss=on_dismiss,
        duration_ms=28000,
    )


class BedtimeFullscreenWindow:
    """22:00 困意窗口锁屏、深夜宵禁与 03:00~06:00 黎明防早醒零蓝光全屏守护窗。"""

    def __init__(
        self,
        parent: tk.Tk,
        mode: str,
        target_bedtime: str,
        curfew_end: str,
        can_snooze: bool,
        snooze_minutes: int,
        existing_note: str,
        stretch_done: int,
        stretch_target: int,
        voice: VoiceAnnouncer,
        on_confirm_sleep: Callable[[str], bool],
        on_snooze: Callable[[], None],
        on_curfew_dismiss: Callable[[], None],
    ):
        self.parent = parent
        self.mode = mode  # "bedtime" | "curfew" | "dawn_guard"
        self.target_bedtime = target_bedtime
        self.curfew_end = curfew_end
        self.can_snooze = can_snooze
        self.snooze_minutes = snooze_minutes
        self.existing_note = existing_note
        self.stretch_done = stretch_done
        self.stretch_target = stretch_target
        self.voice = voice
        self.on_confirm_sleep = on_confirm_sleep
        self.on_snooze = on_snooze
        self.on_curfew_dismiss = on_curfew_dismiss

        self.win: Optional[tk.Toplevel] = None
        self.entry_note: Optional[tk.Text] = None
        self._closed = False
        self._clock_job: Optional[str] = None

    def show(self) -> None:
        dismiss_active_pre_alert()
        dismiss_active_nap_prompt()
        dismiss_active_bp_prompt()
        pause_external_media()

        self.win = tk.Toplevel(self.parent)
        self.win.title("晚安与黎明睡眠守护")
        self.win.configure(bg=NC.BG_ROOT)
        self.win.attributes("-fullscreen", True)
        self.win.attributes("-topmost", True)
        self.win.protocol("WM_DELETE_WINDOW", self._handle_secondary_exit)

        center = tk.Frame(self.win, bg=NC.BG_ROOT, padx=72, pady=44)
        center.place(relx=0.5, rely=0.5, anchor="center")

        if self.mode == "dawn_guard":
            badge_color = "#fb923c"
            badge_text = f"🌌 黎明防早醒禁区（{self.curfew_end} 前绝对黑屏）"
            headline = "这股早起悸动只是睡眠周期切换的皮质醇假象！"
            sub_tip = (
                "千万不要在 6 点前看屏幕喂养多巴胺，否则明早 4 点还会被大象拱醒。\n"
                "请立即锁屏回床：做 3 次『两短吸、一长呼』，闭眼静静内观胸口的悸动感，把最后 1.5 小时黄金 REM 睡回来！"
            )
            btn_label = "🧘  不喂大象！立即锁屏回床做内观冥想  (Enter)"
        elif self.mode == "curfew":
            badge_color = NC.CORAL
            badge_text = "🚨 深夜宵禁劝睡防线"
            headline = "硬顶过 22:00 睡意正在触发皮质醇二次亢奋"
            sub_tip = f"今天已完成 {self.stretch_done}/{self.stretch_target} 次拉伸。把未尽的念头寄存到下方，立刻锁屏上床冥想，10 分钟即可入眠。"
            btn_label = "🌙  寄存任务并立即锁屏入睡  (Enter)"
        else:
            badge_color = NC.AMBER
            badge_text = f"🌙 {self.target_bedtime} 天然困意冲浪窗已开启"
            headline = "趁着现在的睡意顺流而下，去睡满 7 小时整觉"
            sub_tip = f"🌿 今日已完成起身拉伸：{self.stretch_done} / {self.stretch_target} 次  ·  锁屏后做 10 分钟呼吸冥想无缝入睡"
            btn_label = "🌙  寄存明早任务，立即锁屏去冥想  (Enter)"

        tk.Label(
            center,
            text=f"  {badge_text}  ",
            font=F.H3,
            fg=NC.BG_ROOT,
            bg=badge_color,
            padx=14,
            pady=5,
        ).pack(pady=(0, 16))

        self.lbl_clock = tk.Label(
            center,
            text=time.strftime("%H:%M"),
            font=("Consolas", 52, "bold"),
            fg=NC.FG_MAIN,
            bg=NC.BG_ROOT,
        )
        self.lbl_clock.pack()

        tk.Label(
            center,
            text=headline,
            font=F.H1,
            fg=NC.AMBER_SOFT if self.mode != "curfew" else NC.CORAL,
            bg=NC.BG_ROOT,
        ).pack(pady=(12, 10))

        info_card = tk.Frame(
            center,
            bg=NC.BG_CARD,
            highlightbackground=NC.BORDER,
            highlightthickness=1,
            padx=32,
            pady=18,
        )
        info_card.pack(fill=tk.X, pady=(6, 18))

        tk.Label(
            info_card,
            text=sub_tip,
            font=F.BODY_LG,
            fg=NC.FG_SUB,
            bg=NC.BG_CARD,
            wraplength=720,
            justify="center",
        ).pack()

        # 21:50 沉重感入眠扫描口诀与慢速领读按钮
        tk.Frame(info_card, bg=NC.BORDER, height=1).pack(fill=tk.X, pady=(12, 10))
        tk.Label(
            info_card,
            text=HEAVY_SCAN_GUIDE_TEXT,
            font=F.BODY,
            fg=NC.AMBER_SOFT,
            bg=NC.BG_CARD,
            wraplength=720,
            justify="center",
        ).pack()

        tk.Button(
            info_card,
            text="🎧 慢速领读「沉重感扫描」入眠引导语",
            command=lambda: self.voice.speak(HEAVY_SCAN_VOICE_SCRIPT, rate_override=-2),
            font=F.SMALL,
            fg=NC.FG_MAIN,
            bg=NC.BG_ELEVATED,
            activebackground=NC.BG_HOVER,
            activeforeground=NC.AMBER_SOFT,
            relief="flat",
            padx=14,
            pady=5,
            cursor="hand2",
        ).pack(pady=(10, 0))

        # 驯象神器：明早 06:00 后头等舱任务寄存框（释放未完成张力）
        park_card = tk.Frame(
            center,
            bg=NC.BG_ELEVATED,
            highlightbackground=NC.AMBER,
            highlightthickness=1,
            padx=28,
            pady=16,
        )
        park_card.pack(fill=tk.X, pady=(0, 24))

        tk.Label(
            park_card,
            text=(
                f"🤖 明早 {self.curfew_end} AI 无人值守派单舱 / 大象欲望停车场"
                "（已备妥则直接按 Enter 锁屏，Shift+Enter 换行）："
            ),
            font=F.BODY,
            fg=NC.AMBER_SOFT,
            bg=NC.BG_ELEVATED,
        ).pack(anchor="w", pady=(0, 8))

        self.entry_note = tk.Text(
            park_card,
            height=3,
            font=F.BODY,
            fg=NC.FG_MAIN,
            bg=NC.BG_ROOT,
            insertbackground=NC.AMBER_SOFT,
            relief="flat",
            bd=6,
            wrap=tk.WORD,
        )
        if self.existing_note:
            self.entry_note.insert("1.0", self.existing_note)
        self.entry_note.bind("<Return>", self._on_note_return)
        self.entry_note.bind("<Shift-Return>", lambda _e: None)
        self.entry_note.pack(fill=tk.X)

        btn_sleep = tk.Button(
            center,
            text=btn_label,
            command=self._handle_sleep_now,
            font=F.BTN_MAIN,
            fg=NC.BG_ROOT,
            bg=NC.AMBER_SOFT,
            activebackground=NC.AMBER,
            activeforeground=NC.BG_ROOT,
            relief="flat",
            padx=40,
            pady=15,
            cursor="hand2",
        )
        btn_sleep.pack(pady=(0, 14))

        if self.can_snooze:
            tk.Button(
                center,
                text=f"⏳ 正在保存收尾，紧急延时 {self.snooze_minutes} 分钟（今晚仅限 1 次）",
                command=self._handle_snooze,
                font=F.BTN_SUB,
                fg=NC.FG_SUB,
                bg=NC.BG_ELEVATED,
                activebackground=NC.BG_HOVER,
                activeforeground=NC.FG_MAIN,
                relief="flat",
                padx=24,
                pady=9,
                cursor="hand2",
            ).pack()
        else:
            tk.Button(
                center,
                text="暂关窗口处理极紧急事务（10分钟后将继续守护）",
                command=self._handle_secondary_exit,
                font=F.SMALL,
                fg=NC.FG_MUTED,
                bg=NC.BG_ROOT,
                activebackground=NC.BG_CARD,
                activeforeground=NC.FG_SUB,
                relief="flat",
                padx=16,
                pady=6,
                cursor="hand2",
            ).pack()

        self.win.bind("<Return>", self._on_win_return)
        self.win.bind("<Shift-Return>", lambda _e: "break")
        self.win.bind("<Control-Return>", lambda _e: "break")
        self.win.lift()
        self.win.focus_force()
        self.entry_note.focus_set()

        if self.mode == "dawn_guard":
            self.voice.speak(
                f"现在还不到早上 {self.curfew_end}。胸口的悸动只是睡眠周期末尾的皮质醇微浪，千万不要看屏幕奖励大象。"
                "请按下回车锁屏，回到床上做三次深长呼气与内观冥想，把最后一段黄金睡眠续回来。"
            )
        elif self.mode == "curfew":
            self.voice.speak(
                "已经进入深夜宵禁时间。硬撑睡意会消耗明天的自控力。请把想做的事寄存到框里，按下回车立即锁屏睡觉。"
            )
        else:
            self.voice.speak(
                f"十点到了，正是你自然睡意浮现的黄金窗口。如果心里还惦记着想试的新东西，"
                f"请用十秒钟写进大象停车场留给明早 {self.curfew_end} 后享用，现在按回车锁屏去冥想入睡吧。"
            )

        self._update_clock()

    def _update_clock(self) -> None:
        if self._closed or not self.win or not self.win.winfo_exists():
            return
        self.lbl_clock.configure(text=time.strftime("%H:%M"))
        self._clock_job = self.win.after(5000, self._update_clock)

    def _on_note_return(self, _event: tk.Event) -> str:
        self._handle_sleep_now()
        return "break"

    def _on_win_return(self, event: tk.Event) -> str:
        # 严防 Shift+Enter / Ctrl+Enter 冒泡至 Toplevel 误触发锁屏（0x1=Shift, 0x4=Ctrl）
        if int(getattr(event, "state", 0)) & 0x0005:
            return "break"
        self._handle_sleep_now()
        return "break"

    def _handle_sleep_now(self) -> None:
        if self._closed:
            return
        note_val = self.entry_note.get("1.0", tk.END).strip() if self.entry_note else ""
        self._cleanup(stop_voice=False)
        # 锁屏瞬间以慢语速温柔播报「沉重感扫描」口诀，伴送用户离开书房关灯上床
        self.voice.speak(HEAVY_SCAN_VOICE_SCRIPT, rate_override=-2)
        should_lock = self.on_confirm_sleep(note_val)
        if should_lock:
            self.parent.after(250, lock_workstation)

    def _handle_snooze(self) -> None:
        if self._closed:
            return
        self._cleanup(stop_voice=True)
        self.on_snooze()

    def _handle_secondary_exit(self) -> None:
        if self._closed:
            return
        self._cleanup(stop_voice=True)
        self.on_curfew_dismiss()

    def _cleanup(self, stop_voice: bool = True) -> None:
        self._closed = True
        if self._clock_job and self.win:
            try:
                self.win.after_cancel(self._clock_job)
            except tk.TclError:
                pass
            self._clock_job = None
        if stop_voice:
            self.voice.stop()
        if self.win:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None


class MorningCheckinDialog:
    """06:00 解禁后的晨起睡眠校准卡 + 兑现昨晚寄存的『大象头等舱任务』。"""

    def __init__(
        self,
        parent: tk.Tk,
        sleep_date: str,
        elephant_note: str,
        target_bedtime: str,
        on_submit: Callable[[str, Optional[str]], None],
    ):
        self.parent = parent
        self.sleep_date = sleep_date
        self.elephant_note = elephant_note.strip()
        self.target_bedtime = target_bedtime
        self.on_submit = on_submit
        self.win: Optional[tk.Toplevel] = None
        self._closed = False

    def show(self) -> None:
        from ui.theme import DayTheme as DC
        dismiss_active_pre_alert()
        dismiss_active_nap_prompt()
        dismiss_active_bp_prompt()

        self.win = tk.Toplevel(self.parent)
        self.win.title("早安睡眠校准与 06:00 AI 一键派单")
        self.win.configure(bg=DC.BG_CARD, highlightbackground=DC.ACCENT, highlightthickness=2)
        self.win.attributes("-topmost", True)
        self.win.resizable(False, False)

        w = 640
        h = 450 if self.elephant_note else 290
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        self.win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        self.win.protocol("WM_DELETE_WINDOW", lambda: self._choose(None))

        body = tk.Frame(self.win, bg=DC.BG_CARD, padx=32, pady=22)
        body.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            body,
            text=f"🌅 早安！昨夜 ({self.sleep_date}) 脱屏记录 & AI 晨间派单",
            font=F.H2,
            fg=DC.ACCENT_BRIGHT,
            bg=DC.BG_CARD,
        ).pack(anchor="w")

        if self.elephant_note:
            gift_box = tk.Frame(
                body,
                bg=DC.BG_STEP_ACTIVE,
                highlightbackground=DC.ACCENT_BRIGHT,
                highlightthickness=1,
                padx=16,
                pady=12,
            )
            gift_box.pack(fill=tk.X, pady=(12, 4))

            hdr_gift = tk.Frame(gift_box, bg=DC.BG_STEP_ACTIVE)
            hdr_gift.pack(fill=tk.X)
            tk.Label(
                hdr_gift,
                text="🤖 昨晚拟好的今日 06:00 AI 无人值守清单（零动脑派发 ➔ 09:30 验收）：",
                font=F.SMALL,
                fg=DC.ACCENT_BRIGHT,
                bg=DC.BG_STEP_ACTIVE,
            ).pack(side=tk.LEFT)

            txt_preview = tk.Text(
                gift_box,
                height=4,
                font=F.SMALL,
                fg=DC.FG_MAIN,
                bg=DC.BG_ROOT,
                relief="flat",
                padx=10,
                pady=6,
                wrap=tk.WORD,
            )
            txt_preview.insert("1.0", self.elephant_note)
            txt_preview.configure(state="disabled")
            txt_preview.pack(fill=tk.X, pady=(6, 8))

            self.btn_copy_ai = tk.Button(
                gift_box,
                text="📋 一键复制 AI 派单指令（发给 AI 干活，自己去晨峰散步护血管）",
                command=self._copy_dispatch_note,
                font=F.SMALL,
                fg="#041c13",
                bg=DC.CYAN,
                activebackground=DC.ACCENT_BRIGHT,
                activeforeground="#041c13",
                relief="flat",
                padx=14,
                pady=6,
                cursor="hand2",
            )
            self.btn_copy_ai.pack(fill=tk.X)

        tk.Label(
            body,
            text=f"昨晚几点做到「脱屏上床静默（不再看屏幕）」？\n（只考核可控的脱屏上床行为，不惩罚偶发难入睡 · 目标 {self.target_bedtime}）",
            font=F.BODY,
            fg=DC.FG_SUB,
            bg=DC.BG_CARD,
            justify="left",
        ).pack(anchor="w", pady=(10, 20))

        btn_row = tk.Frame(body, bg=DC.BG_CARD)
        btn_row.pack(fill=tk.X)

        options = [
            ("🌟 22:15 前已脱屏上床", "on_time", DC.ACCENT_BRIGHT, "#041c13"),
            ("🌙 23:00 前脱屏上床", "slightly_late", DC.AMBER, "#1f1202"),
            ("🦉 23:00 后仍在刷屏熬夜", "late", DC.BG_STEP_IDLE, DC.FG_MAIN),
        ]

        for label, tier, bg_col, fg_col in options:
            tk.Button(
                btn_row,
                text=label,
                command=lambda t=tier: self._choose(t),
                font=F.BODY,
                fg=fg_col,
                bg=bg_col,
                relief="flat",
                padx=14,
                pady=12,
                cursor="hand2",
            ).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=5)

        self.win.lift()
        self.win.focus_force()

    def _copy_dispatch_note(self) -> None:
        if not self.win or not self.win.winfo_exists() or not self.elephant_note:
            return
        self.parent.clipboard_clear()
        self.parent.clipboard_append(self.elephant_note)
        self.parent.update_idletasks()
        if hasattr(self, "btn_copy_ai") and self.btn_copy_ai.winfo_exists():
            self.btn_copy_ai.configure(
                text="✅ 已复制到剪贴板！粘贴发给 AI 后去散步吧，09:30 回来验收",
                bg="#34d399",
            )

    def _choose(self, tier: Optional[str]) -> None:
        if self._closed:
            return
        self._closed = True
        if self.win:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None
        self.on_submit(self.sleep_date, tier)
