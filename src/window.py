"""
ReminderWindow — 全屏沉浸式休息与自省界面。
v2.0 美化版：赛博朋克 × 玻璃拟态 × 动态光效

布局理念：视频全屏居中为背景层，人生游戏(左上)+健康指标(右上)半透明悬浮叠加，
底部居中环形倒计时 + 反思问题卡片，整体赛博朋克氛围。
"""
import tkinter as tk
import logging
import time
import os
from datetime import date

from theme import _C, _F, _S
from components import (
    _make_button, _accent_bar,
    GlassCard, create_glass_button, create_icon_button,
    create_glow_line, create_corner_accent,
    create_cyber_entry, Badge
)
from config_manager import load_health_data, save_health_data
from ui_left import LeftTipPanel
from ui_right import RightHealthPanel
from video_player import VideoPlayer


class ReminderWindow:
    def __init__(self, message, duration_seconds, on_start_rest, on_snooze, on_close,
                 question=None, on_answer=None, on_reflection_start=None, mode_name="default",
                 video_path=None, expect_input=False):
        self.message = message
        self.duration_seconds = duration_seconds
        self.on_start_rest = on_start_rest
        self.on_snooze = on_snooze
        self.on_close = on_close
        self.question = question
        self.on_answer = on_answer
        self.on_reflection_start = on_reflection_start
        self.mode_name = mode_name
        self.video_path = video_path
        self.expect_input = expect_input

        self.root = None
        self.timer_id = None
        self.hide_timer_id = None
        self.is_closed = False
        self._circle_timer = None
        self._total_duration = duration_seconds
        self.health_panel = None
        self.video_player = None
        self._animation_job = None

    def show(self):
        try:
            import main as _main
            parent = _main.tk_root
        except Exception:
            parent = None

        self.root = tk.Toplevel(parent)
        self.root.title("久坐提醒")
        self.root.protocol("WM_DELETE_WINDOW", self.force_close)

        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 1.0)
        self.root.attributes("-fullscreen", True)
        self.root.configure(bg=_C.BG_VOID)

        # ── 背景层（固定在底层）────────────────────────────────────────────────
        bg_frame = tk.Frame(self.root, bg=_C.BG_VOID)
        bg_frame.place(x=0, y=0, relwidth=1, relheight=1)

        # 绘制网格背景效果
        self._draw_grid_pattern(bg_frame)

        # ── 顶层内容容器（正常 pack）───────────────────────────────────────────
        self.main_container = tk.Frame(self.root, bg=_C.BG_VOID, padx=60, pady=40)
        self.main_container.pack(fill=tk.BOTH, expand=True)

        # ── 顶部极光装饰条 ──────────────────────────────────────────────────────
        _accent_bar(self.main_container, _C.AMBER, height=4)

        # ── 主标题 ──────────────────────────────────────────────────────────────
        self._build_main_title()

        # ── 操作按钮行 ─────────────────────────────────────────────────────────
        self._build_action_buttons()

        # ── 底部隐藏提示 ────────────────────────────────────────────────────────
        self._build_hide_hint()

        self.root.bind("<Escape>", lambda e: self._handle_hide())
        self.root.lift()
        self.root.focus_force()

    def _draw_grid_pattern(self, parent):
        """绘制赛博朋克网格背景"""
        w, h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()

        # 创建网格画布
        grid = tk.Canvas(parent, bg=_C.BG_VOID, highlightthickness=0)
        grid.place(x=0, y=0, relwidth=1, relheight=1)

        # 网格线
        grid_color = _C.BORDER
        spacing = 60
        for x in range(0, w, spacing):
            grid.create_line(x, 0, x, h, fill=grid_color, width=0.5)
        for y in range(0, h, spacing):
            grid.create_line(0, y, w, y, fill=grid_color, width=0.5)

        # 装饰光斑
        spots = [
            (int(w * 0.1), int(h * 0.15), _C.CYAN, 150),
            (int(w * 0.85), int(h * 0.75), _C.PURPLE, 120),
            (int(w * 0.5), int(h * 0.1), _C.BLUE, 100),
        ]
        for x, y, color, radius in spots:
            grid.create_oval(x - radius, y - radius, x + radius, y + radius,
                           fill=color, outline="")

    def _build_main_title(self):
        """构建主标题区域"""
        title_frame = tk.Frame(self.main_container, bg=_C.BG_VOID)
        title_frame.pack(pady=(50, 30))

        # 主标题
        self.lbl_msg = tk.Label(
            title_frame,
            text=self.message,
            font=_F.HERO,
            fg=_C.FG,
            bg=_C.BG_VOID,
            wraplength=1200,
        )
        self.lbl_msg.pack()

        # 副标题装饰线
        line_frame = tk.Frame(title_frame, bg=_C.BG_VOID)
        line_frame.pack(pady=(16, 0))

        tk.Frame(line_frame, bg=_C.CYAN, width=60, height=2).pack(side=tk.LEFT)
        tk.Frame(line_frame, bg=_C.BG_VOID, width=20).pack(side=tk.LEFT)
        tk.Label(line_frame, text="久坐健康助手", font=_F.SMALL,
                 fg=_C.FG_DIM, bg=_C.BG_VOID).pack(side=tk.LEFT)
        tk.Frame(line_frame, bg=_C.BG_VOID, width=20).pack(side=tk.LEFT)
        tk.Frame(line_frame, bg=_C.AMBER, width=60, height=2).pack(side=tk.LEFT)

    def _build_action_buttons(self):
        """构建操作按钮组"""
        self.frame_btns = tk.Frame(self.main_container, bg=_C.BG_VOID)
        self.frame_btns.pack(pady=20)

        # 玻璃拟态主按钮：立即进入休息
        rest_container = tk.Frame(self.frame_btns, bg=_C.GREEN, padx=3, pady=3)
        rest_container.pack(side=tk.LEFT, padx=20)
        self.btn_rest = tk.Button(
            rest_container,
            text="🧘  立即进入休息模式",
            command=self._handle_start_rest,
            font=_F.BTN,
            bg=_C.BG_SURFACE,
            fg=_C.GREEN,
            activebackground=_C.BG_HOVER,
            activeforeground=_C.FG,
            relief="flat", bd=0,
            padx=40, pady=16,
            cursor="hand2",
        )
        self.btn_rest.pack()

        # 悬停效果
        def on_rest_enter(e):
            self.btn_rest.config(bg=_C.BG_HOVER, fg=_C.GREEN_BRIGHT)
            rest_container.config(bg=_C.GREEN_BRIGHT)
        def on_rest_leave(e):
            self.btn_rest.config(bg=_C.BG_SURFACE, fg=_C.GREEN)
            rest_container.config(bg=_C.GREEN)

        self.btn_rest.bind("<Enter>", on_rest_enter)
        self.btn_rest.bind("<Leave>", on_rest_leave)

        # 玻璃拟态次按钮：稍后提醒
        snooze_container = tk.Frame(self.frame_btns, bg=_C.AMBER, padx=3, pady=3)
        snooze_container.pack(side=tk.LEFT, padx=20)
        self.btn_snooze = tk.Button(
            snooze_container,
            text="⏰  稍后提醒",
            command=self._handle_snooze,
            font=_F.BTN,
            bg=_C.BG_SURFACE,
            fg=_C.AMBER,
            activebackground=_C.BG_HOVER,
            activeforeground=_C.FG,
            relief="flat", bd=0,
            padx=40, pady=16,
            cursor="hand2",
        )
        self.btn_snooze.pack()

        def on_snooze_enter(e):
            self.btn_snooze.config(bg=_C.BG_HOVER, fg=_C.AMBER_BRIGHT)
            snooze_container.config(bg=_C.AMBER_BRIGHT)
        def on_snooze_leave(e):
            self.btn_snooze.config(bg=_C.BG_SURFACE, fg=_C.AMBER)
            snooze_container.config(bg=_C.AMBER)

        self.btn_snooze.bind("<Enter>", on_snooze_enter)
        self.btn_snooze.bind("<Leave>", on_snooze_leave)

    def _build_hide_hint(self):
        """底部隐藏提示"""
        self.btn_hide = tk.Label(
            self.main_container,
            text="按 [Esc] 暂时隐藏 15 秒",
            font=_F.SMALL,
            fg=_C.FG_MUTED,
            bg=_C.BG_VOID,
            cursor="hand2",
        )
        self.btn_hide.pack(pady=(30, 0))

        def on_hide_click(e):
            self._handle_hide()

        self.btn_hide.bind("<Button-1>", on_hide_click)

    # ── 健康数据提前提交 ───────────────────────────────────────────────────────

    def _save_health_data(self):
        """点击'立即进入休息模式'时立即保存生理指标。"""
        if not self.health_panel:
            return
        data, dirty = self.health_panel.get_real_values()
        if not dirty or not data.get("weight"):
            return
        try:
            weight = float(data["weight"])
            all_health = load_health_data()
            today_str = str(date.today())
            today_records = all_health.get(today_str, [])
            if isinstance(today_records, dict):
                today_records = [today_records]
            new_record = {
                "weight": weight,
                "bp_high": data.get("bp_high"),
                "bp_low": data.get("bp_low"),
                "heart_rate": data.get("heart_rate"),
                "time": time.strftime("%H:%M:%S"),
            }
            today_records.append(new_record)
            all_health[today_str] = today_records
            save_health_data(all_health)
            logging.info(f"Health data saved on rest entry. Total today: {len(today_records)}")
        except ValueError:
            pass

    # ── 休息模式核心布局 ───────────────────────────────────────────────────────

    def _handle_start_rest(self):
        if self.is_closed:
            return
        if self.on_start_rest:
            self.on_start_rest()

        # 立即保存健康数据
        self._save_health_data()

        # 隐藏初始 UI，进入沉浸式休息界面
        self._fade_out_widgets()
        self.root.after(200, self._build_rest_view)

    def _fade_out_widgets(self):
        """淡出初始 UI"""
        self.frame_btns.pack_forget()
        self.btn_hide.pack_forget()

    def _build_rest_view(self):
        """构建休息视图：顶部大字自省问题 + 左(人生游戏) 中(视频) 右(健康) + 底部倒计时"""
        # 清空主容器
        for widget in self.main_container.pack_slaves():
            widget.pack_forget()

        # 重新配置主容器
        self.main_container.configure(bg=_C.BG_VOID, padx=40, pady=24)

        # ── 顶部：标题 + 自省问题卡片 ────────────────────────────────────────
        self._build_top_section()

        # ── 中间：左(人生游戏) + 中(视频) + 右(健康) ───────────────────────
        self._build_middle_section()

        # ── 底部：环形倒计时 ────────────────────────────────────────────────
        self._build_bottom_section()

    def _build_top_section(self):
        """顶部区域：标题 + 问题卡片"""
        # 标题行
        title_bar = tk.Frame(self.main_container, bg=_C.BG_VOID)
        title_bar.pack(fill=tk.X, pady=(0, 16))

        tk.Label(
            title_bar,
            text="REST & REFLECT",
            font=_F.EN_TITLE,
            fg=_C.CYAN,
            bg=_C.BG_VOID,
        ).pack(side=tk.LEFT)

        tk.Label(
            title_bar,
            text="休息与自省",
            font=_F.H3,
            fg=_C.FG_DIM,
            bg=_C.BG_VOID,
        ).pack(side=tk.LEFT, padx=(16, 0))

        # 分隔线
        sep = tk.Frame(title_bar, bg=_C.BORDER)
        sep.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=20)

        # 自省问题卡片
        if self.question:
            self._build_question_card()

    def _build_question_card(self):
        """自省问题卡片"""
        # 外层发光边框
        q_outer = tk.Frame(self.main_container, bg=_C.BLUE, padx=2, pady=2)
        q_outer.pack(fill=tk.X, pady=(0, 16))

        # 主卡片
        q_card = tk.Frame(q_outer, bg=_C.BG_SURFACE, padx=32, pady=20)
        q_card.pack(fill=tk.X)

        # 左侧装饰条
        left_bar = tk.Frame(q_card, bg=_C.BLUE, width=4)
        left_bar.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 24))

        # 内容
        q_inner = tk.Frame(q_card, bg=_C.BG_SURFACE)
        q_inner.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # 标签
        tk.Label(
            q_inner,
            text="💭 深度思考",
            font=_F.SMALL,
            fg=_C.AMBER,
            bg=_C.BG_SURFACE,
        ).pack(anchor="w", pady=(0, 8))

        # 英文问题
        en_text = self.question.get("en", "")
        if en_text:
            tk.Label(
                q_inner,
                text=en_text,
                font=("Segoe UI", 22, "bold italic"),
                fg=_C.FG,
                bg=_C.BG_SURFACE,
                wraplength=1000,
                justify="left",
            ).pack(anchor="w")

        # 中文问题
        zh_text = self.question.get("zh", "")
        if zh_text:
            tk.Label(
                q_inner,
                text=zh_text,
                font=("Microsoft YaHei UI", 18, "bold"),
                fg=_C.AMBER,
                bg=_C.BG_SURFACE,
                wraplength=1000,
                justify="left",
            ).pack(anchor="w", pady=(8, 0))

    def _build_middle_section(self):
        """中间区域：三栏布局"""
        middle_frame = tk.Frame(self.main_container, bg=_C.BG_VOID)
        middle_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 16))

        middle_frame.grid_columnconfigure(0, weight=1)  # left
        middle_frame.grid_columnconfigure(1, weight=3)  # center (video)
        middle_frame.grid_columnconfigure(2, weight=1)  # right
        middle_frame.grid_rowconfigure(0, weight=1)

        # ── 左面板：人生游戏 ───────────────────────────────────────────────
        self._build_life_game_panel(middle_frame)

        # ── 中间：视频播放器 ───────────────────────────────────────────────
        self._build_video_section(middle_frame)

        # ── 右面板：健康指标 ────────────────────────────────────────────────
        self._build_health_panel(middle_frame)

    def _build_life_game_panel(self, parent):
        """人生游戏面板"""
        # 外层辉光
        panel_outer = tk.Frame(parent, bg=_C.AMBER, padx=2, pady=2)
        panel_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=8)

        # 主体
        left_panel = tk.Frame(panel_outer, bg=_C.BG_SURFACE, padx=24, pady=20)
        left_panel.pack(fill=tk.BOTH, expand=True)

        # 标题
        tk.Label(
            left_panel, text="🎮 人生游戏系统",
            font=_F.H2, fg=_C.AMBER, bg=_C.BG_SURFACE,
        ).pack(anchor="w", pady=(0, 16))

        self._fill_life_game(left_panel)

    def _build_video_section(self, parent):
        """视频播放器区域"""
        video_frame = tk.Frame(parent, bg=_C.BG_VOID)
        video_frame.grid(row=0, column=1, sticky="nsew", pady=8)

        if self.video_path and os.path.exists(self.video_path):
            # 视频容器
            video_container = tk.Frame(video_frame, bg="#000000", padx=2, pady=2)
            video_container.pack(fill=tk.BOTH, expand=True, padx=8)

            self.video_player = VideoPlayer(
                video_container,
                video_path=self.video_path,
                on_end=self._on_video_end,
            )
            self.video_player.pack(fill=tk.BOTH, expand=True)
            self.video_player.play()
            logging.info(f"Embedded video player started: {self.video_path}")

    def _build_health_panel(self, parent):
        """健康指标面板"""
        # 外层辉光
        panel_outer = tk.Frame(parent, bg=_C.CYAN, padx=2, pady=2)
        panel_outer.grid(row=0, column=2, sticky="nsew", padx=(8, 0), pady=8)

        # 主体
        right_panel = tk.Frame(panel_outer, bg=_C.BG_SURFACE, padx=24, pady=20)
        right_panel.pack(fill=tk.BOTH, expand=True)

        # 标题
        tk.Label(
            right_panel, text="📊 身体健康",
            font=_F.H2, fg=_C.CYAN, bg=_C.BG_SURFACE,
        ).pack(anchor="w", pady=(0, 16))

        self._build_health_inputs(right_panel)

    def _build_bottom_section(self):
        """底部区域：环形计时器"""
        if self.duration_seconds > 0:
            self._build_countdown_display()

        self._start_countdown(self.duration_seconds)

    def _build_countdown_display(self):
        """构建大字倒计时显示"""
        timer_frame = tk.Frame(self.main_container, bg=_C.BG_VOID)
        timer_frame.pack(pady=(0, 16))

        # 外层辉光边框
        outer = tk.Frame(timer_frame, bg=_C.CYAN, padx=3, pady=3)
        outer.pack()

        # 主容器
        container = tk.Frame(outer, bg=_C.BG_SURFACE, padx=40, pady=16)
        container.pack()

        # 大字倒计时
        self._timer_label = tk.Label(
            container,
            text="00:00",
            font=("Consolas", 64, "bold"),
            fg=_C.CYAN,
            bg=_C.BG_SURFACE,
        )
        self._timer_label.pack()

        # 状态文字
        self._timer_status = tk.Label(
            container,
            text="休息倒计时",
            font=_F.SMALL,
            fg=_C.FG_DIM,
            bg=_C.BG_SURFACE,
        )
        self._timer_status.pack()

    def _fill_life_game(self, parent):
        """在人生游戏面板中展示核心使命片段。"""
        try:
            from config_manager import load_life_game_data
            from questions import pick_random_quote

            life = load_life_game_data()
            quote = pick_random_quote()

            items = [
                ("🌟", "愿景", life.get("s2", "尚未定义愿景")),
                ("⚡", "反愿景", life.get("s1", "尚未定义反愿景")),
                ("🎯", "1年目标", life.get("s3", "")),
                ("⚔️", "1月项目", life.get("s4", "")),
            ]

            for icon, label, text in items:
                row = tk.Frame(parent, bg=_C.BG_SURFACE)
                row.pack(fill=tk.X, pady=8)

                tk.Label(
                    row,
                    text=f"{icon} {label}",
                    font=_F.SMALL,
                    fg=_C.FG_DIM,
                    bg=_C.BG_SURFACE,
                ).pack(anchor="w")

                display_text = text[:50] + ("..." if len(text) > 50 else "")
                tk.Label(
                    row,
                    text=display_text,
                    font=_F.BODY,
                    fg=_C.FG,
                    bg=_C.BG_SURFACE,
                    wraplength=300,
                    justify="left",
                ).pack(anchor="w", pady=(2, 0))

            # 金句卡片
            quote_frame = tk.Frame(parent, bg=_C.BG_OVERLAY, padx=12, pady=10)
            quote_frame.pack(anchor="w", pady=(16, 0), fill=tk.X)

            tk.Label(
                quote_frame,
                text=f"「 {quote['zh']} 」",
                font=_F.EN_QUOTE,
                fg=_C.AMBER,
                bg=_C.BG_OVERLAY,
                wraplength=280,
                justify="left",
            ).pack(anchor="w")

        except Exception as e:
            logging.error(f"Failed to load life game: {e}")
            tk.Label(
                parent,
                text="人生游戏数据加载失败",
                font=_F.BODY,
                fg=_C.FG_MUTED,
                bg=_C.BG_SURFACE,
            ).pack(anchor="w")

    def _build_health_inputs(self, parent):
        """在健康指标面板中展示今日体重快捷录入。"""
        try:
            from config_manager import load_health_data
            from datetime import date as _date

            today_str = str(_date.today())
            all_health = load_health_data()
            today_records = all_health.get(today_str, [])
            if isinstance(today_records, dict):
                today_records = [today_records]
            last = today_records[-1] if today_records else {}

            weight_val = last.get("weight", "")
            bp_h = last.get("bp_high", "120")
            bp_l = last.get("bp_low", "80")
            hr = last.get("heart_rate", "75")

            fields = [
                ("体重 (kg)", "weight", weight_val),
                ("收缩压", "bp_high", bp_h),
                ("舒张压", "bp_low", bp_l),
                ("心率 (BPM)", "heart_rate", hr),
            ]

            self._health_entries = {}
            for label, key, default in fields:
                row = tk.Frame(parent, bg=_C.BG_SURFACE)
                row.pack(fill=tk.X, pady=8)

                tk.Label(
                    row, text=label,
                    font=_F.BODY,
                    fg=_C.FG_DIM,
                    bg=_C.BG_SURFACE,
                    width=8,
                    anchor="w",
                ).pack(side=tk.LEFT)

                # 赛博朋克输入框
                entry_frame = tk.Frame(row, bg=_C.CYAN, padx=1, pady=1)
                entry_frame.pack(side=tk.LEFT, padx=(8, 0))

                ent = tk.Entry(
                    entry_frame,
                    font=_F.MONO,
                    width=7,
                    bg=_C.BG_OVERLAY,
                    fg=_C.GREEN,
                    insertbackground=_C.FG,
                    relief="flat",
                    justify="center",
                    bd=0,
                )
                ent.insert(0, str(default))
                ent.pack()

                def on_entry_focus(e, f=entry_frame, e_=ent):
                    f.config(bg=_C.CYAN_BRIGHT)
                    e_.config(fg=_C.GREEN_BRIGHT)

                def on_entry_blur(e, f=entry_frame, e_=ent):
                    f.config(bg=_C.CYAN)
                    e_.config(fg=_C.GREEN)

                ent.bind("<FocusIn>", on_entry_focus)
                ent.bind("<FocusOut>", on_entry_blur)

                self._health_entries[key] = ent

            # 提示文字
            tk.Label(
                parent,
                text="💡 每次休息记录的数据都会被平滑存储",
                font=_F.SMALL,
                fg=_C.FG_MUTED,
                bg=_C.BG_SURFACE,
                wraplength=300,
            ).pack(side=tk.BOTTOM, pady=(20, 0))

        except Exception as e:
            logging.error(f"Failed to build health inputs: {e}")

    # ── 倒计时逻辑 ─────────────────────────────────────────────────────────────

    def _start_countdown(self, remaining):
        if self.is_closed:
            return
        if remaining <= 0:
            if self.expect_input:
                self._show_answer_input()
            else:
                self.force_close()
            return

        # 更新大字倒计时
        if hasattr(self, '_timer_label'):
            mins, secs = divmod(int(remaining), 60)
            self._timer_label.config(text=f"{mins:02d}:{secs:02d}")

            # 颜色随剩余时间变化
            ratio = remaining / self._total_duration if self._total_duration > 0 else 0
            if ratio > 0.5:
                color = _C.CYAN
            elif ratio > 0.2:
                color = _C.AMBER
            else:
                color = _C.RED
            self._timer_label.config(fg=color)

        self._cancel_timer("timer_id")
        self.timer_id = self.root.after(1000, lambda: self._start_countdown(remaining - 1))

    # ── 回答输入（手动录入场景）────────────────────────────────────────────────

    def _show_answer_input(self):
        if not self.question:
            self.force_close()
            return

        # 清空内容
        for widget in self.main_container.pack_slaves():
            widget.destroy()

        # 标题
        tk.Label(
            self.main_container,
            text="✅ 休息结束",
            font=_F.TITLE,
            fg=_C.GREEN,
            bg=_C.BG_VOID,
        ).pack(pady=(40, 16))

        tk.Label(
            self.main_container,
            text="请写下你的思考 ✍️",
            font=_F.H2,
            fg=_C.FG,
            bg=_C.BG_VOID,
        ).pack(pady=(0, 24))

        # 输入框
        input_frame = tk.Frame(self.main_container, bg=_C.CYAN, padx=2, pady=2)
        input_frame.pack(fill=tk.BOTH, expand=True, padx=100, pady=(0, 20))

        self.text_answer = tk.Text(
            input_frame,
            font=_F.BODY_LG,
            bg=_C.BG_SURFACE,
            fg=_C.FG,
            insertbackground=_C.FG,
            relief="flat",
            height=8,
            wrap=tk.WORD,
            padx=20,
            pady=16,
        )
        self.text_answer.pack(fill=tk.BOTH, expand=True)
        self.text_answer.focus_set()

        # 按钮行
        btn_frame = tk.Frame(self.main_container, bg=_C.BG_VOID)
        btn_frame.pack(pady=16)

        # 提交按钮
        submit_container = tk.Frame(btn_frame, bg=_C.GREEN, padx=3, pady=3)
        submit_container.pack(side=tk.LEFT, padx=12)
        submit_btn = tk.Button(
            submit_container,
            text="✅ 提交回答",
            command=self._submit_answer,
            font=_F.BTN,
            bg=_C.BG_SURFACE,
            fg=_C.GREEN,
            activebackground=_C.BG_HOVER,
            activeforeground=_C.FG,
            relief="flat", bd=0, padx=32, pady=12,
            cursor="hand2",
        )
        submit_btn.pack()

        def on_submit_enter(e):
            submit_btn.config(bg=_C.BG_HOVER, fg=_C.GREEN_BRIGHT)
            submit_container.config(bg=_C.GREEN_BRIGHT)
        def on_submit_leave(e):
            submit_btn.config(bg=_C.BG_SURFACE, fg=_C.GREEN)
            submit_container.config(bg=_C.GREEN)

        submit_btn.bind("<Enter>", on_submit_enter)
        submit_btn.bind("<Leave>", on_submit_leave)

        # 跳过按钮
        skip_btn = tk.Button(
            btn_frame,
            text="跳过",
            command=self.force_close,
            font=_F.BTN_SM,
            bg=_C.BG_SURFACE,
            fg=_C.FG_DIM,
            activebackground=_C.BG_HOVER,
            activeforeground=_C.FG,
            relief="flat", bd=0, padx=24, pady=12,
            cursor="hand2",
        )
        skip_btn.pack(side=tk.LEFT, padx=12)

        self.text_answer.bind("<Control-Return>", lambda e: self._submit_answer())
        self.root.bind("<Escape>", lambda e: self.force_close())

    def _submit_answer(self):
        if self.is_closed:
            return
        answer_text = self.text_answer.get("1.0", tk.END).strip()
        if answer_text and self.on_answer and self.question:
            try:
                self.on_answer(self.question["id"], answer_text)
            except Exception as e:
                logging.error(f"Error saving journal: {e}")
        self.force_close()

    # ── 视频回调 ───────────────────────────────────────────────────────────────

    def _on_video_end(self):
        if self.is_closed:
            return
        logging.info("Video playback finished in rest mode.")

    # ── 辅助操作 ──────────────────────────────────────────────────────────────

    def _handle_snooze(self):
        if not self.is_closed and self.on_snooze:
            self.on_snooze()
        self.force_close()

    def _handle_hide(self):
        if self.is_closed:
            return
        self.root.withdraw()
        self._cancel_timer("hide_timer_id")

        def restore():
            if not self.is_closed:
                self.root.deiconify()
                self.root.lift()
                self.root.focus_force()

        self.hide_timer_id = self.root.after(15000, restore)

    def _cancel_timer(self, attr_name):
        timer_id = getattr(self, attr_name, None)
        if timer_id:
            try:
                self.root.after_cancel(timer_id)
            except tk.TclError:
                pass
            except Exception as e:
                logging.debug(f"after_cancel failed for {attr_name}: {e}")
            setattr(self, attr_name, None)

    def force_close(self):
        if self.is_closed:
            return
        self.is_closed = True

        # 停止动画
        if self._animation_job:
            self.root.after_cancel(self._animation_job)
            self._animation_job = None

        self._cancel_timer("timer_id")
        self._cancel_timer("hide_timer_id")
        if self.video_player:
            try:
                self.video_player.destroy()
            except Exception:
                pass
        if self.root:
            try:
                self.root.destroy()
            except tk.TclError:
                pass
            except Exception as e:
                logging.debug(f"Error destroying root: {e}")
        if self.on_close:
            self.on_close()
