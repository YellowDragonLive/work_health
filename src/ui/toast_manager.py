"""全局浮窗（Toast）生命周期统一注册表。

设计目的：
- 收拢散落在各 UI 模块的 `_active_*` 全局变量与重复销毁逻辑；
- 任一全屏模态窗（拉伸带练 / 黄金午休 / 22:00 睡前锁屏）或应用退出时，
  只需调用一次 `dismiss_all_toasts()` 即可无遗漏清理所有角落浮窗与挂起的 `after` 回调。
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional


@dataclass
class _ToastEntry:
    win: tk.Toplevel
    jobs: List[str] = field(default_factory=list)
    on_cleanup: Optional[Callable[[], None]] = None


_TOASTS: Dict[str, _ToastEntry] = {}


def register_toast(
    key: str,
    win: tk.Toplevel,
    on_cleanup: Optional[Callable[[], None]] = None,
) -> None:
    """注册命名浮窗；若同名浮窗仍在存活则先静默销毁旧实例。"""
    if key in _TOASTS:
        dismiss_toast(key)
    _TOASTS[key] = _ToastEntry(win=win, on_cleanup=on_cleanup)


def track_toast_job(key: str, job_id: Optional[str]) -> None:
    """将 Tk `after` 定时句柄绑定到命名浮窗，销毁时自动 `after_cancel`。"""
    if not job_id:
        return
    entry = _TOASTS.get(key)
    if entry is not None:
        entry.jobs.append(job_id)


def get_active_toast(key: str) -> Optional[tk.Toplevel]:
    """返回仍存活的命名浮窗句柄；若已被用户外部关闭则顺手清理陈旧槽位。"""
    entry = _TOASTS.get(key)
    if entry is None:
        return None
    try:
        if entry.win.winfo_exists():
            return entry.win
    except tk.TclError:
        pass
    _TOASTS.pop(key, None)
    return None


def is_toast_current(key: str, win: tk.Toplevel) -> bool:
    """判断传入的 `win` 是否仍是该槽位当前存活的浮窗（防过期 `after` 回调误杀新浮窗）。"""
    entry = _TOASTS.get(key)
    if entry is None or entry.win is not win:
        return False
    try:
        return bool(win.winfo_exists())
    except tk.TclError:
        return False


def dismiss_toast(key: str, expected_win: Optional[tk.Toplevel] = None) -> None:
    """安全销毁指定命名浮窗并取消其挂起的全部 `after` 句柄。"""
    entry = _TOASTS.get(key)
    if entry is None:
        return
    if expected_win is not None and entry.win is not expected_win:
        return
    _TOASTS.pop(key, None)

    for job in entry.jobs:
        try:
            if entry.win.winfo_exists():
                entry.win.after_cancel(job)
        except tk.TclError:
            pass
    entry.jobs.clear()

    if entry.on_cleanup is not None:
        try:
            entry.on_cleanup()
        except Exception:
            pass

    try:
        if entry.win.winfo_exists():
            entry.win.destroy()
    except tk.TclError:
        pass


def dismiss_all_toasts(exclude: Iterable[str] = ()) -> None:
    """一次性销毁全部已注册的角落浮窗（排除 `exclude` 中的 key）。"""
    excluded = set(exclude)
    for key in list(_TOASTS.keys()):
        if key not in excluded:
            dismiss_toast(key)


def active_toast_keys() -> List[str]:
    """返回当前仍存活的浮窗 key 列表（便于诊断与单测断言）。"""
    alive: List[str] = []
    for key in list(_TOASTS.keys()):
        if get_active_toast(key) is not None:
            alive.append(key)
    return alive
