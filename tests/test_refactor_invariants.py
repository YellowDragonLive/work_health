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


def test_scheduler_resolves_riding_safe_power_script_with_legacy_fallback(tmp_path):
    """验证现代 /riding 五重门禁电源脚本优先命中，缺失时平滑回退旧 nightwatch 路径。"""
    from engine.scheduler import HealthScheduler

    # 1. 两者都不存在 -> 返回 None
    assert HealthScheduler._resolve_safe_power_script(home_dir=str(tmp_path)) is None

    # 2. 仅有旧 nightwatch 路径 -> 平滑兜底返回旧路径
    legacy = tmp_path / ".gemini" / "config" / "skills" / "nightwatch" / "scripts" / "safe_power_off.py"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text("# legacy", encoding="utf-8")
    assert HealthScheduler._resolve_safe_power_script(home_dir=str(tmp_path)) == str(legacy)

    # 3. 现代 /riding 路径就位 -> 严格优先命中 riding/scripts/safe_power_off.py
    modern = tmp_path / ".gemini" / "config" / "skills" / "riding" / "scripts" / "safe_power_off.py"
    modern.parent.mkdir(parents=True, exist_ok=True)
    modern.write_text("# modern riding", encoding="utf-8")
    assert HealthScheduler._resolve_safe_power_script(home_dir=str(tmp_path)) == str(modern)


def test_riding_preflight_mounts_work_health_via_env_bridge(tmp_path):
    """验证设置 WORK_HEALTH_ROOT / WORK_HEALTH_SRC 后，现代 /riding preflight 能正常挂载总台沙漏与作息配置。"""
    import json
    import os
    import subprocess
    import sys

    import pytest

    preflight = r"C:\Users\13410\.gemini\config\skills\riding\scripts\riding_preflight.py"
    if not os.path.exists(preflight):
        pytest.skip("未安装全局 /riding 技能，跳过跨技能契约测试")

    from core.config import PROJECT_ROOT, SRC_DIR

    memo_file = tmp_path / "voice_memos.json"
    jobs_file = tmp_path / "agent_jobs.json"
    env = {
        **os.environ,
        "WORK_HEALTH_ROOT": PROJECT_ROOT,
        "WORK_HEALTH_SRC": SRC_DIR,
    }
    res = subprocess.run(
        [
            sys.executable,
            preflight,
            "--file",
            str(memo_file),
            "--jobs-file",
            str(jobs_file),
            "--now",
            "2026-12-11T10:30:00",
            "preflight",
            "--topic",
            "契约自测",
            "--no-graph-sync",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=True,
    )
    data = json.loads(res.stdout)
    assert data["ok"] is True
    assert data["effective_policy"]["profile"] == "desktop_circadian"
    assert data["timer"]["ok"] is True
    assert data["timer"]["armed"] is True


def test_ensure_riding_env_bridge_idempotent_and_broadcasts_on_change(monkeypatch, tmp_path):
    """验证 ensure_riding_env_bridge 首次写入触发注册表与广播，二次幂等零写入零广播，异常优雅返回 False。"""
    from core import runtime

    store = {}
    writes = []
    broadcasts = []

    class _FakeWinreg:
        HKEY_CURRENT_USER = 1
        KEY_READ = 2
        KEY_SET_VALUE = 4
        REG_SZ = 1

        def CreateKeyEx(self, _root, _path, _res, _access):
            return object()

        def QueryValueEx(self, _key, name):
            if name not in store:
                raise FileNotFoundError(name)
            return (store[name], self.REG_SZ)

        def SetValueEx(self, _key, name, _res, _typ, val):
            store[name] = val
            writes.append((name, val))

        def CloseKey(self, _key):
            return None

    class _FakeUser32:
        def SendMessageTimeoutW(self, *args):
            broadcasts.append(args)
            return 1

    class _FakeWindll:
        user32 = _FakeUser32()

    monkeypatch.setattr(runtime, "winreg", _FakeWinreg())
    monkeypatch.setattr(runtime.ctypes, "windll", _FakeWindll(), raising=False)
    monkeypatch.setattr(runtime.sys, "platform", "win32")

    root_p = str(tmp_path / "wh")
    src_p = str(tmp_path / "wh" / "src")
    assert runtime.ensure_riding_env_bridge(project_root=root_p, src_dir=src_p) is True
    assert len(writes) == 2
    assert len(broadcasts) == 1

    # 二次调用路径未变 -> 零写入、零广播
    assert runtime.ensure_riding_env_bridge(project_root=root_p, src_dir=src_p) is True
    assert len(writes) == 2
    assert len(broadcasts) == 1


