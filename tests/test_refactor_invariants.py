"""重构核心不变量回归测试：ToastManager、AwayAndSuspendTracker、voice_scripts 真源与 10m 降压带练安全校验。"""

import tkinter as tk
from datetime import datetime, timedelta

from core.stretches import STRETCH_ROUTINES
from core.voice_scripts import (
    FREE_REST_DONE_VOICE_SCRIPT,
    free_rest_done_voice,
    sleep_bath_voice,
    sleep_bedtime_voice,
    sleep_calm_voice,
    sleep_dawn_guard_voice,
    sleep_wind_down_voice,
)
from engine.away_tracker import AwayAndSuspendTracker
from ui.toast_manager import (
    active_toast_keys,
    dismiss_all_toasts,
    dismiss_toast,
    get_active_toast,
    is_toast_current,
    register_toast,
    track_toast_job,
)


def test_toast_manager_lifecycle_and_dismiss_all():
    root = tk.Tk()
    root.withdraw()
    cleaned = []
    fired = []
    try:
        w1 = tk.Toplevel(root)
        w2 = tk.Toplevel(root)
        register_toast("pre_alert", w1, on_cleanup=lambda: cleaned.append("pre_alert"))
        register_toast("memo", w2, on_cleanup=lambda: cleaned.append("memo"))
        job = w1.after(5000, lambda: fired.append("should_not_fire"))
        track_toast_job("pre_alert", job)

        assert set(active_toast_keys()) == {"pre_alert", "memo"}
        assert get_active_toast("pre_alert") is w1
        assert is_toast_current("pre_alert", w1) is True

        # 同名覆盖自动销毁旧实例
        w1_new = tk.Toplevel(root)
        register_toast("pre_alert", w1_new)
        assert is_toast_current("pre_alert", w1) is False
        assert is_toast_current("pre_alert", w1_new) is True
        assert "pre_alert" in cleaned

        # 过期 expected_win 绝不误杀新浮窗
        dismiss_toast("pre_alert", expected_win=w1)
        assert get_active_toast("pre_alert") is w1_new

        # dismiss_all_toasts 一键清零全部槽位并触发清理回调
        dismiss_all_toasts()
        assert active_toast_keys() == []
        assert "memo" in cleaned
        assert fired == []
    finally:
        dismiss_all_toasts()
        root.destroy()


def test_away_tracker_suspend_ntp_filter_and_jitter_guard():
    tracker = AwayAndSuspendTracker()
    t0 = datetime(2026, 12, 10, 9, 10, 0)

    # 1. 基线 tick
    out0 = tracker.check_suspend(t0, 1.0, 1.0, locked=False, idle_sec=0.0, idle_reset_sec=900.0)
    assert out0.reset_reason is None and not out0.should_return

    # 2. NTP 校时跳变（raw_mono_gap=1.0 < 15s 且用户在操作）-> 绝不误判为休眠
    t_ntp = t0 + timedelta(minutes=20)
    out_ntp = tracker.check_suspend(t_ntp, 1.0, 1.0, locked=False, idle_sec=1.0, idle_reset_sec=900.0)
    assert out_ntp.reset_reason is None

    # 3. 真实休眠唤醒（wall_gap=1200s >= 900s 且刚摸鼠标 idle=0）-> 满血重置并清零离席态
    t_wake = t_ntp + timedelta(seconds=1200)
    out_wake = tracker.check_suspend(t_wake, 5.0, 1200.0, locked=False, idle_sec=0.0, idle_reset_sec=900.0)
    assert out_wake.reset_reason is not None
    assert out_wake.skip_work_tick is True
    assert out_wake.should_return is False
    assert tracker.away_accumulated_sec == 0.0

    # 4. 离席 100s 后出现 1s 鼠标微抖 -> 6s 观察期内只跳过工作扣减，满 6s 才清零
    out_away = tracker.check_away_or_return(1.0, locked=False, idle_sec=100.0, idle_reset_sec=900.0)
    assert out_away.should_return is True
    assert tracker.away_accumulated_sec >= 100.0

    for _ in range(5):
        out_ret = tracker.check_away_or_return(1.0, locked=False, idle_sec=0.5, idle_reset_sec=900.0)
        assert out_ret.skip_work_tick is True and not out_ret.should_return
    out_confirmed = tracker.check_away_or_return(1.0, locked=False, idle_sec=0.5, idle_reset_sec=900.0)
    assert not out_confirmed.skip_work_tick
    assert tracker.away_accumulated_sec == 0.0


def test_voice_scripts_and_10min_physiology_safety():
    # 1. voice_scripts 生成器产出非空文本且与默认零项一致
    assert free_rest_done_voice(0) == FREE_REST_DONE_VOICE_SCRIPT
    assert "3 项新交付物" in free_rest_done_voice(3)
    assert "20:30" in sleep_calm_voice("20:30")
    assert "21:00" in sleep_bath_voice("21:00")
    assert "21:30" in sleep_wind_down_voice("21:30", "22:00")
    assert "06:00" in sleep_dawn_guard_voice("06:00")
    assert "06:00" in sleep_bedtime_voice("06:00")

    # 2. 10 分钟等长降压动作生理安全校验：严禁出现憋气或单次超长连续静蹲 100 秒误导
    by_id = {r["id"]: r for r in STRETCH_ROUTINES}
    wall_sit = by_id["wall_sit_bp_relief"]
    for step in wall_sit["steps"][:2]:
        assert "30" in step["voice"] or "三十秒" in step["voice"]
        assert "100" not in step["voice"]
    assert "攒了一小时" not in by_id["thoracic_pump_relief"]["steps"][0]["voice"]
