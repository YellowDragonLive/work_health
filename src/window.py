"""
ReminderWindow — 全屏沉浸式休息与自省界面。
布局理念：视频全屏居中为背景层，人生游戏(左上)+健康指标(右上)半透明悬浮叠加，
底部居中环形倒计时 + 反思问题卡片，整体赛博朋克氛围。
"""
import tkinter as tk
import logging
import time
import os
from datetime import date

from theme import _C, _F
from components import _make_button, _accent_bar, _CircleTimer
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
        self.root.configure(bg="#080c14")

        # ── 顶部极简装饰线 ──────────────────────────────────────────────────────
        _accent_bar(self.root, _C.AMBER, height=3)

        # ── 全屏主容器 ─────────────────────────────────────────────────────────
        self.main_container = tk.Frame(self.root, bg="#080c14", padx=60, pady=32)
        self.main_container.pack(fill=tk.BOTH, expand=True)

        # ── 顶部居中大标题 ─────────────────────────────────────────────────────
        self.lbl_msg = tk.Label(
            self.main_container,
            text=self.message,
            font=_F.HERO,
            fg=_C.FG,
            bg="#080c14",
            wraplength=1200,
        )
        self.lbl_msg.pack(pady=(40, 40))

        # ── 操作按钮行 ─────────────────────────────────────────────────────────
        self.frame_btns = tk.Frame(self.main_container, bg="#080c14")
        self.frame_btns.pack(pady=16)

        self.btn_rest = _make_button(
            self.frame_btns, "🧘  立即进入休息模式",
            self._handle_start_rest,
            bg=_C.GREEN_DEEP, hover_bg=_C.GREEN,
            padx=48, pady=16,
        )
        self.btn_rest.pack(side=tk.LEFT, padx=24)

        self.btn_snooze = _make_button(
            self.frame_btns, "⏰  稍后 (5分钟)",
            self._handle_snooze,
            bg=_C.AMBER_DEEP, hover_bg=_C.AMBER,
            padx=48, pady=16,
        )
        self.btn_snooze.pack(side=tk.LEFT, padx=24)

        self.btn_hide = _make_button(
            self.main_container, "暂时隐藏 15 秒 [Esc]",
            self._handle_hide,
            bg="#1e293b", hover_bg="#283548",
            fg=_C.FG_DIM, font=_F.BTN_SM,
            padx=24, pady=10,
        )
        self.btn_hide.pack(pady=(40, 0))

        self.root.bind("<Escape>", lambda e: self._handle_hide())
        self.root.lift()
        self.root.focus_force()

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
        self.frame_btns.pack_forget()
        self.btn_hide.pack_forget()
        self.lbl_msg.pack_forget()

        self._build_rest_view()

    def _build_rest_view(self):
        """构建休息视图：顶部大字自省问题 + 左(人生游戏) 中(视频) 右(健康) + 底部倒计时"""
        mc = self.main_container

        # 隐藏原有内容
        self.lbl_msg.pack_forget()
        self.frame_btns.pack_forget()
        self.btn_hide.pack_forget()

        # 隐藏顶部装饰线（高度很小的 Frame）
        for w in mc.winfo_children():
            if isinstance(w, tk.Frame) and w.winfo_reqheight() <= 5:
                w.pack_forget()

        # ── 顶部：标题 + 大字自省问题 ──────────────────────────────────────────
        top_frame = tk.Frame(mc, bg="#080c14")
        top_frame.pack(fill=tk.X, pady=(0, 16))

        tk.Label(
            top_frame,
            text="REST & REFLECT · 休息与自省",
            font=("Segoe UI", 16, "bold"),
            fg="#06b6d4",
            bg="#080c14",
        ).pack(pady=(0, 12))

        # 自省问题卡片（大字、顶部、醒目）
        if self.question:
            q_card = tk.Frame(
                top_frame,
                bg="#172033",
                padx=40,
                pady=24,
            )
            q_card.pack(fill=tk.X, padx=120)

            # 左侧蓝色竖条
            tk.Frame(q_card, bg="#3b82f6", width=4).pack(side=tk.LEFT, fill=tk.Y, padx=(0, 24))

            q_inner = tk.Frame(q_card, bg="#172033")
            q_inner.pack(side=tk.LEFT, fill=tk.X, expand=True)

            tk.Label(
                q_inner,
                text="💭 深度思考",
                font=_F.SMALL,
                fg=_C.AMBER,
                bg="#172033",
            ).pack(anchor="w", pady=(0, 10))

            # 英文问题 — 大字 22pt
            en_text = self.question.get("en", "")
            if en_text:
                tk.Label(
                    q_inner,
                    text=en_text,
                    font=("Segoe UI", 22, "bold italic"),
                    fg=_C.FG,
                    bg="#172033",
                    wraplength=1000,
                    justify="left",
                ).pack(anchor="w")

            # 中文问题 — 大字 20pt
            zh_text = self.question.get("zh", "")
            if zh_text:
                tk.Label(
                    q_inner,
                    text=zh_text,
                    font=("Microsoft YaHei UI", 20, "bold"),
                    fg=_C.AMBER_LIGHT,
                    bg="#172033",
                    wraplength=1000,
                    justify="left",
                ).pack(anchor="w", pady=(10, 0))

        # ── 中间：左(人生游戏) + 中(视频) + 右(健康) ──────────────────────────
        middle_frame = tk.Frame(mc, bg="#080c14")
        middle_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        middle_frame.grid_columnconfigure(0, weight=1)  # left
        middle_frame.grid_columnconfigure(1, weight=3)  # center (video)
        middle_frame.grid_columnconfigure(2, weight=1)  # right
        middle_frame.grid_rowconfigure(0, weight=1)

        # 左面板：人生游戏
        left_panel = tk.Frame(middle_frame, bg="#172033")
        left_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=8)
        tk.Label(
            left_panel, text="🎮 人生游戏",
            font=_F.H3, fg=_C.AMBER, bg="#172033",
        ).pack(anchor="w", padx=16, pady=(12, 8))
        self._fill_life_game(left_panel)

        # 中间：视频播放器
        video_frame = tk.Frame(middle_frame, bg="#000000")
        video_frame.grid(row=0, column=1, sticky="nsew", pady=8)
        if self.video_path and os.path.exists(self.video_path):
            self.video_player = VideoPlayer(
                video_frame,
                video_path=self.video_path,
                on_end=self._on_video_end,
            )
            self.video_player.pack(fill=tk.BOTH, expand=True)
            self.video_player.play()
            logging.info(f"Embedded video player started: {self.video_path}")

        # 右面板：健康指标
        right_panel = tk.Frame(middle_frame, bg="#172033")
        right_panel.grid(row=0, column=2, sticky="nsew", padx=(8, 0), pady=8)
        tk.Label(
            right_panel, text="📊 身体健康",
            font=_F.H3, fg=_C.CYAN, bg="#172033",
        ).pack(anchor="w", padx=16, pady=(12, 8))
        self._build_health_inputs(right_panel)

        # ── 底部：环形倒计时 ──────────────────────────────────────────────────
        if self.duration_seconds > 0:
            timer_wrapper = tk.Frame(mc, bg="#080c14")
            timer_wrapper.pack(pady=(0, 8))
            self._circle_timer = _CircleTimer(
                timer_wrapper,
                size=140,
                line_w=4,
                bg="#080c14",
            )
            self._circle_timer.pack()

        self._start_countdown(self.duration_seconds)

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
                row = tk.Frame(parent, bg="#172033")
                row.pack(fill=tk.X, pady=6)
                tk.Label(
                    row,
                    text=f"{icon} {label}",
                    font=_F.SMALL,
                    fg=_C.FG_DIM,
                    bg="#172033",
                ).pack(anchor="w")
                tk.Label(
                    row,
                    text=text[:60] + ("..." if len(text) > 60 else ""),
                    font=_F.BODY,
                    fg=_C.FG,
                    bg="#172033",
                    wraplength=280,
                    justify="left",
                ).pack(anchor="w", pady=(2, 0))

            # 金句
            tk.Label(
                parent,
                text=f"「 {quote['zh']} 」",
                font=("Segoe UI", 11, "italic"),
                fg=_C.AMBER,
                bg="#172033",
                wraplength=300,
                justify="left",
            ).pack(anchor="w", pady=(10, 0))

        except Exception as e:
            logging.error(f"Failed to load life game: {e}")
            tk.Label(
                parent,
                text="人生游戏数据加载失败",
                font=_F.BODY,
                fg=_C.FG_MUTED,
                bg="#172033",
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
                row = tk.Frame(parent, bg="#172033")
                row.pack(fill=tk.X, pady=4)
                tk.Label(
                    row, text=label,
                    font=_F.SMALL,
                    fg=_C.FG_DIM,
                    bg="#172033",
                    width=8,
                    anchor="w",
                ).pack(side=tk.LEFT)
                ent = tk.Entry(
                    row, font=_F.MONO, width=7,
                    bg="#1e293b", fg=_C.GREEN,
                    insertbackground=_C.FG,
                    relief="flat", justify="center",
                    bd=0, highlightthickness=1,
                    highlightbackground="#2a3650",
                    highlightcolor=_C.CYAN,
                )
                ent.insert(0, str(default))
                ent.pack(side=tk.LEFT, padx=(4, 0))
                self._health_entries[key] = ent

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
        if self._circle_timer:
            self._circle_timer.update(remaining, self._total_duration)
        self._cancel_timer("timer_id")
        self.timer_id = self.root.after(1000, lambda: self._start_countdown(remaining - 1))

    # ── 回答输入（手动录入场景）────────────────────────────────────────────────

    def _show_answer_input(self):
        if not self.question:
            self.force_close()
            return

        # 清空底部内容，替换为输入框
        for w in self.main_container.pack_slaves():
            if hasattr(w, 'winfo_children'):
                for c in w.pack_slaves():
                    c.destroy()

        self.lbl_msg.config(text="休息结束！请写下你的思考 ✍️", font=_F.H1, fg=_C.GREEN)
        self.lbl_msg.pack(pady=(40, 20))

        self.text_answer = tk.Text(
            self.main_container, font=_F.BODY_LG,
            bg="#1e293b", fg=_C.FG,
            insertbackground=_C.FG,
            relief="flat", height=8, wrap=tk.WORD,
            padx=16, pady=12,
            highlightthickness=1,
            highlightbackground="#2a3650",
            highlightcolor=_C.CYAN,
        )
        self.text_answer.pack(fill=tk.BOTH, expand=True, padx=120, pady=(0, 20))
        self.text_answer.focus_set()

        btn_frame = tk.Frame(self.main_container, bg="#080c14")
        btn_frame.pack(pady=10)
        _make_button(
            btn_frame, "✅ 提交回答",
            self._submit_answer,
            bg=_C.GREEN_DEEP, hover_bg=_C.GREEN,
        ).pack(side=tk.LEFT, padx=12)
        _make_button(
            btn_frame, "跳过",
            self.force_close,
            bg="#1e293b", hover_bg="#283548",
            fg=_C.FG_DIM, font=_F.BTN_SM,
        ).pack(side=tk.LEFT, padx=12)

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

    # ── 辅助操作 ───────────────────────────────────────────────────────────────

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