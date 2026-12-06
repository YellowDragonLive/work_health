"""双色温护眼视觉令牌：日间森系富氧色板 + 夜间零蓝光烛光琥珀色板。"""


class DayTheme:
    """日间拉伸与看板配色（深邃森林底色 + 翡翠鲜活青绿）。"""
    BG_ROOT = "#061017"
    BG_CARD = "#0d1d29"
    BG_STEP_IDLE = "#112534"
    BG_STEP_ACTIVE = "#133836"
    BG_HOVER = "#193549"

    BORDER = "#1e3a4c"
    ACCENT = "#10b981"         # 翡翠绿
    ACCENT_BRIGHT = "#34d399"
    CYAN = "#14b8a6"           # 松石青
    AMBER = "#f59e0b"
    DANGER = "#f43f5e"

    FG_MAIN = "#ecfdf5"
    FG_SUB = "#94a3b8"
    FG_MUTED = "#526a7e"


class NightTheme:
    """夜间 21:00 后零蓝光助眠配色（极暗暖炭底色 + 柔和琥珀烛光，保护褪黑素分泌）。"""
    BG_ROOT = "#0b0705"
    BG_CARD = "#17100b"
    BG_ELEVATED = "#241810"
    BG_HOVER = "#312116"

    BORDER = "#3d2817"
    AMBER = "#f59e0b"
    AMBER_SOFT = "#fbbf24"
    CORAL = "#fb7185"          # 宵禁期柔和警示色

    FG_MAIN = "#fef3c7"        # 暖米白
    FG_SUB = "#d6b88d"
    FG_MUTED = "#856a4b"


class NapTheme:
    """午休 20 分钟 Power Nap / NSDR 专属静谧深靛暮光色板（柔光低刺激，不刺眼）。"""
    BG_ROOT = "#080c17"
    BG_CARD = "#11182a"
    BG_ELEVATED = "#1a243d"
    BG_HOVER = "#233152"

    BORDER = "#2a3b63"
    INDIGO = "#818cf8"
    INDIGO_SOFT = "#a5b4fc"
    TEAL_SOFT = "#5eead4"

    FG_MAIN = "#eef2ff"
    FG_SUB = "#94a3b8"
    FG_MUTED = "#64748b"


class Fonts:
    """全局中文字体层级令牌（针对高分屏可读性优化）。"""
    HERO = ("Microsoft YaHei UI", 32, "bold")
    H1 = ("Microsoft YaHei UI", 22, "bold")
    H2 = ("Microsoft YaHei UI", 17, "bold")
    H3 = ("Microsoft YaHei UI", 14, "bold")
    STEP_TITLE = ("Microsoft YaHei UI", 16, "bold")
    BODY_LG = ("Microsoft YaHei UI", 14)
    BODY = ("Microsoft YaHei UI", 12)
    SMALL = ("Microsoft YaHei UI", 10)
    TIMER = ("Consolas", 38, "bold")
    MONO = ("Consolas", 13, "bold")
    BTN_MAIN = ("Microsoft YaHei UI", 15, "bold")
    BTN_SUB = ("Microsoft YaHei UI", 12)
