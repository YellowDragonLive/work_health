"""
LeftTipPanel — 人生游戏面板 (左侧栏)
v2.0 美化版：赛博朋克 × 玻璃拟态 × 动态光效
"""
import tkinter as tk
from theme import _C, _F, _S
from components import _accent_bar, _separator, create_glow_line
from questions import SYNTHESIS_QUESTIONS, get_latest_synthesis_answers, pick_random_quote


class LeftTipPanel:
    """人生游戏面板 (左侧栏) — 玻璃拟态风格"""

    def __init__(self, parent, mode_name="default"):
        # 外层辉光边框（琥珀色）
        self.wrapper = tk.Frame(parent, bg=_C.AMBER, padx=2, pady=2)
        self.wrapper.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 16))

        # 主体
        self.container = tk.Frame(self.wrapper, bg=_C.BG_SURFACE, padx=28, pady=24)
        self.container.pack(fill=tk.BOTH, expand=True)

        # 头部
        self._setup_header(mode_name)

        # 核心内容区 (用于刷新)
        self.content_area = tk.Frame(self.container, bg=_C.BG_SURFACE)
        self.content_area.pack(fill=tk.BOTH, expand=True, pady=(16, 0))

        self.refresh_ui()

    def _setup_header(self, mode_name):
        # 顶部装饰线
        _accent_bar(self.container, _C.AMBER, height=3)

        title_frame = tk.Frame(self.container, bg=_C.BG_SURFACE)
        title_frame.pack(fill=tk.X, pady=(12, 8))

        tk.Label(
            title_frame,
            text="🎮 人生游戏系统",
            font=_F.H2,
            fg=_C.AMBER,
            bg=_C.BG_SURFACE
        ).pack(side=tk.LEFT)

        # 模式指示器
        if mode_name == "morning_routine":
            badge_frame = tk.Frame(self.container, bg=_C.AMBER, padx=12, pady=6)
            badge_frame.pack(anchor=tk.W, pady=(0, 12))
            tk.Label(
                badge_frame,
                text="🌞 晨间冲刺模式 (10/5)",
                font=_F.SMALL,
                fg=_C.BG_VOID,
                bg=_C.AMBER
            ).pack()

    def refresh_ui(self):
        """刷新人生游戏数据展示"""
        # 清理旧内容
        for widget in self.content_area.winfo_children():
            widget.destroy()

        answers = get_latest_synthesis_answers()

        # 滚动容器
        canvas = tk.Canvas(
            self.content_area,
            bg=_C.BG_SURFACE,
            highlightthickness=0,
            highlightcolor=_C.BORDER,
        )
        scrollbar = tk.Scrollbar(self.content_area, orient="vertical", command=canvas.yview)
        scroll_frame = tk.Frame(canvas, bg=_C.BG_SURFACE)

        scroll_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.create_window((0, 0), window=scroll_frame, anchor="nw", width=390)
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # 绘制每个问题
        for q in SYNTHESIS_QUESTIONS:
            ans = answers.get(q["id"], "尚未填写使命内容...")

            # 项目卡片
            q_frame = tk.Frame(scroll_frame, bg=_C.BG_SURFACE)
            q_frame.pack(fill=tk.X, pady=8)

            # 项目头部
            top_f = tk.Frame(q_frame, bg=_C.BG_SURFACE)
            top_f.pack(fill=tk.X)

            # 图标
            tk.Label(
                top_f,
                text=q['icon'],
                font=("Segoe UI", 16),
                fg=_C.AMBER,
                bg=_C.BG_SURFACE,
            ).pack(side=tk.LEFT)

            # 标题
            tk.Label(
                top_f,
                text=q['section'],
                font=_F.BODY_BOLD,
                fg=_C.CYAN,
                bg=_C.BG_SURFACE,
            ).pack(side=tk.LEFT, padx=(8, 0))

            # 角色标签
            role_frame = tk.Frame(top_f, bg=_C.BG_OVERLAY, padx=8, pady=2)
            role_frame.pack(side=tk.RIGHT)
            tk.Label(
                role_frame,
                text=q['game_role'],
                font=_F.TINY,
                fg=_C.FG_MUTED,
                bg=_C.BG_OVERLAY,
            ).pack()

            # 内容
            content_frame = tk.Frame(q_frame, bg=_C.BG_OVERLAY, padx=12, pady=10)
            content_frame.pack(fill=tk.X, pady=(6, 0))

            tk.Label(
                content_frame,
                text=ans,
                font=_F.BODY,
                fg=_C.FG,
                bg=_C.BG_OVERLAY,
                wraplength=360,
                justify="left",
            ).pack(anchor="w")

        # 底部金句卡片
        self._build_quote_section(scroll_frame)

    def _build_quote_section(self, parent):
        """底部金句区"""
        # 分隔线
        sep = tk.Frame(parent, bg=_C.BORDER, height=1)
        sep.pack(fill=tk.X, pady=(16, 12))

        quote = pick_random_quote()

        # 金句卡片
        quote_f = tk.Frame(parent, bg=_C.BG_OVERLAY, padx=16, pady=12)
        quote_f.pack(fill=tk.X)

        # 引号装饰
        tk.Label(
            quote_f,
            text="❝",
            font=("Georgia", 24),
            fg=_C.AMBER,
            bg=_C.BG_OVERLAY,
        ).pack(anchor="w")

        # 金句内容
        tk.Label(
            quote_f,
            text=quote['zh'],
            font=_F.EN_QUOTE,
            fg=_C.FG,
            bg=_C.BG_OVERLAY,
            wraplength=350,
            justify="left",
        ).pack(anchor="w", padx=(24, 0))

        # 来源
        tk.Label(
            quote_f,
            text=f"— {quote['source']}",
            font=_F.SMALL,
            fg=_C.FG_MUTED,
            bg=_C.BG_OVERLAY,
        ).pack(anchor="e", padx=(24, 0), pady=(8, 0))
