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

    def run():
        try:
            # 使用 work_health 环境的 Python
            python_exe = r"C:\Users\13410\.conda\envs\work_health\python.exe"
            if not os.path.exists(python_exe):
                python_exe = sys.executable  # 回退到当前 Python

            subprocess.Popen(
                [python_exe, script_path],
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
        self.root.geometry("900x700")
        self.root.minsize(900, 500)
        self.root.configure(bg=_C.BG_SURFACE)

        # 居中
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - 900) // 2
        y = (sh - 700) // 2
        self.root.geometry(f"900x700+{x}+{y}")

        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self._build_ui()

        # 预填今日数据
        self._prefill_today()

        self.root.lift()
        self.root.focus_force()

    def _build_ui(self):
        """构建 UI（支持滚动）。"""
        # 创建 Canvas + Scrollbar 实现滚动
        canvas = tk.Canvas(self.root, bg=_C.BG_BASE, highlightthickness=0)
        scrollbar = tk.Scrollbar(self.root, orient=tk.VERTICAL, command=canvas.yview)
        scrollable_frame = tk.Frame(canvas, bg=_C.BG_BASE)

        scrollable_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )

        canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        # 鼠标滚轮支持
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 保存滚动相关引用，窗口关闭时解绑
        self._canvas = canvas
        self._scroll_frame = scrollable_frame

        # 标题行
        header = tk.Frame(scrollable_frame, bg=_C.BG_BASE)
        header.pack(fill=tk.X, padx=20, pady=(20, 16))

        title = tk.Label(header, text="📊 健康管理", font=_F.H2,
                         fg=_C.FG, bg=_C.BG_BASE)
        title.pack(side=tk.LEFT)

        refresh_btn = _make_button(header, "🔄 刷新报表", self._refresh_report,
                                  bg=_C.BG_SURFACE, hover_bg=_C.BG_HOVER, fg=_C.FG,
                                  width=12)
        refresh_btn.pack(side=tk.RIGHT)

        create_glow_line(scrollable_frame, color=_C.BORDER_LIGHT, height=1).pack(fill=tk.X, padx=20, pady=(0, 16))

        # 今日录入区域
        form_label = tk.Label(scrollable_frame, text="今日录入", font=_F.H3,
                              fg=_C.FG, bg=_C.BG_BASE)
        form_label.pack(anchor=tk.W, padx=20, pady=(0, 8))

        form_frame = tk.Frame(scrollable_frame, bg=_C.BG_OVERLAY, padx=16, pady=16,
                              highlightbackground=_C.BORDER_LIGHT, highlightthickness=1)
        form_frame.pack(fill=tk.X, padx=20, pady=(0, 20))

        # 输入框行
        fields = [
            ("weight", "⚖️ 体重 (kg)", "94.5"),
            ("bp_high", "🩸 收缩压 (mmHg)", "115"),
            ("bp_low", "🩸 舒张压 (mmHg)", "75"),
            ("heart_rate", "💓 心率 (BPM)", "72"),
        ]

        for i, (key, label, default) in enumerate(fields):
            row = tk.Frame(form_frame, bg=_C.BG_OVERLAY)
            row.pack(fill=tk.X, pady=6)

            lbl = tk.Label(row, text=label, font=_F.BODY,
                           fg=_C.FG_DIM, bg=_C.BG_OVERLAY, width=16, anchor=tk.W)
            lbl.pack(side=tk.LEFT)

            entry = tk.Entry(row, font=_F.BODY_LG, bg=_C.BG_SURFACE,
                             fg=_C.FG, insertbackground=_C.FG,
                             relief=tk.FLAT, bd=4,
                             highlightbackground=_C.BORDER_LIGHT, highlightthickness=1)
            entry.insert(0, default)
            entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))
            self.entries[key] = entry

        # 保存按钮
        btn_frame = tk.Frame(form_frame, bg=_C.BG_OVERLAY)
        btn_frame.pack(fill=tk.X, pady=(12, 0))

        self.save_button = _make_button(btn_frame, "💾 保存今日指标", self._save_data,
                                       bg=_C.BLUE, hover_bg=_C.BLUE_BRIGHT, fg="white",
                                       width=20)
        self.save_button.pack()

        # 趋势报表区域
        chart_label = tk.Label(scrollable_frame, text="趋势报表", font=_F.H3,
                               fg=_C.FG, bg=_C.BG_BASE)
        chart_label.pack(anchor=tk.W, padx=20, pady=(0, 8))

        chart_frame = tk.Frame(scrollable_frame, bg=_C.BG_OVERLAY,
                               highlightbackground=_C.BORDER_LIGHT, highlightthickness=1)
        chart_frame.pack(fill=tk.X, padx=20, pady=(0, 20))

        # 图片标签
        self.report_label = tk.Label(chart_frame, text="", bg=_C.BG_OVERLAY)
        self.report_label.pack(fill=tk.X, padx=8, pady=8)

        # 延迟加载图片，确保窗口初始化完成
        self.root.after(100, self._load_report_image)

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
                # 确保窗口准备好
                self.root.update_idletasks()

                img = Image.open(REPORT_IMG)
                # 3子图布局: 800x900, 显示为更宽的比例
                display_w = 860
                display_h = int(900 * (display_w / 800))
                img = img.resize((display_w, display_h), Image.LANCZOS)

                # 指定 master 为 Toplevel 的 tk 解释器
                self.report_image = ImageTk.PhotoImage(img, master=self.root)
                self.report_label.configure(image=self.report_image, text="")
            except Exception as e:
                logging.error(f"Failed to load report image: {e}", exc_info=True)
                self._show_placeholder("图片加载失败")
        else:
            self._show_placeholder("暂无报表，点击「刷新报表」生成")

    def _show_placeholder(self, text):
        """显示占位文字。"""
        self.report_label.configure(image=None, text=text,
                                   font=_F.BODY_LG, fg=_C.FG_DIM)

    def _save_data(self):
        """保存今日健康数据。"""
        from datetime import datetime
        today = str(date.today())

        # 读取现有数据
        data = load_health_data()

        # 构建今日记录，包含时间戳
        record = {'timestamp': datetime.now().isoformat()}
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
        # 清除旧引用，强制 Tkinter 重新加载图片
        self.report_image = None
        # 强制窗口更新
        self.root.update_idletasks()
        self._load_report_image()
        self.root.update_idletasks()

    def _refresh_report(self):
        """手动刷新报表。"""
        _run_report_script()
        self.root.after(1000, self._refresh_image)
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
            # 解绑鼠标滚轮事件
            try:
                self._canvas.unbind_all("<MouseWheel>")
            except Exception:
                pass
            self.root.destroy()
            self.root = None
