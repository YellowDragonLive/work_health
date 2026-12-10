"""语音定时备忘弹窗与管理面板（清脆提示音 + 中文 TTS 语音播报 + 一键推迟/完成）。"""

import logging
import threading
import tkinter as tk
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

try:
    import winsound
except ImportError:  # pragma: no cover
    winsound = None  # type: ignore[assignment]

from core.media import VoiceAnnouncer
from core.memo_store import VoiceMemoRepository
from ui.theme import DayTheme as C, Fonts as F

_active_memo_manager: Optional["VoiceMemoManagerWindow"] = None
_active_memo_toast: Optional[tk.Toplevel] = None
_active_memo_toast_items: List[Dict[str, Any]] = []
_active_toast_speak_job: Optional[str] = None


def play_gentle_chime_async() -> None:
    """后台播放一声清脆柔和的双音上升提示音，避免阻塞 Tkinter 主线程。"""
    def _worker() -> None:
        if winsound is None:
            return
        try:
            winsound.Beep(880, 120)
            winsound.Beep(1175, 180)
        except Exception:
            try:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                pass

    t = threading.Thread(target=_worker, daemon=True)
    t.start()


def _cancel_toast_speak_job(win: Optional[tk.Toplevel]) -> None:
    global _active_toast_speak_job
    job = _active_toast_speak_job
    _active_toast_speak_job = None
    if job is not None and win is not None:
        try:
            if win.winfo_exists():
                win.after_cancel(job)
        except tk.TclError:
            pass


def dismiss_active_memo_toast() -> None:
    global _active_memo_toast, _active_memo_toast_items
    win = _active_memo_toast
    _cancel_toast_speak_job(win)
    _active_memo_toast = None
    _active_memo_toast_items = []
    if win is not None:
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass


def show_voice_memo_toast(
    parent: tk.Tk,
    memos: List[Dict[str, Any]],
    voice: VoiceAnnouncer,
    memo_repo: VoiceMemoRepository,
    on_changed: Optional[Callable[[], None]] = None,
    on_open_manager: Optional[Callable[[], None]] = None,
) -> Optional[tk.Toplevel]:
    """到点弹出右下角声音备忘浮窗，先响柔和提示音再播报中文语音。

    - 若前一个浮窗尚未被用户确认而紧接着又来新备忘，自动将未确认条目合并展示，不粗暴丢弃；
    - 延迟播报绑定在浮窗自身的 after 句柄上，点按钮或关闭时立即 cancel 杜绝竞态。
    """
    global _active_memo_toast, _active_memo_toast_items, _active_toast_speak_job
    if not memos:
        return None
    try:
        if not parent.winfo_exists():
            return None
    except tk.TclError:
        return None

    # 若已有未确认浮窗存活，合并旧条目（按 id 去重，新条目在前）避免遗漏确认/推迟入口
    merged: List[Dict[str, Any]] = []
    seen_ids = set()
    existing_alive = False
    if _active_memo_toast is not None:
        try:
            existing_alive = bool(_active_memo_toast.winfo_exists())
        except tk.TclError:
            existing_alive = False
    prior_items = list(_active_memo_toast_items) if existing_alive else []
    for item in list(memos) + prior_items:
        mid = str(item.get("id", ""))
        if mid and mid in seen_ids:
            continue
        if mid:
            seen_ids.add(mid)
        merged.append(dict(item))

    dismiss_active_memo_toast()

    win = tk.Toplevel(parent)
    _active_memo_toast = win
    _active_memo_toast_items = list(merged)
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.configure(bg=C.BG_CARD)

    need_chime = any(bool(m.get("chime", True)) for m in memos)
    speak_parts = [
        str(m.get("speak_text") or f"定时备忘提醒：{m.get('title', '')}").strip()
        for m in memos
    ]
    combined_speech = "。 ".join(p for p in speak_parts if p)

    def _speak_now() -> None:
        global _active_toast_speak_job
        _cancel_toast_speak_job(win)
        if not combined_speech:
            return
        try:
            if not win.winfo_exists():
                return
        except tk.TclError:
            return
        if need_chime:
            play_gentle_chime_async()

            def _delayed_speak() -> None:
                global _active_toast_speak_job
                _active_toast_speak_job = None
                try:
                    if win.winfo_exists():
                        voice.speak(combined_speech)
                except tk.TclError:
                    pass

            try:
                _active_toast_speak_job = win.after(340, _delayed_speak)
                return
            except tk.TclError:
                return
        voice.speak(combined_speech)

    outer = tk.Frame(
        win,
        bg=C.BG_CARD,
        highlightbackground=C.AMBER,
        highlightthickness=2,
        padx=18,
        pady=14,
    )
    outer.pack(fill=tk.BOTH, expand=True)

    header = tk.Frame(outer, bg=C.BG_CARD)
    header.pack(fill=tk.X, pady=(0, 8))
    now_hm = datetime.now().strftime("%H:%M")
    tk.Label(
        header,
        text=f"⏰ 语音定时备忘 · {now_hm}",
        font=F.H3,
        fg=C.AMBER,
        bg=C.BG_CARD,
    ).pack(side=tk.LEFT)

    if on_open_manager is not None:
        tk.Button(
            header,
            text="管理全部",
            command=lambda: (dismiss_active_memo_toast(), on_open_manager()),
            font=F.SMALL,
            fg=C.CYAN,
            bg=C.BG_CARD,
            relief="flat",
            cursor="hand2",
        ).pack(side=tk.RIGHT)

    visible_memos = merged[:3]
    for m in visible_memos:
        item_box = tk.Frame(outer, bg=C.BG_ROOT, padx=12, pady=8)
        item_box.pack(fill=tk.X, pady=(0, 8))
        rep_tag = f"每天 {m.get('trigger_at', '')}" if m.get("repeat") == "daily" else f"单次 {m.get('trigger_at', '')}"
        tk.Label(
            item_box,
            text=f"{m.get('title', '语音备忘')}   [{rep_tag}]",
            font=F.BODY,
            fg=C.FG_MAIN,
            bg=C.BG_ROOT,
            anchor="w",
            justify=tk.LEFT,
            wraplength=360,
        ).pack(fill=tk.X)
        speak_preview = str(m.get("speak_text") or "").strip()
        if speak_preview:
            tk.Label(
                item_box,
                text=speak_preview,
                font=F.SMALL,
                fg=C.FG_SUB,
                bg=C.BG_ROOT,
                anchor="w",
                justify=tk.LEFT,
                wraplength=360,
            ).pack(fill=tk.X, pady=(3, 0))

    overflow_cnt = len(merged) - len(visible_memos)
    if overflow_cnt > 0:
        tk.Label(
            outer,
            text=f"（另有 {overflow_cnt} 条同期待确认备忘，以下操作将一并生效）",
            font=F.SMALL,
            fg=C.AMBER,
            bg=C.BG_CARD,
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 6))

    memo_targets = [
        (str(m.get("id", "")), str(m.get("created_at") or ""))
        for m in merged
        if m.get("id")
    ]

    def _do_done() -> None:
        _cancel_toast_speak_job(win)
        for mid, cid in memo_targets:
            try:
                memo_repo.mark_done(mid, expected_created_at=cid or None)
            except Exception:
                logging.error("标记备忘完成失败: %s", mid, exc_info=True)
        dismiss_active_memo_toast()
        if on_changed is not None:
            on_changed()

    def _do_snooze() -> None:
        _cancel_toast_speak_job(win)
        snoozed_any = False
        for mid, cid in memo_targets:
            try:
                if memo_repo.snooze_memo(mid, minutes=10, expected_created_at=cid or None) is not None:
                    snoozed_any = True
            except Exception:
                logging.error("推迟备忘失败: %s", mid, exc_info=True)
        dismiss_active_memo_toast()
        if snoozed_any:
            voice.speak("好的，已为您推迟十分钟后再提醒。")
        if on_changed is not None:
            on_changed()

    btns = tk.Frame(outer, bg=C.BG_CARD)
    btns.pack(fill=tk.X, pady=(4, 0))

    tk.Button(
        btns,
        text="✅ 知道了",
        command=_do_done,
        font=F.BTN_SUB,
        fg="#041c13",
        bg=C.ACCENT_BRIGHT,
        relief="flat",
        padx=14,
        pady=7,
        cursor="hand2",
    ).pack(side=tk.LEFT, padx=(0, 8))

    tk.Button(
        btns,
        text="⏰ 10分钟后再喊",
        command=_do_snooze,
        font=F.BTN_SUB,
        fg="#1f1202",
        bg=C.AMBER,
        relief="flat",
        padx=12,
        pady=7,
        cursor="hand2",
    ).pack(side=tk.LEFT, padx=(0, 8))

    tk.Button(
        btns,
        text="🔊 再听一遍",
        command=_speak_now,
        font=F.BTN_SUB,
        fg=C.FG_MAIN,
        bg=C.BG_STEP_IDLE,
        relief="flat",
        padx=10,
        pady=7,
        cursor="hand2",
    ).pack(side=tk.LEFT)

    win.update_idletasks()
    w = max(410, win.winfo_reqwidth())
    h = win.winfo_reqheight()
    sw = win.winfo_screenwidth()
    sh = win.winfo_screenheight()
    win.geometry(f"{w}x{h}+{sw - w - 26}+{sh - h - 72}")

    _speak_now()
    return win


def open_voice_memo_manager(
    parent: tk.Tk,
    memo_repo: VoiceMemoRepository,
    voice: VoiceAnnouncer,
    on_changed: Optional[Callable[[], None]] = None,
) -> "VoiceMemoManagerWindow":
    """单例打开或置顶「⏰ 语音定时备忘」管理窗口。"""
    global _active_memo_manager
    if _active_memo_manager is not None and _active_memo_manager.is_alive():
        _active_memo_manager.refresh_and_focus()
        return _active_memo_manager
    dlg = VoiceMemoManagerWindow(
        parent=parent,
        memo_repo=memo_repo,
        voice=voice,
        on_changed=on_changed,
    )
    _active_memo_manager = dlg
    dlg.show()
    return dlg


def _default_next_once_str() -> str:
    return (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")


class VoiceMemoManagerWindow:
    """语音定时备忘管理面板：查看全部定时播报、快速新增、一键试听与删改。"""

    def __init__(
        self,
        parent: tk.Tk,
        memo_repo: VoiceMemoRepository,
        voice: VoiceAnnouncer,
        on_changed: Optional[Callable[[], None]] = None,
    ):
        self.parent = parent
        self.memo_repo = memo_repo
        self.voice = voice
        self.on_changed = on_changed
        self.win: Optional[tk.Toplevel] = None
        self.canvas: Optional[tk.Canvas] = None
        self.list_frame: Optional[tk.Frame] = None
        self.status_lbl: Optional[tk.Label] = None
        self._preview_speak_job: Optional[str] = None
        self._title_var = tk.StringVar()
        self._time_var = tk.StringVar(value=_default_next_once_str())
        self._repeat_var = tk.StringVar(value="once")
        self._speak_var = tk.StringVar()

    def is_alive(self) -> bool:
        return bool(self.win and self.win.winfo_exists())

    def refresh_and_focus(self) -> None:
        if not self.is_alive() or self.win is None:
            return
        self._render_list()
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def show(self) -> None:
        win = tk.Toplevel(self.parent)
        self.win = win
        win.title("⏰ Work Health · 语音定时备忘")
        win.configure(bg=C.BG_ROOT)
        win.resizable(True, True)
        win.protocol("WM_DELETE_WINDOW", self._on_close)

        root = tk.Frame(win, bg=C.BG_ROOT, padx=20, pady=16)
        root.pack(fill=tk.BOTH, expand=True)

        # Header
        hdr = tk.Frame(root, bg=C.BG_ROOT)
        hdr.pack(fill=tk.X, pady=(0, 12))
        tk.Label(
            hdr,
            text="⏰ 语音定时备忘（到点响铃 + 中文语音播报）",
            font=F.H2,
            fg=C.AMBER,
            bg=C.BG_ROOT,
        ).pack(side=tk.LEFT)
        tk.Button(
            hdr,
            text="🔄 刷新",
            command=self._render_list,
            font=F.SMALL,
            fg=C.FG_SUB,
            bg=C.BG_CARD,
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        # Quick add card
        add_card = tk.Frame(
            root,
            bg=C.BG_CARD,
            highlightbackground=C.BORDER,
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        add_card.pack(fill=tk.X, pady=(0, 12))

        row1 = tk.Frame(add_card, bg=C.BG_CARD)
        row1.pack(fill=tk.X, pady=(0, 8))
        tk.Label(row1, text="标题：", font=F.SMALL, fg=C.FG_SUB, bg=C.BG_CARD).pack(side=tk.LEFT)
        tk.Entry(
            row1,
            textvariable=self._title_var,
            font=F.BODY,
            bg=C.BG_ROOT,
            fg=C.FG_MAIN,
            insertbackground=C.FG_MAIN,
            relief="flat",
            width=26,
        ).pack(side=tk.LEFT, padx=(4, 12))

        tk.Radiobutton(
            row1,
            text="单次",
            variable=self._repeat_var,
            value="once",
            command=self._on_repeat_changed,
            font=F.SMALL,
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
            selectcolor=C.BG_ROOT,
            activebackground=C.BG_CARD,
        ).pack(side=tk.LEFT)
        tk.Radiobutton(
            row1,
            text="每天",
            variable=self._repeat_var,
            value="daily",
            command=self._on_repeat_changed,
            font=F.SMALL,
            fg=C.FG_MAIN,
            bg=C.BG_CARD,
            selectcolor=C.BG_ROOT,
            activebackground=C.BG_CARD,
        ).pack(side=tk.LEFT, padx=(4, 12))

        tk.Label(row1, text="时间：", font=F.SMALL, fg=C.FG_SUB, bg=C.BG_CARD).pack(side=tk.LEFT)
        tk.Entry(
            row1,
            textvariable=self._time_var,
            font=F.BODY,
            bg=C.BG_ROOT,
            fg=C.CYAN,
            insertbackground=C.CYAN,
            relief="flat",
            width=18,
        ).pack(side=tk.LEFT, padx=(4, 0))

        row2 = tk.Frame(add_card, bg=C.BG_CARD)
        row2.pack(fill=tk.X)
        tk.Label(row2, text="语音：", font=F.SMALL, fg=C.FG_SUB, bg=C.BG_CARD).pack(side=tk.LEFT)
        tk.Entry(
            row2,
            textvariable=self._speak_var,
            font=F.BODY,
            bg=C.BG_ROOT,
            fg=C.FG_MAIN,
            insertbackground=C.FG_MAIN,
            relief="flat",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 10))

        tk.Button(
            row2,
            text="➕ 添加定时语音",
            command=self._on_add_clicked,
            font=F.BTN_SUB,
            fg="#041c13",
            bg=C.ACCENT_BRIGHT,
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.status_lbl = tk.Label(
            root,
            text="支持 AI 对话自动写入，也支持上方手动新增（单次如 2026-12-08 20:30 或 20:30，每天如 07:00）",
            font=F.SMALL,
            fg=C.FG_MUTED,
            bg=C.BG_ROOT,
            anchor="w",
        )
        self.status_lbl.pack(fill=tk.X, pady=(0, 8))

        # Scrollable list container（独立 list_host + 宽度自适应 + 窗口级滚轮）
        list_host = tk.Frame(root, bg=C.BG_ROOT)
        list_host.pack(fill=tk.BOTH, expand=True)

        canvas = tk.Canvas(list_host, bg=C.BG_ROOT, highlightthickness=0)
        scrollbar = tk.Scrollbar(list_host, orient="vertical", command=canvas.yview)
        self.canvas = canvas
        self.list_frame = tk.Frame(canvas, bg=C.BG_ROOT)
        win_id = canvas.create_window((0, 0), window=self.list_frame, anchor="nw")

        self.list_frame.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfigure(win_id, width=e.width),
        )
        win.bind(
            "<MouseWheel>",
            lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), "units") if e.delta else None,
        )

        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self._render_list()

        win.update_idletasks()
        w, h = 760, 560
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def _on_repeat_changed(self) -> None:
        cur = self._time_var.get().strip()
        if self._repeat_var.get() == "daily":
            if len(cur) > 5 or not cur:
                self._time_var.set("07:00")
        else:
            if len(cur) <= 5 or not cur:
                self._time_var.set(_default_next_once_str())

    def _on_add_clicked(self) -> None:
        title = self._title_var.get().strip()
        trig = self._time_var.get().strip()
        rep = self._repeat_var.get().strip()
        speak = self._speak_var.get().strip()
        try:
            self.memo_repo.add_memo(
                title=title,
                trigger_at=trig,
                speak_text=speak,
                repeat=rep,
            )
            self._title_var.set("")
            self._speak_var.set("")
            if self.status_lbl is not None:
                self.status_lbl.configure(text=f"✅ 已添加语音定时备忘：{title}", fg=C.ACCENT_BRIGHT)
            self._render_list()
            if self.on_changed is not None:
                self.on_changed()
        except Exception as exc:
            if self.status_lbl is not None:
                self.status_lbl.configure(text=f"⚠️ 添加失败：{exc}", fg=C.DANGER)

    def _preview_speak(self, speak_txt: str) -> None:
        if self.win is None:
            return
        if self._preview_speak_job is not None:
            try:
                self.win.after_cancel(self._preview_speak_job)
            except tk.TclError:
                pass
            self._preview_speak_job = None
        play_gentle_chime_async()

        def _go() -> None:
            self._preview_speak_job = None
            if self.is_alive():
                self.voice.speak(speak_txt)

        try:
            self._preview_speak_job = self.win.after(340, _go)
        except tk.TclError:
            pass

    def _render_list(self) -> None:
        if self.list_frame is None:
            return
        for child in self.list_frame.winfo_children():
            child.destroy()

        items = self.memo_repo.list_memos(include_archived=False)
        if not items:
            tk.Label(
                self.list_frame,
                text="暂无待响的语音备忘。可在上方快速新增，或直接在 AI 对话里让我按时间帮你登记。",
                font=F.BODY,
                fg=C.FG_MUTED,
                bg=C.BG_ROOT,
                pady=30,
            ).pack(fill=tk.X)
            return

        today_str = datetime.now().strftime("%Y-%m-%d")
        for m in items:
            mid = str(m.get("id", ""))
            is_daily = m.get("repeat") == "daily"
            is_fired = m.get("status") == "fired"
            done_today = is_daily and (m.get("last_fired_date") == today_str) and (not m.get("snooze_until"))
            card = tk.Frame(
                self.list_frame,
                bg=C.BG_CARD,
                highlightbackground=C.AMBER if is_fired else (C.ACCENT if done_today else C.BORDER),
                highlightthickness=1,
                padx=14,
                pady=10,
            )
            card.pack(fill=tk.X, pady=(0, 8))

            top = tk.Frame(card, bg=C.BG_CARD)
            top.pack(fill=tk.X)

            time_badge = f"🔁 每天 {m.get('trigger_at', '')}" if is_daily else f"📌 单次 {m.get('trigger_at', '')}"
            if m.get("start_date"):
                time_badge += f"（自 {m['start_date']} 起）"
            if m.get("snooze_until"):
                time_badge += f"  ⏰推迟至 {str(m['snooze_until'])[11:16]}"
            if is_fired:
                time_badge += "  🔔已提醒待确认"
            elif done_today:
                time_badge += "  ✅ 今日已打卡（明日照常）"

            tk.Label(
                top,
                text=time_badge,
                font=F.SMALL,
                fg=C.CYAN if is_daily else C.AMBER,
                bg=C.BG_CARD,
            ).pack(side=tk.LEFT)

            tk.Label(
                top,
                text=f"  {m.get('title', '')}",
                font=F.H3,
                fg=C.FG_MAIN,
                bg=C.BG_CARD,
            ).pack(side=tk.LEFT)

            speak_txt = str(m.get("speak_text") or "")
            tk.Label(
                card,
                text=f"🔊 播报：{speak_txt}",
                font=F.SMALL,
                fg=C.FG_SUB,
                bg=C.BG_CARD,
                anchor="w",
                justify=tk.LEFT,
                wraplength=640,
            ).pack(fill=tk.X, pady=(4, 6))

            actions = tk.Frame(card, bg=C.BG_CARD)
            actions.pack(fill=tk.X)

            tk.Button(
                actions,
                text="🔊 试听",
                command=lambda s=speak_txt: self._preview_speak(s),
                font=F.SMALL,
                fg=C.FG_MAIN,
                bg=C.BG_STEP_IDLE,
                relief="flat",
                padx=10,
                pady=3,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 8))

            if done_today:
                tk.Button(
                    actions,
                    text="✓ 今日已打卡（明日再响）",
                    state=tk.DISABLED,
                    font=F.SMALL,
                    fg=C.ACCENT,
                    disabledforeground=C.ACCENT,
                    bg=C.BG_STEP_IDLE,
                    relief="flat",
                    padx=10,
                    pady=3,
                ).pack(side=tk.LEFT, padx=(0, 8))
            else:
                tk.Button(
                    actions,
                    text="✅ 今日已完成" if is_daily else "✅ 标为完成",
                    command=lambda i=mid: self._on_done(i),
                    font=F.SMALL,
                    fg="#041c13",
                    bg=C.ACCENT_BRIGHT,
                    relief="flat",
                    padx=10,
                    pady=3,
                    cursor="hand2",
                ).pack(side=tk.LEFT, padx=(0, 8))

            tk.Button(
                actions,
                text="🗑️ 删除",
                command=lambda i=mid: self._on_delete(i),
                font=F.SMALL,
                fg=C.DANGER,
                bg=C.BG_ROOT,
                relief="flat",
                padx=10,
                pady=3,
                cursor="hand2",
            ).pack(side=tk.RIGHT)

    def _on_done(self, memo_id: str) -> None:
        self.memo_repo.mark_done(memo_id)
        self._render_list()
        if self.on_changed is not None:
            self.on_changed()

    def _on_delete(self, memo_id: str) -> None:
        self.memo_repo.delete_memo(memo_id)
        self._render_list()
        if self.on_changed is not None:
            self.on_changed()

    def _on_close(self) -> None:
        global _active_memo_manager
        if self.win is not None:
            if self._preview_speak_job is not None:
                try:
                    self.win.after_cancel(self._preview_speak_job)
                except tk.TclError:
                    pass
                self._preview_speak_job = None
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None
        if _active_memo_manager is self:
            _active_memo_manager = None
