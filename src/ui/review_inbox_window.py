"""守夜人&驯象人工单中心：待人类确认收件箱 + 每整 35m 巡检提醒卡 + 60s 电源倒计时取消条。"""

import os
import subprocess
import tkinter as tk
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.config import (
    NIGHTWATCH_POWER_VOICE_SCRIPT,
    XUNXIANG_MASTER_MINUTES,
    XUNXIANG_MASTER_TIMER_ID,
    XUNXIANG_MASTER_VOICE_SCRIPT,
)
from core.job_store import AgentJobRepository
from core.media import VoiceAnnouncer
from core.memo_store import VoiceMemoRepository
from ui.memo_window import play_gentle_chime_async
from ui.nap_window import (
    dismiss_active_bp_prompt,
    dismiss_active_free_rest_toast,
    dismiss_active_nap_prompt,
)
from ui.theme import DayTheme as C, Fonts as F

SAFE_DIRECT_EXTS = frozenset(
    {
        ".md", ".txt", ".log", ".json", ".csv", ".tsv", ".html", ".htm",
        ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
        ".mp4", ".mkv", ".mov", ".wav", ".mp3", ".xlsx", ".docx", ".pptx",
    }
)
SAFE_TEXT_CODE_EXTS = frozenset({".py", ".ts", ".tsx", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml"})
DANGEROUS_EXEC_EXTS = frozenset(
    {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".msi", ".lnk", ".hta", ".scr", ".com"}
)


def classify_artifact_open_action(raw_path: str) -> Tuple[str, str]:
    """安全审计待打开的实物/战报路径，返回 (action, detail)。
    action: 'startfile' | 'notepad' | 'reveal' | 'reject'
    - 严拒 UNC 网络路径（防 SMB NTLM 泄漏与主线程卡死）；
    - 严禁直接执行可执行脚本/二进制（改用资源管理器选中所在目录防误运行）。
    """
    p = (raw_path or "").strip()
    if not p:
        return "reject", "文件路径为空"
    if p.startswith("\\\\") or p.startswith("//"):
        return "reject", "出于安全策略，已拦截打开网络 UNC 路径"
    drive, _ = os.path.splitdrive(p)
    if drive.startswith("\\\\") or drive.startswith("//"):
        return "reject", "出于安全策略，已拦截打开网络 UNC 路径"

    norm = os.path.normpath(p)
    if not os.path.exists(norm):
        return "reject", f"找不到实物文件路径：{norm}"
    if os.path.isdir(norm):
        return "startfile", norm

    ext = os.path.splitext(norm)[1].lower()
    if ext in DANGEROUS_EXEC_EXTS:
        return "reveal", norm
    if ext in SAFE_DIRECT_EXTS:
        return "startfile", norm
    if ext in SAFE_TEXT_CODE_EXTS:
        return "notepad", norm
    return "reveal", norm

_active_inbox: Optional["ReviewInboxWindow"] = None
_active_review_toast: Optional[tk.Toplevel] = None
_active_review_speak_job: Optional[str] = None
_active_review_autodismiss_job: Optional[str] = None
_active_power_toast: Optional[tk.Toplevel] = None

POWER_MODE_LABELS = {
    "sleep": "S3 深度睡眠",
    "hibernate": "系统休眠",
    "shutdown": "温和软关机",
    "none": "保持待命",
}

OUTCOME_BADGES = {
    "pass": ("✅ 已达标待拍板", C.ACCENT_BRIGHT, "#041c13"),
    "partial": ("⚠️ 早停局部成果", C.AMBER, "#1f1202"),
    "blocked": ("⛔ 遇阻已隔离", C.DANGER, "#ffffff"),
    "timeout": ("⏰ 超时未交卷", C.DANGER, "#ffffff"),
}


def dismiss_active_review_toast() -> None:
    global _active_review_toast, _active_review_speak_job, _active_review_autodismiss_job
    win = _active_review_toast
    speak_job = _active_review_speak_job
    dismiss_job = _active_review_autodismiss_job
    _active_review_toast = None
    _active_review_speak_job = None
    _active_review_autodismiss_job = None
    if win is not None:
        for job in (speak_job, dismiss_job):
            if job is not None:
                try:
                    if win.winfo_exists():
                        win.after_cancel(job)
                except tk.TclError:
                    pass
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass


def dismiss_active_power_toast() -> None:
    global _active_power_toast
    win = _active_power_toast
    _active_power_toast = None
    if win is not None:
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass


def refresh_active_inbox_if_open() -> None:
    """若收件箱窗口正打开，则刷新其内容与总台 10m 沙漏状态。"""
    if _active_inbox is not None and _active_inbox.is_alive():
        _active_inbox._render()


def open_review_inbox(
    parent: tk.Tk,
    job_repo: AgentJobRepository,
    on_changed: Optional[Callable[[], None]] = None,
    memo_repo: Optional[VoiceMemoRepository] = None,
) -> "ReviewInboxWindow":
    """单例打开或置顶刷新「📥 Agent 待人类确认收件箱」。"""
    global _active_inbox
    if _active_inbox is not None and _active_inbox.is_alive():
        _active_inbox.job_repo = job_repo
        if on_changed is not None:
            _active_inbox.on_changed = on_changed
        if memo_repo is not None:
            _active_inbox.memo_repo = memo_repo
        _active_inbox.refresh_and_focus()
        return _active_inbox
    dlg = ReviewInboxWindow(
        parent=parent,
        job_repo=job_repo,
        on_changed=on_changed,
        memo_repo=memo_repo,
    )
    _active_inbox = dlg
    dlg.show()
    return dlg


def show_review_inbox_toast(
    parent: tk.Tk,
    review_time: str,
    pending_count: int,
    top_titles: List[str],
    voice: VoiceAnnouncer,
    on_open_inbox: Callable[[], None],
    interval_minutes: int = 35,
) -> None:
    """每整 35 分钟驯象人收件箱批处理巡检提醒卡（仅在存在 pending 交付物时触发）。"""
    global _active_review_toast, _active_review_speak_job, _active_review_autodismiss_job
    if _active_review_toast is not None:
        voice.stop()
    dismiss_active_review_toast()

    toast = tk.Toplevel(parent)
    _active_review_toast = toast
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    toast.configure(bg=C.CYAN)

    w, h = 512, 204
    sw = toast.winfo_screenwidth()
    toast.geometry(f"{w}x{h}+{sw - w - 28}+36")

    inner = tk.Frame(toast, bg=C.BG_CARD, padx=20, pady=15)
    inner.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

    top_row = tk.Frame(inner, bg=C.BG_CARD)
    top_row.pack(fill=tk.X)

    header_text = f"🐘 {review_time} 驯象人巡检 · {pending_count} 项交付物待批阅（总台{XUNXIANG_MASTER_MINUTES}m）"
    tk.Label(
        top_row,
        text=header_text,
        font=F.H3,
        fg=C.CYAN,
        bg=C.BG_CARD,
    ).pack(side=tk.LEFT)

    def _close_quiet() -> None:
        voice.stop()
        dismiss_active_review_toast()

    tk.Button(
        top_row,
        text="✕",
        command=_close_quiet,
        font=F.SMALL,
        fg=C.FG_MUTED,
        bg=C.BG_CARD,
        relief="flat",
        bd=0,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    lines = "\n".join(f"• {t[:54]}" for t in top_titles[:3]) or "• 打开收件箱查看全部待确认成果"
    tk.Label(
        inner,
        text=lines,
        font=F.BODY,
        fg=C.FG_SUB,
        bg=C.BG_CARD,
        wraplength=464,
        justify="left",
    ).pack(anchor="w", pady=(8, 12))

    def _open_now() -> None:
        voice.stop()
        dismiss_active_review_toast()
        on_open_inbox()

    btn_row = tk.Frame(inner, bg=C.BG_CARD)
    btn_row.pack(fill=tk.X)

    tk.Button(
        btn_row,
        text=f"📂 立即打开收件箱看验收台 ({pending_count})",
        command=_open_now,
        font=F.SMALL,
        fg="#041c13",
        bg=C.CYAN,
        activebackground=C.ACCENT_BRIGHT,
        activeforeground="#041c13",
        relief="flat",
        padx=14,
        pady=5,
        cursor="hand2",
    ).pack(side=tk.LEFT)

    tk.Button(
        btn_row,
        text=f"⏰ 下个 {interval_minutes}m 再喊",
        command=_close_quiet,
        font=F.SMALL,
        fg=C.FG_MUTED,
        bg=C.BG_STEP_IDLE,
        relief="flat",
        padx=12,
        pady=5,
        cursor="hand2",
    ).pack(side=tk.RIGHT)

    play_gentle_chime_async()
    digest_speech = (
        f"工作确认节拍到了，收件箱里有 {pending_count} 项新交付物待批阅，"
        f"点开收件箱将自动开启总台{XUNXIANG_MASTER_MINUTES}分钟批阅发包沙漏。"
    )

    def _speak_digest() -> None:
        global _active_review_speak_job
        _active_review_speak_job = None
        try:
            if _active_review_toast is toast and toast.winfo_exists():
                voice.speak(digest_speech, rate_override=-1)
        except tk.TclError:
            pass

    try:
        _active_review_speak_job = toast.after(340, _speak_digest)
    except tk.TclError:
        pass

    def _auto_dismiss() -> None:
        global _active_review_autodismiss_job
        _active_review_autodismiss_job = None
        if _active_review_toast is toast:
            dismiss_active_review_toast()

    try:
        _active_review_autodismiss_job = toast.after(40000, _auto_dismiss)
    except tk.TclError:
        pass


def show_power_countdown_toast(
    parent: tk.Tk,
    mode: str,
    countdown_sec: int,
    jobs: List[Dict[str, Any]],
    voice: VoiceAnnouncer,
    on_confirm_power: Callable[[str], None],
) -> None:
    """全部守夜人交卷且主人在电脑前时弹出的 60s 可视化倒计时取消条。"""
    global _active_power_toast
    dismiss_active_power_toast()
    dismiss_active_review_toast()
    dismiss_active_nap_prompt()
    dismiss_active_bp_prompt()
    dismiss_active_free_rest_toast()

    voice.speak(NIGHTWATCH_POWER_VOICE_SCRIPT, rate_override=-1)

    toast = tk.Toplevel(parent)
    _active_power_toast = toast
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    toast.configure(bg=C.AMBER)

    w, h = 520, 196
    sw = toast.winfo_screenwidth()
    toast.geometry(f"{w}x{h}+{sw - w - 28}+36")

    inner = tk.Frame(toast, bg=C.BG_CARD, padx=20, pady=15)
    inner.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)

    mode_label = POWER_MODE_LABELS.get(mode, mode)
    remain = [max(5, int(countdown_sec))]
    canceled = [False]

    lbl_title = tk.Label(
        inner,
        text=f"🦉 全部守夜人已交卷 · {remain[0]} 秒后安全进入「{mode_label}」",
        font=F.H3,
        fg=C.AMBER,
        bg=C.BG_CARD,
    )
    lbl_title.pack(anchor="w")

    job_desc = "、".join(str(j.get("project") or j.get("title") or "") for j in jobs[:3])
    tk.Label(
        inner,
        text=(
            f"已归档至待确认收件箱：{job_desc or '本批守夜人任务'}（共 {len(jobs)} 项）。\n"
            "若你正在使用电脑，请点击下方按钮取消；否则倒计时后将经五重门禁自动休息。"
        ),
        font=F.BODY,
        fg=C.FG_SUB,
        bg=C.BG_CARD,
        wraplength=472,
        justify="left",
    ).pack(anchor="w", pady=(8, 12))

    def _cancel() -> None:
        canceled[0] = True
        voice.stop()
        dismiss_active_power_toast()

    btn_row = tk.Frame(inner, bg=C.BG_CARD)
    btn_row.pack(fill=tk.X)

    tk.Button(
        btn_row,
        text=f"✋ 我在用电脑，取消本次{mode_label}",
        command=_cancel,
        font=F.BTN_SUB,
        fg="#1f1202",
        bg=C.AMBER,
        activebackground="#f59e0b",
        activeforeground="#1f1202",
        relief="flat",
        padx=16,
        pady=6,
        cursor="hand2",
    ).pack(side=tk.LEFT)

    def _tick() -> None:
        if canceled[0] or _active_power_toast is not toast or not toast.winfo_exists():
            return
        remain[0] -= 1
        if remain[0] <= 0:
            dismiss_active_power_toast()
            on_confirm_power(mode)
            return
        lbl_title.configure(text=f"🦉 全部守夜人已交卷 · {remain[0]} 秒后安全进入「{mode_label}」")
        toast.after(1000, _tick)

    toast.after(1000, _tick)


class ReviewInboxWindow:
    """守夜人跨项目工单中心（查看进行中 Agent + 一键打开实物对比图并确认销账）。"""

    def __init__(
        self,
        parent: tk.Tk,
        job_repo: AgentJobRepository,
        on_changed: Optional[Callable[[], None]] = None,
        memo_repo: Optional[VoiceMemoRepository] = None,
    ):
        self.parent = parent
        self.job_repo = job_repo
        self.on_changed = on_changed
        self.memo_repo = memo_repo
        self.win: Optional[tk.Toplevel] = None
        self.body_frame: Optional[tk.Frame] = None
        self.lbl_toast: Optional[tk.Label] = None
        self._quick_add_open: bool = False

    def is_alive(self) -> bool:
        return bool(self.win and self.win.winfo_exists())

    def refresh_and_focus(self) -> None:
        if not self.is_alive():
            return
        self._render()
        assert self.win is not None
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def show(self) -> None:
        self.win = tk.Toplevel(self.parent)
        self.win.title("🦉 守夜人工单中心 · Agent 运行态与待人类确认收件箱")
        self.win.configure(bg=C.BG_ROOT)
        w, h = 820, 620
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        self.win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        self.win.minsize(720, 520)
        self.win.protocol("WM_DELETE_WINDOW", self._close)

        self.body_frame = tk.Frame(self.win, bg=C.BG_ROOT, padx=24, pady=18)
        self.body_frame.pack(fill=tk.BOTH, expand=True)
        self._render()

    def _close(self) -> None:
        global _active_inbox
        if self.win:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None
        if _active_inbox is self:
            _active_inbox = None

    def _notify_changed(self) -> None:
        if self.on_changed is not None:
            try:
                self.on_changed()
            except Exception:
                pass

    def _render(self) -> None:
        if not self.body_frame:
            return
        for child in self.body_frame.winfo_children():
            child.destroy()

        grouped = self.job_repo.list_jobs()
        running = grouped["running"]
        pending = grouped["pending"]
        parked = grouped.get("parked", [])
        resolved = grouped["resolved"]

        # 顶栏
        hdr = tk.Frame(self.body_frame, bg=C.BG_ROOT)
        hdr.pack(fill=tk.X, pady=(0, 10))

        parked_part = f"   ·   🧊 暂存 ({len(parked)})" if parked else ""
        tk.Label(
            hdr,
            text=f"📥 待人类确认 ({len(pending)}){parked_part}   ·   🦉 运行中 ({len(running)})",
            font=F.H2,
            fg=C.ACCENT_BRIGHT if pending else C.FG_MAIN,
            bg=C.BG_ROOT,
        ).pack(side=tk.LEFT)

        tk.Button(
            hdr,
            text="🔄 刷新",
            command=self._render,
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_CARD,
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(6, 0))

        tk.Button(
            hdr,
            text="➕ 手动补记一条" if not self._quick_add_open else "收起补记",
            command=self._toggle_quick_add,
            font=F.SMALL,
            fg=C.CYAN,
            bg=C.BG_CARD,
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        if self.memo_repo is not None:
            active_master = self._get_active_master_timer()
            if active_master is not None:
                trig_hhmm = str(
                    active_master.get("effective_trigger_at")
                    or active_master.get("trigger_at", "")
                )[-5:]
                tk.Button(
                    hdr,
                    text=f"⏳ 总台{XUNXIANG_MASTER_MINUTES}m至{trig_hhmm} · 点此批完去放松",
                    command=self._cancel_master_timer,
                    font=F.SMALL,
                    fg="#1f1202",
                    bg=C.AMBER,
                    relief="flat",
                    padx=10,
                    pady=4,
                    cursor="hand2",
                ).pack(side=tk.RIGHT, padx=(0, 6))
            else:
                tk.Button(
                    hdr,
                    text=f"🐘 开启 {XUNXIANG_MASTER_MINUTES}m 总台沙漏",
                    command=self._arm_master_timer,
                    font=F.SMALL,
                    fg=C.AMBER,
                    bg=C.BG_CARD,
                    relief="flat",
                    padx=10,
                    pady=4,
                    cursor="hand2",
                ).pack(side=tk.RIGHT, padx=(0, 6))

        self.lbl_toast = tk.Label(
            self.body_frame,
            text="总台统一执掌 10 分钟批阅/发包沙漏（各子仓 5 分钟快聊封单不乱挂重复闹钟）；夜班守夜人清零后统一门禁休眠。",
            font=F.SMALL,
            fg=C.FG_MUTED,
            bg=C.BG_ROOT,
        )
        self.lbl_toast.pack(anchor="w", pady=(0, 10))

        if self._quick_add_open:
            self._build_quick_add_bar(self.body_frame)

        # 可滚动主体容器
        list_host = tk.Frame(self.body_frame, bg=C.BG_ROOT)
        list_host.pack(fill=tk.BOTH, expand=True)

        canvas = tk.Canvas(list_host, bg=C.BG_ROOT, highlightthickness=0)
        scrollbar = tk.Scrollbar(list_host, orient="vertical", command=canvas.yview)
        scroll_inner = tk.Frame(canvas, bg=C.BG_ROOT)
        scroll_inner.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        win_id = canvas.create_window((0, 0), window=scroll_inner, anchor="nw")
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfigure(win_id, width=e.width),
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.bind(
            "<MouseWheel>",
            lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"),
        )
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 1. 运行中区域（有才展示）
        if running:
            tk.Label(
                scroll_inner,
                text="⚙️ 正在无人值守运行（电源栅栏锁定中，全部交卷前绝不自动休眠）",
                font=F.H3,
                fg=C.AMBER,
                bg=C.BG_ROOT,
            ).pack(anchor="w", pady=(0, 6))
            for job in running:
                self._build_running_card(scroll_inner, job)

        # 2. 待人类确认主区域
        tk.Label(
            scroll_inner,
            text="📥 待我审核拍板（看实物 ➔ 满意即点销账）",
            font=F.H3,
            fg=C.CYAN,
            bg=C.BG_ROOT,
        ).pack(anchor="w", pady=(10 if running else 0, 6))

        if not pending:
            empty_box = tk.Frame(
                scroll_inner,
                bg=C.BG_CARD,
                highlightbackground=C.BORDER,
                highlightthickness=1,
                padx=20,
                pady=22,
            )
            empty_box.pack(fill=tk.X, pady=(0, 10))
            tk.Label(
                empty_box,
                text="✨ 当前零待办！所有 Agent 成果均已拍板清空，安心专注或去散步吧。",
                font=F.BODY,
                fg=C.FG_SUB,
                bg=C.BG_CARD,
            ).pack(anchor="w")
        else:
            for job in pending:
                self._build_pending_card(scroll_inner, job)

        # 3. 暂存搁置区（有才展示：待时机成熟再批，绝不参与每整 35m 提醒）
        if parked:
            tk.Label(
                scroll_inner,
                text=f"🧊 暂存搁置 ({len(parked)} 项 · 静音不提醒，随时可看实物或移回待批)",
                font=F.H3,
                fg=C.FG_SUB,
                bg=C.BG_ROOT,
            ).pack(anchor="w", pady=(14, 6))
            for job in parked:
                self._build_parked_card(scroll_inner, job)

        # 4. 近期已销账历史（最多 5 条）
        if resolved:
            tk.Label(
                scroll_inner,
                text="🗂️ 近期已确认销账（最近 5 条）",
                font=F.SMALL,
                fg=C.FG_MUTED,
                bg=C.BG_ROOT,
            ).pack(anchor="w", pady=(14, 4))
            for job in resolved[:5]:
                row = tk.Frame(scroll_inner, bg=C.BG_STEP_IDLE, padx=12, pady=6)
                row.pack(fill=tk.X, pady=2)
                tag = "已取消" if job.get("status") == "canceled" else "已销账"
                ts = str(job.get("resolved_at") or job.get("finished_at") or "")[5:16]
                tk.Label(
                    row,
                    text=f"[{tag} {ts}] [{job.get('project', '')}] {job.get('title', '')}",
                    font=F.SMALL,
                    fg=C.FG_MUTED,
                    bg=C.BG_STEP_IDLE,
                ).pack(side=tk.LEFT)

    def _toggle_quick_add(self) -> None:
        self._quick_add_open = not self._quick_add_open
        self._render()

    def _get_active_master_timer(self) -> Optional[Dict[str, Any]]:
        if self.memo_repo is None:
            return None
        return self.memo_repo.get_active_singleton_memo(XUNXIANG_MASTER_TIMER_ID)

    def _arm_master_timer(self) -> None:
        if self.memo_repo is None:
            return
        try:
            entry, newly_armed = self.memo_repo.arm_singleton_memo(
                memo_id=XUNXIANG_MASTER_TIMER_ID,
                title=f"🐘 总台 {XUNXIANG_MASTER_MINUTES}m 批阅与发包收束",
                minutes=XUNXIANG_MASTER_MINUTES,
                speak_text=XUNXIANG_MASTER_VOICE_SCRIPT,
                skip_if_active=True,
            )
        except Exception as exc:
            if self.lbl_toast and self.lbl_toast.winfo_exists():
                self.lbl_toast.configure(text=f"开启总台沙漏失败：{exc}", fg=C.DANGER)
            return
        self._render()
        self._notify_changed()
        if self.lbl_toast and self.lbl_toast.winfo_exists():
            trig = entry.get("effective_trigger_at") or entry.get("trigger_at", "")
            msg = (
                f"🐘 总台 {XUNXIANG_MASTER_MINUTES} 分钟沙漏已启动（至 {trig}），各子仓请 5 分钟内聊完封单！"
                if newly_armed
                else f"⏳ 已同步接入进行中的总台 {XUNXIANG_MASTER_MINUTES}m 沙漏（至 {trig}，未重置延长时间）。"
            )
            self.lbl_toast.configure(text=msg, fg=C.AMBER)

    def _cancel_master_timer(self) -> None:
        if self.memo_repo is None:
            return
        try:
            self.memo_repo.delete_memo(XUNXIANG_MASTER_TIMER_ID)
        except Exception as exc:
            if self.lbl_toast and self.lbl_toast.winfo_exists():
                self.lbl_toast.configure(text=f"销账总台沙漏失败：{exc}", fg=C.DANGER)
            return
        self._render()
        self._notify_changed()
        if self.lbl_toast and self.lbl_toast.winfo_exists():
            self.lbl_toast.configure(
                text="🌿 本轮批阅发包总沙漏已销账，快离开电脑去放松吧！",
                fg=C.ACCENT_BRIGHT,
            )

    def _build_quick_add_bar(self, parent: tk.Frame) -> None:
        bar = tk.Frame(
            parent,
            bg=C.BG_CARD,
            highlightbackground=C.CYAN,
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        bar.pack(fill=tk.X, pady=(0, 10))

        r1 = tk.Frame(bar, bg=C.BG_CARD)
        r1.pack(fill=tk.X, pady=(0, 6))
        tk.Label(r1, text="项目：", font=F.SMALL, fg=C.FG_SUB, bg=C.BG_CARD).pack(side=tk.LEFT)
        ent_proj = tk.Entry(r1, width=18, font=F.SMALL, fg=C.FG_MAIN, bg=C.BG_ROOT, insertbackground=C.CYAN, relief="flat", bd=4)
        ent_proj.pack(side=tk.LEFT, padx=(4, 12))
        tk.Label(r1, text="待确认项：", font=F.SMALL, fg=C.FG_SUB, bg=C.BG_CARD).pack(side=tk.LEFT)
        ent_title = tk.Entry(r1, font=F.SMALL, fg=C.FG_MAIN, bg=C.BG_ROOT, insertbackground=C.CYAN, relief="flat", bd=4)
        ent_title.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 10))

        def _submit() -> None:
            p = ent_proj.get().strip() or "通用"
            t = ent_title.get().strip()
            if not t:
                return
            self.job_repo.submit_pending_review(project=p, title=t, summary="手动补记待确认事项")
            self._quick_add_open = False
            self._notify_changed()
            self._render()

        tk.Button(
            r1,
            text="加入收件箱",
            command=_submit,
            font=F.SMALL,
            fg="#041c13",
            bg=C.CYAN,
            relief="flat",
            padx=12,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

    def _build_running_card(self, parent: tk.Frame, job: Dict[str, Any]) -> None:
        card = tk.Frame(
            parent,
            bg=C.BG_CARD,
            highlightbackground=C.AMBER,
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        card.pack(fill=tk.X, pady=(0, 6))

        top = tk.Frame(card, bg=C.BG_CARD)
        top.pack(fill=tk.X)
        pol = POWER_MODE_LABELS.get(str(job.get("power_policy", "none")), "保持待命")
        cutoff_s = str(job.get("cutoff_at") or "")[5:16]
        tk.Label(
            top,
            text=f"🟢 [{job.get('project', '')}] {job.get('title', '')}",
            font=F.BODY,
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
        ).pack(side=tk.LEFT)

        tk.Button(
            top,
            text="⏹️ 手动中止",
            command=lambda jid=str(job.get("id", "")): self._cancel_job(jid),
            font=F.SMALL,
            fg=C.DANGER,
            bg=C.BG_STEP_IDLE,
            relief="flat",
            padx=10,
            pady=2,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        tk.Label(
            card,
            text=f"硬截止：{cutoff_s or '未设'}   ·   完工策略：{pol}   ·   工单号：{job.get('id', '')}",
            font=F.SMALL,
            fg=C.FG_MUTED,
            bg=C.BG_CARD,
        ).pack(anchor="w", pady=(4, 0))

    def _build_pending_card(self, parent: tk.Frame, job: Dict[str, Any]) -> None:
        outcome = str(job.get("outcome", "pass"))
        badge_txt, badge_bg, badge_fg = OUTCOME_BADGES.get(
            outcome, ("📥 待确认", C.CYAN, "#041c13")
        )
        card = tk.Frame(
            parent,
            bg=C.BG_CARD,
            highlightbackground=C.BORDER,
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        card.pack(fill=tk.X, pady=(0, 8))

        top = tk.Frame(card, bg=C.BG_CARD)
        top.pack(fill=tk.X)

        tk.Label(
            top,
            text=f" {badge_txt} ",
            font=F.SMALL,
            fg=badge_fg,
            bg=badge_bg,
            padx=6,
            pady=1,
        ).pack(side=tk.LEFT, padx=(0, 8))

        tk.Label(
            top,
            text=f"[{job.get('project', '')}] {job.get('title', '')}",
            font=F.BODY,
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
        ).pack(side=tk.LEFT)

        fin_ts = str(job.get("finished_at") or job.get("registered_at") or "")[5:16]
        tk.Label(
            top,
            text=fin_ts,
            font=F.SMALL,
            fg=C.FG_MUTED,
            bg=C.BG_CARD,
        ).pack(side=tk.RIGHT)

        summary = str(job.get("summary") or "").strip()
        if summary:
            tk.Label(
                card,
                text=summary,
                font=F.SMALL,
                fg=C.FG_SUB,
                bg=C.BG_CARD,
                wraplength=730,
                justify="left",
            ).pack(anchor="w", pady=(6, 0))

        art = str(job.get("artifact_path") or "").strip()
        btn_row = tk.Frame(card, bg=C.BG_CARD)
        btn_row.pack(fill=tk.X, pady=(8, 0))

        # 先 pack 右侧核心操作按钮，防止长文件名把暂存/销账按钮挤出窄窗可视区
        tk.Button(
            btn_row,
            text="✅ 已确认销账",
            command=lambda jid=str(job.get("id", "")): self._resolve_job(jid),
            font=F.SMALL,
            fg="#041c13",
            bg=C.ACCENT_BRIGHT,
            relief="flat",
            padx=12,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        tk.Button(
            btn_row,
            text="🔧 待打磨",
            command=lambda jid=str(job.get("id", "")): self._park_job(jid, "还有细节待打磨"),
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_STEP_IDLE,
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(0, 6))

        tk.Button(
            btn_row,
            text="🌐 等网络",
            command=lambda jid=str(job.get("id", "")): self._park_job(jid, "网络环境待恢复"),
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_STEP_IDLE,
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(0, 6))

        if art:
            disp_name = os.path.basename(os.path.normpath(art)) or art
            if len(disp_name) > 22:
                disp_name = disp_name[:20] + "…"
            tk.Button(
                btn_row,
                text=f"📂 打开实物 ({disp_name})",
                command=lambda p=art: self._open_artifact(p),
                font=F.SMALL,
                fg="#041c13",
                bg=C.CYAN,
                relief="flat",
                padx=12,
                pady=4,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

    def _build_parked_card(self, parent: tk.Frame, job: Dict[str, Any]) -> None:
        card = tk.Frame(
            parent,
            bg=C.BG_STEP_IDLE,
            highlightbackground=C.BORDER,
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        card.pack(fill=tk.X, pady=(0, 6))

        top = tk.Frame(card, bg=C.BG_STEP_IDLE)
        top.pack(fill=tk.X)

        pts = str(job.get("parked_at") or job.get("finished_at") or "")[5:16]
        tk.Label(
            top,
            text=pts,
            font=F.SMALL,
            fg=C.FG_MUTED,
            bg=C.BG_STEP_IDLE,
        ).pack(side=tk.RIGHT)

        reason = str(job.get("park_reason") or "暂存搁置").strip()
        if len(reason) > 14:
            reason = reason[:13] + "…"
        tk.Label(
            top,
            text=f" 🧊 {reason} ",
            font=F.SMALL,
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
            padx=6,
            pady=1,
        ).pack(side=tk.LEFT, padx=(0, 8))

        tk.Label(
            top,
            text=f"[{job.get('project', '')}] {job.get('title', '')}",
            font=F.BODY,
            fg=C.FG_SUB,
            bg=C.BG_STEP_IDLE,
        ).pack(side=tk.LEFT)

        summary = str(job.get("summary") or "").strip()
        if summary:
            tk.Label(
                card,
                text=summary,
                font=F.SMALL,
                fg=C.FG_MUTED,
                bg=C.BG_STEP_IDLE,
                wraplength=730,
                justify="left",
            ).pack(anchor="w", pady=(5, 0))

        art = str(job.get("artifact_path") or "").strip()
        btn_row = tk.Frame(card, bg=C.BG_STEP_IDLE)
        btn_row.pack(fill=tk.X, pady=(7, 0))

        tk.Button(
            btn_row,
            text="✅ 已确认销账",
            command=lambda jid=str(job.get("id", "")): self._resolve_job(jid),
            font=F.SMALL,
            fg="#041c13",
            bg=C.ACCENT,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        tk.Button(
            btn_row,
            text="↩️ 移回待批",
            command=lambda jid=str(job.get("id", "")): self._unpark_job(jid),
            font=F.SMALL,
            fg=C.CYAN,
            bg=C.BG_CARD,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(0, 6))

        if art:
            disp_name = os.path.basename(os.path.normpath(art)) or art
            if len(disp_name) > 22:
                disp_name = disp_name[:20] + "…"
            tk.Button(
                btn_row,
                text=f"📂 打开实物 ({disp_name})",
                command=lambda p=art: self._open_artifact(p),
                font=F.SMALL,
                fg=C.CYAN,
                bg=C.BG_CARD,
                relief="flat",
                padx=10,
                pady=3,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

    def _open_artifact(self, path: str) -> None:
        action, target = classify_artifact_open_action(path)
        if action == "reject":
            if self.lbl_toast and self.lbl_toast.winfo_exists():
                self.lbl_toast.configure(text=f"⚠️ {target}", fg=C.DANGER)
            return
        try:
            if action == "startfile":
                os.startfile(target)  # type: ignore[attr-defined]
            elif action == "notepad":
                subprocess.Popen(["notepad.exe", target])
            else:
                subprocess.Popen(["explorer.exe", f"/select,{target}"])
                if self.lbl_toast and self.lbl_toast.winfo_exists():
                    self.lbl_toast.configure(
                        text=f"🛡️ 非直接预览类型，已在资源管理器为你定位文件（不自动执行）：{os.path.basename(target)}",
                        fg=C.AMBER,
                    )
        except Exception as exc:
            if self.lbl_toast and self.lbl_toast.winfo_exists():
                self.lbl_toast.configure(text=f"⚠️ 无法打开文件：{exc}", fg=C.DANGER)

    def _park_job(self, job_id: str, reason: str = "") -> None:
        if self.job_repo.park_job(job_id, reason=reason):
            self._notify_changed()
            self._render()
            if self.lbl_toast and self.lbl_toast.winfo_exists():
                self.lbl_toast.configure(
                    text=f"🧊 已移入暂存搁置区（{reason or '暂存搁置'} · 不再参与每 35m 提醒）",
                    fg=C.CYAN,
                )

    def _unpark_job(self, job_id: str) -> None:
        if self.job_repo.unpark_job(job_id):
            self._notify_changed()
            self._render()
            if self.lbl_toast and self.lbl_toast.winfo_exists():
                self.lbl_toast.configure(
                    text="↩️ 已移回「待我审核拍板」队列",
                    fg=C.AMBER,
                )

    def _resolve_job(self, job_id: str) -> None:
        self.job_repo.resolve_job(job_id)
        self._notify_changed()
        self._render()

    def _cancel_job(self, job_id: str) -> None:
        self.job_repo.cancel_job(job_id)
        self._notify_changed()
        self._render()
