"""
Theme — 统一 UI 令牌 (Tokens)
v2.0 美化版：赛博朋克 × 玻璃拟态 × 动态光效
"""
import tkinter as tk


class _C:
    """Color Tokens — 统一配色令牌"""

    # ── 背景层级（深 → 浅）────────────────────────────────────────────────────
    BG_VOID    = "#04080f"      # 最深：窗口底色（近黑深蓝）
    BG_BASE    = "#080d18"      # 主区域
    BG_SURFACE = "#0d1526"      # 卡片/面板（微透感）
    BG_OVERLAY = "#131d30"      # 浮层/输入框
    BG_HOVER   = "#1a2840"      # hover 态

    # ── 边框与发光 ───────────────────────────────────────────────────────────
    BORDER      = "#1e2d4a"     # 普通边框
    BORDER_LIGHT = "#2a3f6b"    # 亮边框
    BORDER_GLOW = "#3b82f6"     # 蓝辉边框

    # 玻璃拟态辉光
    GLASS_GLOW   = "#1e3a5f"    # 玻璃边缘光晕
    GLASS_BORDER = "#2a4a7a"    # 玻璃边框

    # ── 强调色（霓虹系）──────────────────────────────────────────────────────
    AMBER       = "#f59e0b"
    AMBER_GLOW  = "#fbbf24"     # 琥珀辉光
    AMBER_DIM   = "#b45309"     # 琥珀暗

    BLUE        = "#3b82f6"
    BLUE_BRIGHT = "#60a5fa"     # 亮蓝
    BLUE_DEEP   = "#1d4ed8"     # 深蓝

    CYAN        = "#06b6d4"
    CYAN_BRIGHT = "#22d3ee"     # 亮青
    CYAN_DEEP   = "#0891b2"     # 深青
    CYAN_GLOW   = "#0ea5e9"     # 青辉光

    GREEN       = "#10b981"
    GREEN_BRIGHT= "#34d399"     # 亮绿
    GREEN_DEEP  = "#047857"     # 深绿
    GREEN_GLOW  = "#22c55e"     # 绿辉光

    RED         = "#ef4444"
    RED_BRIGHT  = "#f87171"     # 亮红
    RED_GLOW    = "#dc2626"     # 红辉光

    PURPLE      = "#8b5cf6"
    PURPLE_BRIGHT= "#a78bfa"    # 亮紫
    PURPLE_GLOW = "#7c3aed"     # 紫辉光

    # ── 文字层级 ─────────────────────────────────────────────────────────────
    FG          = "#e8f0fc"     # 主文字（近白带蓝）
    FG_DIM      = "#94a3b8"     # 次要文字
    FG_MUTED    = "#4a5568"     # 弱化文字
    FG_LINK     = "#60a5fa"     # 链接色

    # ── 语义化映射 ───────────────────────────────────────────────────────────
    ACCENT      = CYAN
    PROGRESS    = GREEN
    URGENT      = RED
    WARNING     = AMBER
    RECORD      = PURPLE
    TEXT_MAIN   = FG
    TEXT_DIM    = FG_DIM
    TEXT_MUTED  = FG_MUTED

    # ── 渐变预设（用于 canvas 绘制）──────────────────────────────────────────
    GRADIENT_WORK = [  # 工作时段渐变：蓝→青
        ("#1e3a5f", 0.0),
        ("#0891b2", 1.0),
    ]
    GRADIENT_REST = [  # 休息时段渐变：绿→青
        ("#047857", 0.0),
        ("#06b6d4", 1.0),
    ]
    GRADIENT_URGENT = [  # 紧急状态渐变：红→橙
        ("#dc2626", 0.0),
        ("#f59e0b", 1.0),
    ]


class _F:
    """Font Tokens — 字体令牌"""

    # 标题层级
    HERO     = ("Segoe UI", 36, "bold")           # 全屏大标题
    TITLE    = ("Microsoft YaHei UI", 26, "bold") # 主标题
    H1       = ("Microsoft YaHei UI", 22, "bold") # 一级标题
    H2       = ("Microsoft YaHei UI", 18, "bold") # 二级标题
    H3       = ("Microsoft YaHei UI", 15, "bold") # 三级标题

    # 正文
    BODY_BOLD = ("Microsoft YaHei UI", 13, "bold")
    BODY      = ("Microsoft YaHei UI", 13)
    BODY_LG   = ("Microsoft YaHei UI", 15)
    BODY_SM   = ("Microsoft YaHei UI", 12)

    # 英文装饰
    EN_TITLE  = ("Segoe UI", 20, "bold italic")
    EN_BODY   = ("Segoe UI", 14, "italic")
    EN_QUOTE  = ("Georgia", 16, "italic")

    # 小字
    SMALL     = ("Microsoft YaHei UI", 11)
    TINY      = ("Microsoft YaHei UI", 10)

    # 特殊
    TIMER     = ("Consolas", 48, "bold")          # 倒计时数字
    TIMER_SM  = ("Consolas", 32, "bold")          # 小型倒计时
    BTN       = ("Microsoft YaHei UI", 14, "bold")
    BTN_SM    = ("Microsoft YaHei UI", 12)
    MONO      = ("Consolas", 14)                   # 数字输入
    MONO_SM   = ("Consolas", 12)                   # 小号数字


class _S:
    """Style Tokens — 样式效果令牌"""

    # 圆角
    RADIUS_SM  = 6
    RADIUS_MD  = 10
    RADIUS_LG  = 16
    RADIUS_XL  = 24

    # 阴影（offset_x, offset_y, blur, color）
    SHADOW_SM  = (0, 2, 8, "#00000040")
    SHADOW_MD  = (0, 4, 16, "#00000050")
    SHADOW_LG  = (0, 8, 32, "#00000060")
    SHADOW_GLOW_CYAN = (0, 0, 20, "#06b6d440")
    SHADOW_GLOW_AMBER= (0, 0, 20, "#f59e0b40")
    SHADOW_GLOW_GREEN= (0, 0, 20, "#10b98140")

    # 内边距
    PAD_XS = 4
    PAD_SM = 8
    PAD_MD = 16
    PAD_LG = 24
    PAD_XL = 32

    # 动画时长 (ms)
    ANIM_FAST  = 150
    ANIM_NORM  = 300
    ANIM_SLOW  = 500
