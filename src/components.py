"""
Components — 通用 UI 组件库
v2.0 美化版：赛博朋克 × 玻璃拟态 × 动态光效
"""
import tkinter as tk
import time
import math
from theme import _C, _F, _S


# ═══════════════════════════════════════════════════════════════════════════════
# 工具函数
# ═══════════════════════════════════════════════════════════════════════════════

def _hover(widget, normal_bg, hover_bg, duration=_S.ANIM_FAST):
    """给任意 widget 绑定鼠标 hover 颜色平滑过渡。"""
    def on_enter(e):
        widget.config(bg=hover_bg)
    def on_leave(e):
        widget.config(bg=normal_bg)
    widget.bind("<Enter>", on_enter)
    widget.bind("<Leave>", on_leave)


# ═══════════════════════════════════════════════════════════════════════════════
# 按钮系列
# ═══════════════════════════════════════════════════════════════════════════════

def _make_button(parent, text, command, bg, hover_bg, fg="white",
                 font=_F.BTN, padx=36, pady=14, **kw):
    """创建带 hover 效果的扁平按钮。"""
    btn = tk.Button(
        parent, text=text, command=command,
        font=font, bg=bg, fg=fg,
        activebackground=hover_bg, activeforeground=fg,
        relief="flat", bd=0, padx=padx, pady=pady,
        cursor="hand2", **kw,
    )
    _hover(btn, bg, hover_bg)
    return btn


def create_modern_button(parent, text, command):
    """编辑器/表单使用的标准现代按钮。"""
    return _make_button(
        parent, text, command,
        bg=_C.ACCENT, hover_bg=_C.CYAN_BRIGHT, fg=_C.FG
    )


def create_glass_button(parent, text, command, accent_color=None, **kw):
    """玻璃拟态按钮 — 带发光边框效果"""
    if accent_color is None:
        accent_color = _C.CYAN

    # 创建外框容器（用于发光效果）
    container = tk.Frame(parent, bg=accent_color, padx=2, pady=2)

    btn = tk.Button(
        container, text=text, command=command,
        font=_F.BTN, bg=_C.BG_SURFACE, fg=accent_color,
        activebackground=_C.BG_HOVER, activeforeground=_C.FG,
        relief="flat", bd=0, padx=kw.get('padx', 32), pady=kw.get('pady', 12),
        cursor="hand2",
    )
    btn.pack()

    def on_enter(e):
        btn.config(bg=_C.BG_HOVER)
        container.config(bg=accent_color)
        btn.config(fg=_C.FG)

    def on_leave(e):
        btn.config(bg=_C.BG_SURFACE)
        container.config(bg=accent_color)
        btn.config(fg=accent_color)

    btn.bind("<Enter>", on_enter)
    btn.bind("<Leave>", on_leave)

    container.btn = btn  # 方便外部访问实际按钮
    return container


def create_icon_button(parent, icon, command, size=36, bg=None, icon_color=None):
    """图标按钮 — 圆形悬停效果"""
    if bg is None:
        bg = _C.BG_SURFACE
    if icon_color is None:
        icon_color = _C.FG_DIM

    size = max(size, 32)

    container = tk.Frame(parent, bg=bg, width=size, height=size)
    container.pack_propagate(False)

    btn = tk.Button(
        container, text=icon, command=command,
        font=("Segoe UI", size // 3), bg=bg, fg=icon_color,
        activebackground=_C.BG_HOVER, activeforeground=_C.FG,
        relief="flat", bd=0, cursor="hand2",
    )
    btn.pack(fill=tk.BOTH, expand=True)

    def on_enter(e):
        btn.config(bg=_C.BG_HOVER)
        container.config(bg=_C.BORDER)

    def on_leave(e):
        btn.config(bg=bg)
        container.config(bg=bg)

    btn.bind("<Enter>", on_enter)
    btn.bind("<Leave>", on_leave)

    return container


# ═══════════════════════════════════════════════════════════════════════════════
# 装饰组件
# ═══════════════════════════════════════════════════════════════════════════════

def _separator(parent, color=_C.BORDER, height=1, **pack_kw):
    """水平分隔线 — 带渐变效果"""
    sep = tk.Frame(parent, bg=color, height=height)
    sep.pack(fill=tk.X, **pack_kw)
    return sep


def _accent_bar(parent, color=_C.AMBER, height=3, **pack_kw):
    """强调色装饰条 — 可带辉光"""
    bar = tk.Frame(parent, bg=color, height=height)
    bar.pack(fill=tk.X, **pack_kw)
    return bar


def create_glow_line(parent, color=_C.CYAN, height=2, width_percent=100):
    """发光线条 — 用于分隔和强调"""
    canvas = tk.Canvas(parent, bg=parent.cget('bg') if hasattr(parent, 'cget') else _C.BG_VOID,
                       height=height, highlightthickness=0)

    w = canvas.winfo_reqwidth() if width_percent == 100 else int(canvas.winfo_reqwidth() * width_percent / 100)
    canvas.create_line(0, height//2, w, height//2, fill=color, width=height)

    def on_config(e):
        canvas.delete("all")
        w = e.width
        canvas.create_line(0, height//2, w, height//2, fill=color, width=height)

    canvas.bind("<Configure>", on_config)
    return canvas


def create_corner_accent(parent, corner="tl", color=_C.CYAN, size=20):
    """角落装饰 — 左上/右上/左下/右下 角标"""
    canvas = tk.Canvas(parent, bg=parent.cget('bg') if hasattr(parent, 'cget') else _C.BG_VOID,
                       width=size, height=size, highlightthickness=0)

    positions = {
        "tl": (0, 0, size, 3, 3, size),
        "tr": (0, 0, size, 3, size-3, size),
        "bl": (0, size, size, size-3, 3, 0),
        "br": (0, size, size, size-3, size-3, 0),
    }

    if corner in positions:
        coords = positions[corner]
        canvas.create_line(*coords[:4], fill=color, width=2)
        canvas.create_line(*coords[2:], fill=color, width=2)

    return canvas


# ═══════════════════════════════════════════════════════════════════════════════
# 玻璃拟态卡片
# ═══════════════════════════════════════════════════════════════════════════════

class GlassCard(tk.Frame):
    """玻璃拟态卡片 — 带发光边框和阴影效果"""

    def __init__(self, parent, accent_color=None, glow=True, radius=_S.RADIUS_MD,
                 alpha=0.8, **kwargs):
        self.accent_color = accent_color or _C.CYAN
        self.glow = glow
        self.radius = radius
        self.alpha = alpha

        # 外层辉光边框
        if glow:
            super().__init__(
                parent,
                bg=self.accent_color,
                padx=2, pady=2,
                **kwargs
            )
        else:
            super().__init__(
                parent,
                bg=_C.BORDER,
                padx=1, pady=1,
                **kwargs
            )

        # 内层主体
        self.inner = tk.Frame(self, bg=_C.BG_SURFACE, **kwargs)
        self.inner.pack(fill=tk.BOTH, expand=True)

    def config(self, **kwargs):
        """同步配置到内层"""
        super().config(**kwargs)

    def pack(self, **kwargs):
        super().pack(**kwargs)
        self.inner.pack_configure(**kwargs)

    def pack_forget(self):
        super().pack_forget()

    def grid(self, **kwargs):
        super().grid(**kwargs)
        self.inner.grid_configure(**kwargs)

    def destroy(self):
        super().destroy()


class AnimatedCard(GlassCard):
    """带入场动画的玻璃卡片"""

    def __init__(self, parent, accent_color=None, animation="fade_up", **kwargs):
        super().__init__(parent, accent_color, **kwargs)
        self.animation = animation
        self._animating = True

    def animate_in(self, delay_ms=0):
        """入场动画：淡入+上移"""
        self.inner.config(bg=_C.BG_VOID)
        self.inner.update()

        def step():
            if not self._animating:
                return
            self.inner.config(bg=_C.BG_SURFACE)
            self._animating = False

        if delay_ms > 0:
            self.inner.after(delay_ms, step)
        else:
            step()


# ═══════════════════════════════════════════════════════════════════════════════
# 环形计时器（增强版）
# ═══════════════════════════════════════════════════════════════════════════════

class _CircleTimer:
    """环形倒计时进度条 — 赛博朋克风格"""

    def __init__(self, parent, size=200, line_w=6, bg=_C.BG_VOID):
        self.size = size
        self.lw = line_w
        self.current_color = _C.CYAN
        self._pulse_job = None

        self.canvas = tk.Canvas(
            parent, width=size, height=size,
            bg=bg, highlightthickness=0,
        )

        pad = line_w + 4

        # 外圈辉光轨道
        self.canvas.create_oval(
            pad - 2, pad - 2, size - pad + 2, size - pad + 2,
            outline=_C.GLASS_GLOW, width=line_w + 4,
        )

        # 背景轨道（暗色圆环）
        self.canvas.create_oval(
            pad, pad, size - pad, size - pad,
            outline=_C.BORDER, width=line_w,
        )

        # 前景弧（活跃进度）
        self.arc = self.canvas.create_arc(
            pad, pad, size - pad, size - pad,
            start=90, extent=-360,
            outline=_C.CYAN, width=line_w, style=tk.ARC,
        )

        # 中心大数字
        self.time_id = self.canvas.create_text(
            size // 2, size // 2 - 10,
            text="00:00", fill=_C.FG,
            font=_F.TIMER,
        )

        # "剩余" 标签
        self.label_id = self.canvas.create_text(
            size // 2, size // 2 + 26,
            text="R E M A I N", fill=_C.FG_DIM,
            font=_F.SMALL,
        )

        # 状态指示器（顶部小圆点）
        dot_x = size // 2
        dot_y = pad - 10
        self.dot = self.canvas.create_oval(
            dot_x - 4, dot_y - 4, dot_x + 4, dot_y + 4,
            fill=_C.CYAN, outline=""
        )

    def update(self, remaining, total, color_mode="normal"):
        """刷新进度弧和数字。"""
        if total <= 0:
            return

        ratio = remaining / total

        # 颜色随剩余比例变化
        if color_mode == "work":
            if ratio > 0.5:
                self.current_color = _C.CYAN
            elif ratio > 0.2:
                self.current_color = _C.AMBER
            else:
                self.current_color = _C.RED
        elif color_mode == "rest":
            self.current_color = _C.GREEN
        else:
            if ratio > 0.5:
                self.current_color = _C.CYAN
            elif ratio > 0.2:
                self.current_color = _C.AMBER
            else:
                self.current_color = _C.RED

        self.canvas.itemconfig(self.arc, extent=-360 * ratio, outline=self.current_color)
        self.canvas.itemconfig(self.dot, fill=self.current_color)

        mins, secs = divmod(int(remaining), 60)
        self.canvas.itemconfig(self.time_id, text=f"{mins:02d}:{secs:02d}")

        # 最后10秒闪烁效果
        if remaining <= 10 and remaining > 0:
            self._blink_dot()

    def _blink_dot(self):
        """小圆点闪烁"""
        if not hasattr(self, 'dot'):
            return
        current = self.canvas.itemcget(self.dot, "fill")
        new_color = _C.BG_VOID if current == self.current_color else self.current_color
        self.canvas.itemconfig(self.dot, fill=new_color)
        self._pulse_job = self.canvas.after(500, self._blink_dot)

    def start_pulse(self):
        """开始呼吸脉冲动画"""
        self._pulse()

    def _pulse(self, step=0):
        """呼吸脉冲"""
        if not hasattr(self, 'arc'):
            return
        alpha = abs(math.sin(step * 0.05))
        # 简化：只用透明度暗示
        self.canvas.after(50, lambda: self._pulse(step + 1))

    def stop_pulse(self):
        """停止动画"""
        if self._pulse_job:
            self.canvas.after_cancel(self._pulse_job)
            self._pulse_job = None

    def pack(self, **kw):
        self.canvas.pack(**kw)

    def destroy(self):
        self.stop_pulse()
        self.canvas.destroy()


class MiniCircleTimer:
    """小型环形进度 — 用于面板内嵌"""

    def __init__(self, parent, size=60, line_w=4, color=_C.CYAN):
        self.size = size
        self.lw = line_w
        self.color = color

        self.canvas = tk.Canvas(
            parent, width=size, height=size,
            bg=_C.BG_SURFACE, highlightthickness=0,
        )

        pad = line_w + 2
        self.canvas.create_oval(
            pad, pad, size - pad, size - pad,
            outline=_C.BORDER, width=line_w,
        )
        self.arc = self.canvas.create_arc(
            pad, pad, size - pad, size - pad,
            start=90, extent=0,
            outline=color, width=line_w, style=tk.ARC,
        )
        self.text_id = self.canvas.create_text(
            size // 2, size // 2,
            text="0%", fill=_C.FG,
            font=_F.SMALL,
        )

    def update(self, remaining, total):
        ratio = remaining / total if total > 0 else 0
        self.canvas.itemconfig(self.arc, extent=-360 * ratio)
        self.canvas.itemconfig(self.text_id, text=f"{int(ratio * 100)}%")

    def pack(self, **kw):
        self.canvas.pack(**kw)


# ═══════════════════════════════════════════════════════════════════════════════
# 进度条系列
# ═══════════════════════════════════════════════════════════════════════════════

class CyberProgressBar(tk.Frame):
    """赛博朋克风格进度条"""

    def __init__(self, parent, height=8, color=_C.CYAN, bg_color=_C.BORDER, **kwargs):
        super().__init__(parent, bg=bg_color, **kwargs)
        self.height = height
        self.color = color
        self.ratio = 0.0

        self.canvas = tk.Canvas(
            self, width=kwargs.get('width', 200), height=height,
            bg=bg_color, highlightthickness=0
        )
        self.canvas.pack(fill=tk.X, expand=True)

        self.fill_id = self.canvas.create_rectangle(
            0, 0, 0, height,
            fill=color, outline=""
        )

        # 发光条
        self.glow_id = self.canvas.create_rectangle(
            0, 0, 0, height,
            fill=color, outline=""
        )

    def set_progress(self, ratio):
        ratio = max(0, min(1, ratio))
        self.ratio = ratio
        w = self.canvas.winfo_reqwidth()
        fill_w = int(w * ratio)
        self.canvas.coords(self.fill_id, 0, 0, fill_w, self.height)

    def pack(self, **kw):
        super().pack(**kw)


# ═══════════════════════════════════════════════════════════════════════════════
# 输入框增强
# ═══════════════════════════════════════════════════════════════════════════════

def create_cyber_entry(parent, placeholder="", width=10, font=_F.MONO,
                        entry_color=None, accent_color=None):
    """赛博朋克风格输入框 — 带发光边框"""
    if entry_color is None:
        entry_color = _C.BG_OVERLAY
    if accent_color is None:
        accent_color = _C.CYAN

    frame = tk.Frame(parent, bg=accent_color, padx=1, pady=1)
    entry = tk.Entry(
        frame, font=font, width=width,
        bg=entry_color, fg=_C.GREEN,
        insertbackground=_C.FG,
        relief="flat", justify="center",
        bd=0,
    )
    entry.pack()

    def on_focus_in(e):
        frame.config(bg=accent_color)
        entry.config(fg=_C.GREEN_BRIGHT)

    def on_focus_out(e):
        frame.config(bg=_C.BORDER)
        entry.config(fg=_C.GREEN)

    entry.bind("<FocusIn>", on_focus_in)
    entry.bind("<FocusOut>", on_focus_out)

    if placeholder:
        entry._placeholder = placeholder
        entry.insert(0, placeholder)
        entry.config(fg=_C.FG_MUTED)

        def _clear_placeholder(e):
            if entry.get() == placeholder:
                entry.delete(0, tk.END)
                entry.config(fg=_C.GREEN)

        entry.bind("<FocusIn>", lambda e: _clear_placeholder(e), add="+")

    frame.entry = entry
    return frame


# ═══════════════════════════════════════════════════════════════════════════════
# 标签增强
# ═══════════════════════════════════════════════════════════════════════════════

def create_glow_label(parent, text, color=_C.CYAN, font=None, **kwargs):
    """发光文字标签"""
    if font is None:
        font = _F.BODY

    label = tk.Label(parent, text=text, font=font, fg=color, bg="transparent", **kwargs)

    # 通过 Canvas 绘制发光效果
    # Tkinter 原生不支持文字发光，用阴影模拟
    label.config(fg=color)

    return label


class Badge(tk.Frame):
    """徽章/标签 — 用于模式指示"""

    def __init__(self, parent, text, color=_C.CYAN, **kwargs):
        super().__init__(parent, bg=color, padx=10, pady=4, **kwargs)
        tk.Label(
            self, text=text, font=_F.SMALL,
            fg=_C.FG if self._contrast_text(color) else _C.BG_VOID,
            bg=color,
        ).pack()


# ═══════════════════════════════════════════════════════════════════════════════
# 图标库（纯文字 Emoji 代替 SVG）
# ═══════════════════════════════════════════════════════════════════════════════

class IconConstants:
    """图标常量"""
    # 状态
    WORK = "⚡"
    REST = "🧘"
    THINK = "💭"
    RECORD = "📝"
    ALERT = "🚨"

    # 健康
    HEART = "❤️"
    WEIGHT = "⚖️"
    PRESSURE = "🩸"
    PULSE = "💓"

    # 游戏
    TARGET = "🎯"
    STAR = "⭐"
    SWORD = "⚔️"
    SHIELD = "🛡️"

    # 动作
    PLAY = "▶"
    PAUSE = "⏸"
    STOP = "⏹"
    SETTINGS = "⚙"
    CLOSE = "✕"
    MINIMIZE = "−"
    MAXIMIZE = "□"
    REFRESH = "↻"
