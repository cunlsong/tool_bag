import sys
import tkinter as tk
from tkinter import ttk

# 配色（清爽明亮风）
BG = "#f3f4f6"
SURFACE = "#ffffff"
HEADER_BG = "#ffffff"
HEADER_SUB = "#6b7280"
PRIMARY = "#0284c7"  # 沉稳的蓝色
PRIMARY_ACTIVE = "#0369a1"
PRIMARY_DISABLED = "#9ca3af"
SECONDARY_BG = "#ffffff"
SECONDARY_BORDER = "#d1d5db"
SECONDARY_ACTIVE = "#f3f4f6"
TEXT = "#111827"
TEXT_MUTED = "#6b7280"
BORDER = "#e5e7eb"
LOG_BG = "#ffffff"
LOG_FG = "#111827"
LOG_CURSOR = "#000000"
ACCENT_LINE = "#0284c7"

FONT_UI = ("Microsoft YaHei UI", 10)
FONT_UI_BOLD = ("Microsoft YaHei UI", 10, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 16, "bold")
FONT_SUB = ("Microsoft YaHei UI", 9)
FONT_LOG = ("Cascadia Mono", 10) if sys.platform == "win32" else ("Consolas", 10)
FONT_HINT = ("Microsoft YaHei UI", 9)


def enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def apply_theme(root: tk.Tk) -> ttk.Style:
    enable_dpi_awareness()
    root.configure(bg=BG)

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", background=BG, foreground=TEXT, font=FONT_UI)
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=SURFACE)
    style.configure("Card.TRadiobutton", background=SURFACE, foreground=TEXT, font=FONT_UI)
    style.map("Card.TRadiobutton", background=[("active", SURFACE), ("selected", SURFACE)])
    style.configure("Card.TCheckbutton", background=SURFACE, foreground=TEXT, font=FONT_UI)
    style.map("Card.TCheckbutton", background=[("active", SURFACE), ("selected", SURFACE)])

    style.configure(
        "TLabelframe",
        background=SURFACE,
        bordercolor=BORDER,
        lightcolor=SURFACE,
        darkcolor=BORDER,
        relief="solid",
        borderwidth=1,
    )
    style.configure(
        "TLabelframe.Label",
        background=SURFACE,
        foreground=PRIMARY,
        font=FONT_UI_BOLD,
        padding=(4, 0)
    )

    style.configure("TLabel", background=BG, foreground=TEXT, font=FONT_UI)
    style.configure("Card.TLabel", background=SURFACE, foreground=TEXT, font=FONT_UI)
    style.configure("Muted.TLabel", background=BG, foreground=TEXT_MUTED, font=FONT_HINT)
    style.configure("CardMuted.TLabel", background=SURFACE, foreground=TEXT_MUTED, font=FONT_HINT)

    # 多选下拉行：选中（主题蓝、加粗）/ 未选（淡灰）
    style.configure("DropdownItem.TLabel", background=SURFACE, foreground=TEXT_MUTED, font=FONT_UI)
    style.configure("DropdownItemPicked.TLabel", background=SURFACE, foreground=PRIMARY, font=FONT_UI_BOLD)

    style.configure(
        "TEntry",
        fieldbackground="#f8fafc",
        foreground=TEXT,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        padding=6,
    )

    style.configure(
        "TRadiobutton",
        background=SURFACE,
        foreground=TEXT,
        font=FONT_UI,
    )
    style.map(
        "TRadiobutton",
        background=[("active", SURFACE), ("selected", SURFACE)],
    )

    style.configure(
        "Treeview",
        background=SURFACE,
        foreground=TEXT,
        fieldbackground=SURFACE,
        borderwidth=0,
        rowheight=28,
        font=FONT_UI,
    )
    style.map(
        "Treeview",
        background=[("selected", SURFACE)],
        foreground=[("selected", TEXT)],
    )

    style.configure(
        "Secondary.TButton",
        background=SECONDARY_BG,
        foreground=TEXT,
        bordercolor=SECONDARY_BORDER,
        lightcolor=SECONDARY_BG,
        darkcolor=SECONDARY_BG,
        padding=(14, 4),
        font=FONT_UI,
    )
    style.map(
        "Secondary.TButton",
        background=[("active", SECONDARY_ACTIVE), ("pressed", BORDER)],
        bordercolor=[("active", SECONDARY_BORDER)],
    )

    style.configure(
        "Accent.TButton",
        background=PRIMARY,
        foreground="#ffffff",
        bordercolor=PRIMARY,
        lightcolor=PRIMARY,
        darkcolor=PRIMARY,
        padding=(16, 6),
        font=FONT_UI_BOLD,
    )
    style.map(
        "Accent.TButton",
        background=[
            ("active", PRIMARY_ACTIVE),
            ("pressed", PRIMARY_ACTIVE),
            ("disabled", PRIMARY_DISABLED),
        ],
        bordercolor=[
            ("active", PRIMARY_ACTIVE),
            ("pressed", PRIMARY_ACTIVE),
            ("disabled", PRIMARY_DISABLED),
        ],
        foreground=[("disabled", "#f8fafc")],
    )

    # 下拉菜单工具栏专用小按钮
    style.configure(
        "Small.TButton",
        background=SECONDARY_BG,
        foreground=TEXT,
        bordercolor=SECONDARY_BORDER,
        lightcolor=SECONDARY_BG,
        darkcolor=SECONDARY_BG,
        padding=(6, 2),
        font=FONT_HINT,
    )
    style.map(
        "Small.TButton",
        background=[("active", SECONDARY_ACTIVE), ("pressed", BORDER)],
        bordercolor=[("active", SECONDARY_BORDER)],
    )

    style.configure(
        "AccentSmall.TButton",
        background=PRIMARY,
        foreground="#ffffff",
        bordercolor=PRIMARY,
        lightcolor=PRIMARY,
        darkcolor=PRIMARY,
        padding=(8, 2),
        font=FONT_HINT,
    )
    style.map(
        "AccentSmall.TButton",
        background=[("active", PRIMARY_ACTIVE), ("pressed", PRIMARY_ACTIVE), ("disabled", PRIMARY_DISABLED)],
        bordercolor=[("active", PRIMARY_ACTIVE), ("pressed", PRIMARY_ACTIVE), ("disabled", PRIMARY_DISABLED)],
        foreground=[("disabled", "#f8fafc")],
    )

    return style


def build_header(parent: tk.Widget) -> tk.Frame:
    """顶部标题栏"""
    bar = tk.Frame(parent, bg=HEADER_BG)
    bar.pack(fill=tk.X)

    # 底部加一条细线
    bottom_line = tk.Frame(bar, bg=BORDER, height=1)
    bottom_line.pack(side=tk.BOTTOM, fill=tk.X)

    inner = tk.Frame(bar, bg=HEADER_BG)
    inner.pack(fill=tk.BOTH, expand=True, padx=24, pady=14)

    logo = tk.Label(
        inner, text="⬡", font=("Segoe UI Symbol", 24),
        bg=HEADER_BG, fg=PRIMARY,
    )
    logo.pack(side=tk.LEFT, padx=(0, 16))

    text_col = tk.Frame(inner, bg=HEADER_BG)
    text_col.pack(side=tk.LEFT, fill=tk.Y)

    tk.Label(
        text_col, text="日志解析工具",
        font=FONT_TITLE, bg=HEADER_BG, fg=TEXT,
    ).pack(anchor=tk.W)
    tk.Label(
        text_col, text="ROS Bag 解析 · PCM 语音识别 · 批量报告",
        font=FONT_SUB, bg=HEADER_BG, fg=HEADER_SUB,
    ).pack(anchor=tk.W, pady=(2, 0))

    ver = tk.Label(
        inner, text="V1.0",
        font=("Microsoft YaHei UI", 9), bg=HEADER_BG, fg=HEADER_SUB,
    )
    ver.pack(side=tk.RIGHT, anchor=tk.NE)

    return bar
