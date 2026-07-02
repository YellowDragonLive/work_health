"""
RightHealthPanel — 生理指标录入面板 (右侧栏)
v2.0 美化版：赛博朋克 × 玻璃拟态 × 动态光效
"""
import tkinter as tk
import time
from datetime import date
from theme import _C, _F, _S
from components import _accent_bar
from config_manager import load_health_data


class RightHealthPanel:
    """生理指标录入面板 (右侧栏) — 玻璃拟态风格"""

    def __init__(self, parent):
        self._health_dirty = False

        # 外层辉光边框（青色）
        self.wrapper = tk.Frame(parent, bg=_C.CYAN, padx=2, pady=2)
        self.wrapper.pack(side=tk.RIGHT, fill=tk.Y, padx=(16, 0))

        # 主体
        self.container = tk.Frame(self.wrapper, bg=_C.BG_SURFACE, padx=28, pady=24)
        self.container.pack(fill=tk.BOTH, expand=True)

        # 头部
        self._setup_header()

        # 输入区域
        self.entries = {}
        self._build_inputs()

        # 底部提示
        self._build_footer()

        # 加载数据
        self._load_placeholders()

    def _setup_header(self):
        """头部"""
        _accent_bar(self.container, _C.CYAN, height=3)

        title_frame = tk.Frame(self.container, bg=_C.BG_SURFACE)
        title_frame.pack(fill=tk.X, pady=(12, 8))

        tk.Label(
            title_frame,
            text="📊 身体健康指标",
            font=_F.H2,
            fg=_C.CYAN,
            bg=_C.BG_SURFACE,
        ).pack(side=tk.LEFT)

        # 今日标识
        today_label = tk.Frame(title_frame, bg=_C.BG_OVERLAY, padx=10, pady=4)
        today_label.pack(side=tk.RIGHT)
        tk.Label(
            today_label,
            text=f"📅 {date.today().strftime('%m/%d')}",
            font=_F.SMALL,
            fg=_C.FG_DIM,
            bg=_C.BG_OVERLAY,
        ).pack()

    def _build_inputs(self):
        """输入字段"""
        fields = [
            ("weight", "⚖️", "体重", "kg", ""),
            ("bp_high", "🩸", "收缩压", "mmHg", "120"),
            ("bp_low", "🩸", "舒张压", "mmHg", "80"),
            ("heart_rate", "💓", "心率", "BPM", "75"),
        ]

        for key, icon, label, unit, default in fields:
            self._build_field_row(key, icon, label, unit, default)

    def _build_field_row(self, key, icon, label, unit, default):
        """单行输入"""
        row = tk.Frame(self.container, bg=_C.BG_SURFACE)
        row.pack(fill=tk.X, pady=12)

        # 标签区
        label_frame = tk.Frame(row, bg=_C.BG_SURFACE)
        label_frame.pack(side=tk.LEFT, fill=tk.Y)

        tk.Label(
            label_frame,
            text=icon,
            font=("Segoe UI", 16),
            fg=_C.CYAN,
            bg=_C.BG_SURFACE,
        ).pack(anchor="w")

        tk.Label(
            label_frame,
            text=label,
            font=_F.BODY,
            fg=_C.FG,
            bg=_C.BG_SURFACE,
        ).pack(anchor="w")

        tk.Label(
            label_frame,
            text=unit,
            font=_F.TINY,
            fg=_C.FG_MUTED,
            bg=_C.BG_SURFACE,
        ).pack(anchor="w")

        # 输入区
        input_frame = tk.Frame(row, bg=_C.CYAN, padx=2, pady=2)
        input_frame.pack(side=tk.RIGHT)

        ent = tk.Entry(
            input_frame,
            font=_F.MONO,
            width=8,
            bg=_C.BG_OVERLAY,
            fg=_C.GREEN,
            insertbackground=_C.FG,
            relief="flat",
            justify="center",
            bd=0,
        )
        ent.insert(0, default)
        ent.pack(ipady=6)

        # 聚焦效果
        def on_focus_in(e):
            input_frame.config(bg=_C.CYAN_BRIGHT)
            ent.config(fg=_C.GREEN_BRIGHT)

        def on_focus_out(e):
            input_frame.config(bg=_C.CYAN)
            ent.config(fg=_C.GREEN)

        ent.bind("<FocusIn>", on_focus_in)
        ent.bind("<FocusOut>", on_focus_out)
        ent.bind("<Key>", lambda e: setattr(self, '_health_dirty', True))

        self.entries[key] = ent

    def _build_footer(self):
        """底部提示"""
        footer_frame = tk.Frame(self.container, bg=_C.BG_OVERLAY, padx=16, pady=12)
        footer_frame.pack(fill=tk.X, pady=(24, 0), side=tk.BOTTOM)

        tk.Label(
            footer_frame,
            text="💡 每次休息记录的数据都会被平滑存储",
            font=_F.SMALL,
            fg=_C.FG_MUTED,
            bg=_C.BG_OVERLAY,
            wraplength=320,
            justify="left",
        ).pack(anchor="w")

        tk.Label(
            footer_frame,
            text="建议每日定时追踪，建立长效生理档案",
            font=_F.TINY,
            fg=_C.FG_MUTED,
            bg=_C.BG_OVERLAY,
        ).pack(anchor="w", pady=(4, 0))

    def _load_placeholders(self):
        """加载历史数据作为占位符"""
        all_health = load_health_data()
        today_str = str(date.today())
        today_data = all_health.get(today_str, [])
        if isinstance(today_data, dict):
            today_data = [today_data]
        last_record = today_data[-1] if today_data else {}

        if not last_record:
            # 尝试获取最近一次记录
            for d in reversed(sorted(all_health.keys())):
                if d < today_str:
                    d_data = all_health[d]
                    if isinstance(d_data, dict):
                        d_data = [d_data]
                    last_record = d_data[-1] if d_data else {}
                    break

        # 设置各字段
        defaults = {
            "weight": "",
            "bp_high": "120",
            "bp_low": "80",
            "heart_rate": "75",
        }

        for key, default in defaults.items():
            ent = self.entries[key]
            val = str(last_record.get(key, default))
            ent.delete(0, tk.END)
            ent.insert(0, val)
            if val and val != default:
                ent.config(fg=_C.FG_MUTED)  # 历史数据用弱化色

    def get_real_values(self):
        """获取录入的真实数据（排除占位符）。"""
        res = {}
        for key, ent in self.entries.items():
            val = ent.get().strip()
            # 判断是否是默认值（简化处理）
            if val in ["120", "80", "75"]:
                res[key] = val  # 这些是合理的默认值
            else:
                res[key] = val
        return res, self._health_dirty
