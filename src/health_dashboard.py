"""Health Dashboard — 健康管理窗口（录入 + 趋势图展示）。

独立窗口，非全屏，居中显示。
"""

import tkinter as tk
from tkinter import ttk
import logging
import os
import subprocess
import sys
import threading
from datetime import date
from PIL import Image, ImageTk

from theme import _C, _F, _S
from config_manager import load_health_data, save_health_data
from components import _make_button, create_glow_line


# 路径
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(SCRIPT_DIR)
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
REPORT_IMG = os.path.join(ASSETS_DIR, "health_report.png")


def _run_report_script():
    """在子线程运行 report.py 生成图表。"""
    script_path = os.path.join(BASE_DIR, "scripts", "report.py")
    lib_path = os.path.join(BASE_DIR, "lib")

    def run():
        try:
            env = os.environ.copy()
            env["PYTHONPATH"] = lib_path
            subprocess.Popen(
                [sys.executable, script_path],
                env=env,
                creationflags=subprocess.DETACHED_PROCESS
            )
        except Exception as e:
            logging.error(f"Failed to run report.py: {e}")

    threading.Thread(target=run, daemon=True).start()


class HealthDashboard:
    """健康管理窗口。"""

    def __init__(self, parent=None):
        self.parent = parent or tk.Tk()
        self.root = None
        self.entries = {}  # 输入框字典
        self.report_label = None
        self.report_image = None
        self.save_button = None

    def show(self):
        """显示窗口。"""
        self.root = tk.Toplevel(self.parent)
        self.root.title("健康管理")
        self.root.geometry("900x750")
        self.root.resizable(False, False)
        self.root.configure(bg=_C.BG_VOID)

        # 居中
        self.root.update_idletasks()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - 900) // 2
        y = (sh - 750) // 2
        self.root.geometry(f"900x750+{x}+{y}")

        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self._build_ui()

        # 预填今日数据
        self._prefill_today()

        self.root.lift()
        self.root.focus_force()

    def _build_ui(self):
        """构建 UI。"""
        # 主容器
        main = tk.Frame(self.root, bg=_C.BG_VOID)
        main.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

        # 标题行
        header = tk.Frame(main, bg=_C.BG_VOID)
        header.pack(fill=tk.X, pady=(0, 16))

        title = tk.Label(header, text="📊 健康管理", font=(_F.MAIN, 18, "bold"),
                         fg=_C.FG, bg=_C.BG_VOID)
        title.pack(side=tk.LEFT)

        refresh_btn = _make_button(header, "🔄 刷新报表", self._refresh_report,
                                  bg=_C.BG_SURFACE, fg=_C.FG,
                                  active_bg=_C.BG_HOVER, width=12)
        refresh_btn.pack(side=tk.RIGHT)

        create_glow_line(main, color=_C.BORDER, width=1).pack(fill=tk.X, pady=(0, 16))

        # 今日录入区域
        form_label = tk.Label(main, text="今日录入", font=(_F.MAIN, 13, "bold"),
                              fg=_C.FG, bg=_C.BG_VOID)
        form_label.pack(anchor=tk.W, pady=(0, 8))

        form_frame = tk.Frame(main, bg=_C.BG_SURFACE, padx=16, pady=16,
                              highlightbackground=_C.BORDER, highlightthickness=1)
        form_frame.pack(fill=tk.X, pady=(0, 20))

        # 输入框行
        fields = [
            ("weight", "⚖️ 体重 (kg)", "94.5"),
            ("bp_high", "🩸 收缩压 (mmHg)", "115"),
            ("bp_low", "🩸 舒张压 (mmHg)", "75"),
            ("heart_rate", "💓 心率 (BPM)", "72"),
        ]

        for i, (key, label, default) in enumerate(fields):
            row = tk.Frame(form_frame, bg=_C.BG_SURFACE)
            row.pack(fill=tk.X, pady=6)

            lbl = tk.Label(row, text=label, font=(_F.MAIN, 11),
                           fg=_C.FG_DIM, bg=_C.BG_SURFACE, width=16, anchor=tk.W)
            lbl.pack(side=tk.LEFT)

            entry = tk.Entry(row, font=(_F.MAIN, 12), bg=_C.BG_OVERLAY,
                             fg=_C.FG, insertbackground=_C.FG,
                             relief=tk.FLAT, bd=4,
                             highlightbackground=_C.BORDER, highlightthickness=1)
            entry.insert(0, default)
            entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))
            self.entries[key] = entry

        # 保存按钮
        btn_frame = tk.Frame(form_frame, bg=_C.BG_SURFACE)
        btn_frame.pack(fill=tk.X, pady=(12, 0))

        self.save_button = _make_button(btn_frame, "💾 保存今日指标", self._save_data,
                                       bg=_C.BLUE, fg="white",
                                       active_bg=_C.BLUE_BRIGHT, width=20)
        self.save_button.pack()

        # 趋势报表区域
        chart_label = tk.Label(main, text="趋势报表", font=(_F.MAIN, 13, "bold"),
                               fg=_C.FG, bg=_C.BG_VOID)
        chart_label.pack(anchor=tk.W, pady=(0, 8))

        chart_frame = tk.Frame(main, bg=_C.BG_SURFACE,
                               highlightbackground=_C.BORDER, highlightthickness=1)
        chart_frame.pack(fill=tk.BOTH, expand=True)

        # 图片标签
        self.report_label = tk.Label(chart_frame, text="", bg=_C.BG_SURFACE)
        self.report_label.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        self._load_report_image()

    def _prefill_today(self):
        """预填今日已有数据。"""
        today = str(date.today())
        data = load_health_data()
        if today in data:
            records = data[today]
            if records and isinstance(records[0], dict):
                rec = records[0]
                for key in self.entries:
                    val = rec.get(key)
                    if val is not None:
                        self.entries[key].delete(0, tk.END)
                        self.entries[key].insert(0, str(val))

    def _load_report_image(self):
        """加载报表图片。"""
        if os.path.exists(REPORT_IMG):
            try:
                img = Image.open(REPORT_IMG)
                img = img.resize((860, 430), Image.LANCZOS)
                self.report_image = ImageTk.PhotoImage(img)
                self.report_label.configure(image=self.report_image, text="")
            except Exception as e:
                logging.error(f"Failed to load report image: {e}")
                self._show_placeholder("图片加载失败")
        else:
            self._show_placeholder("暂无报表，点击「刷新报表」生成")

    def _show_placeholder(self, text):
        """显示占位文字。"""
        self.report_label.configure(image=None, text=text,
                                   font=(_F.MAIN, 14), fg=_C.FG_DIM)

    def _save_data(self):
        """保存今日健康数据。"""
        today = str(date.today())

        # 读取现有数据
        data = load_health_data()

        # 构建今日记录
        record = {}
        for key, entry in self.entries.items():
            val = entry.get().strip()
            if val:
                try:
                    record[key] = float(val)
                except ValueError:
                    logging.warning(f"Invalid value for {key}: {val}")

        if not record:
            self._show_temp_msg("请至少填写一项数据")
            return

        # 更新数据
        if today not in data:
            data[today] = []
        data[today].append(record)

        # 保存
        save_health_data(data)
        logging.info(f"Health data saved for {today}")

        # 触发图表生成
        _run_report_script()

        # 延迟刷新图片
        self.root.after(500, self._refresh_image)

        self._show_temp_msg("✅ 已保存，图表生成中...")

    def _refresh_image(self):
        """刷新报表图片。"""
        self._load_report_image()

    def _refresh_report(self):
        """手动刷新报表。"""
        _run_report_script()
        self.root.after(500, self._refresh_image)
        self._show_temp_msg("🔄 正在生成报表...")

    def _show_temp_msg(self, msg):
        """临时显示消息。"""
        orig = self.save_button.cget("text")
        self.save_button.configure(text=msg, state=tk.DISABLED)
        self.root.after(2000, lambda: (
            self.save_button.configure(text=orig, state=tk.NORMAL)
        ))

    def close(self):
        """关闭窗口。"""
        if self.root:
            self.root.destroy()
            self.root = None
