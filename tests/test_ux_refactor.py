"""全流程 UI/UE 与声学混音重构回归测试套件。

覆盖：
1. 广播级 Audio Ducking（语音教练开口平滑压低 BGM，播毕/停止恢复原音量）
2. 午后黄金小憩护航（12:45~13:55 温柔邀请、推迟 15m、午休期间屏蔽久坐、结束后满血重置下午计时）
3. 拉伸前 30 秒非抢焦点预告胶囊触发边界（每轮仅发 1 次，推迟/结束后复位）
4. 午休窗 / 预告胶囊 / 夜间 Toast 关窗静音 / 看板动态节律条生命周期
"""

import os
import time
import tkinter as tk
from datetime import datetime, timedelta

import pytest

from core.eeg_bridge import EegSentinelListener
from core.media import BgmPlayer, VoiceAnnouncer
from core.store import HabitRepository
from engine.scheduler import HealthScheduler
from ui.nap_window import (
    NapSessionWindow,
    dismiss_active_nap_prompt,
    dismiss_active_pre_alert,
    show_nap_prompt_toast,
    show_stretch_pre_alert_toast,
)
from ui.week1_board import Week1Dashboard


def _make_isolated_repo(tmp_path) -> HabitRepository:
    repo = HabitRepository(
        config_path=os.path.join(tmp_path, "config.json"),
        habit_path=os.path.join(tmp_path, "habit_data.json"),
        health_path=os.path.join(tmp_path, "health_data.json"),
        journal_path=os.path.join(tmp_path, "journal_data.json"),
        life_game_path=os.path.join(tmp_path, "life_game.json"),
    )
    cfg = repo.load_config()
    cfg["eeg"]["ctrl_port"] = 1
    cfg["eeg"]["ws_port"] = 1
    cfg["eeg"]["udp_port"] = 1
    repo.save_config(cfg)
    return repo


def test_audio_ducking_on_voice_speak_and_release():
    bgm = BgmPlayer(enabled=False, volume=0.20, duck_ratio=0.20)
    voice = VoiceAnnouncer(enabled=True, rate=4, volume=0)
    voice.set_speaking_callback(bgm.set_ducked)

    try:
        assert not bgm.is_ducked()
        assert bgm._effective_target_volume_locked() == pytest.approx(0.20, abs=1e-4)

        voice.speak("测试闪避")
        # 开口瞬间已抢先压低至 20%
        assert bgm.is_ducked()
        assert bgm._effective_target_volume_locked() == pytest.approx(0.04, abs=1e-4)

        # 等待 TTS 自动播完并触发 STATE|IDLE 回调恢复音量
        deadline = time.time() + 6.0
        while time.time() < deadline and bgm.is_ducked():
            time.sleep(0.08)
        assert not bgm.is_ducked()
        assert bgm._effective_target_volume_locked() == pytest.approx(0.20, abs=1e-4)

        # 手动 stop() 也立即释放 ducking
        voice.speak("这是一段很长很长的语音提示用于验证手动停止立即恢复背景音乐")
        assert bgm.is_ducked()
        voice.stop()
        assert not bgm.is_ducked()

        # 实时音量微调在边界内安全生效
        v1 = bgm.adjust_daytime_volume(+0.05)
        assert v1 == pytest.approx(0.25, abs=1e-4)
        v2 = bgm.set_daytime_volume(2.0)
        assert v2 == pytest.approx(0.60, abs=1e-4)
    finally:
        voice.shutdown()
        bgm.stop()


def test_midday_nap_prompt_snooze_session_and_reset(tmp_path):
    repo = _make_isolated_repo(tmp_path)
    cur_dt = [datetime(2026, 12, 6, 12, 46, 0)]
    events = []

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: 0.0,
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )

    # 1. 12:46 落在午休窗 -> 派发一次 NAP_PROMPT（绝不重复刷屏）
    sched.tick(1.0)
    nap_prompts = [e for e in events if e[0] == "NAP_PROMPT"]
    assert len(nap_prompts) == 1
    assert nap_prompts[0][1]["duration_minutes"] == 20

    sched.tick(1.0)
    assert len([e for e in events if e[0] == "NAP_PROMPT"]) == 1

    # 2. 推迟 15 分钟 -> 10 分钟后不重弹，16 分钟后重弹
    sched.on_nap_snoozed()
    cur_dt[0] += timedelta(minutes=10)
    sched.tick(1.0)
    assert len([e for e in events if e[0] == "NAP_PROMPT"]) == 1

    cur_dt[0] += timedelta(minutes=6)
    sched.tick(1.0)
    assert len([e for e in events if e[0] == "NAP_PROMPT"]) == 2

    # 3. 进入午休模态 -> 期间久坐计时被冻结，不会弹出拉伸
    sched.work_remaining_sec = 5.0
    sched.trigger_nap_now()
    assert sched.active_modal == "NAP"
    assert events[-1][0] == "NAP_SESSION"

    sched.tick(10.0)
    assert [e for e in events if e[0] == "STRETCH_SESSION"] == []

    # 4. 午休自然完成 -> 记录今日已午休，且满血重置下午久坐计时
    sched.on_nap_finished(completed=True, actual_minutes=20)
    assert sched.active_modal is None
    assert sched.work_remaining_sec == float(sched.work_total_sec)
    rec = repo.get_day_record("2026-12-06")
    assert rec["nap"]["completed"] is True
    assert rec["nap"]["duration_minutes"] == 20

    # 5. 已午休后同窗口不再重复提醒
    cur_dt[0] += timedelta(minutes=5)
    sched.tick(1.0)
    assert len([e for e in events if e[0] == "NAP_PROMPT"]) == 2


def test_stretch_30s_pre_alert_triggers_once_before_fullscreen(tmp_path):
    repo = _make_isolated_repo(tmp_path)
    cur_dt = [datetime(2026, 12, 6, 10, 0, 0)]
    events = []

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: 0.0,
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )

    # 距离拉伸还剩 35 秒 -> 不预告
    sched.work_remaining_sec = 35.0
    sched.tick(1.0)
    assert [e for e in events if e[0] == "STRETCH_PRE_ALERT"] == []

    # 跨进 30 秒门槛 -> 精准派发 1 次 STRETCH_PRE_ALERT
    sched.tick(5.0)
    pre_alerts = [e for e in events if e[0] == "STRETCH_PRE_ALERT"]
    assert len(pre_alerts) == 1
    assert 25 <= pre_alerts[0][1]["seconds_left"] <= 30

    # 继续倒数到 15 秒 -> 不重复连发
    sched.tick(10.0)
    assert len([e for e in events if e[0] == "STRETCH_PRE_ALERT"]) == 1

    # 归零 -> 切入 STRETCH_SESSION 并重置预告标记
    sched.tick(25.0)
    assert events[-1][0] == "STRETCH_SESSION"
    assert sched._pre_alert_sent_for_cycle is False


@pytest.fixture(scope="module")
def shared_tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"当前测试环境无可用 Tk 显示器: {exc}")
    root.withdraw()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


def test_nap_and_pre_alert_ui_lifecycle(tmp_path, shared_tk_root):
    root = shared_tk_root
    repo = _make_isolated_repo(tmp_path)
    voice = VoiceAnnouncer(enabled=False)
    bgm = BgmPlayer(enabled=False)

    try:
        # 1. 30s 预告胶囊创建与安全销毁
        show_stretch_pre_alert_toast(
            parent=root,
            seconds_left=25,
            routine_title="松解流 A",
            snooze_minutes=5,
            on_start_now=lambda: None,
            on_snooze=lambda: None,
        )
        root.update()
        dismiss_active_pre_alert()

        # 2. 午休邀请卡创建与销毁
        show_nap_prompt_toast(
            parent=root,
            start_time="12:45",
            window_end="13:55",
            duration_minutes=20,
            snooze_minutes=15,
            voice=voice,
            on_start_nap=lambda: None,
            on_snooze_nap=lambda: None,
            on_skip_nap=lambda: None,
        )
        root.update()
        dismiss_active_nap_prompt()

        # 3. 午休全屏窗倒计时归零自动完成
        nap_done = []
        nap_win = NapSessionWindow(
            parent=root,
            duration_sec=60,
            target_bedtime="22:00",
            voice=voice,
            bgm=bgm,
            on_finish=lambda ok, mins: nap_done.append((ok, mins)),
        )
        nap_win.show()
        root.update()
        scheduled = []
        nap_win.win.after = lambda _ms, fn: scheduled.append(fn) or "job"
        nap_win.remaining_sec = 0
        nap_win._tick()
        assert scheduled
        scheduled[-1]()
        assert nap_done == [(True, 1)]

        # 4. 重构后的全天节律指挥舱看板正常渲染与关闭
        board = Week1Dashboard(
            parent=root,
            repo=repo,
            voice=voice,
            on_trigger_stretch=lambda: None,
            on_trigger_bedtime=lambda: None,
            on_trigger_nap=lambda: None,
            get_status_snapshot=lambda: {
                "manual_paused": False,
                "work_remaining_sec": 1200,
                "nap_completed": False,
                "emergency_resets_used": 1,
            },
        )
        board.show()
        root.update()
        board._on_close()
    finally:
        dismiss_active_pre_alert()
        dismiss_active_nap_prompt()
        voice.shutdown()
        bgm.stop()


def test_audio_ducking_rapid_interrupt_and_stop_then_speak():
    """验证 stop() 后立刻 speak() 与连续打断播报后，最终 ducking 状态严格一致（不误杀看门狗、不永久锁死）。"""
    bgm = BgmPlayer(enabled=False, volume=0.20, duck_ratio=0.20)
    voice = VoiceAnnouncer(enabled=True, rate=5, volume=0)
    voice.set_speaking_callback(bgm.set_ducked)

    try:
        voice.speak("第一句会被迅速打断的长语音内容用于测试并发队列")
        voice.stop()
        assert not bgm.is_ducked()
        # stop() 紧跟 speak()：旧 STOP 绝不能误杀新 seq 的 ducking 与看门狗
        voice.speak("第二句短语")
        assert bgm.is_ducked()
        assert voice._watchdog_timer is not None
        # 再快速打断一次
        voice.speak("终句")
        assert bgm.is_ducked()

        deadline = time.time() + 6.0
        while time.time() < deadline and bgm.is_ducked():
            time.sleep(0.08)
        assert not bgm.is_ducked()

        # 验证 BgmPlayer 代数令牌防旧定时淡出误停新音轨
        bgm._sleep_loop_active = True
        bgm._sleep_gen = 5
        bgm.stop_sleep_ambient(fade_ms=200, expected_gen=4)
        assert bgm._sleep_loop_active is True
        bgm.stop_sleep_ambient(fade_ms=200, expected_gen=5)
        assert bgm._sleep_loop_active is False
    finally:
        voice.shutdown()
        bgm.stop()


def test_pre_alert_snooze_preserves_other_modals_and_invalidates_stale_epoch(tmp_path):
    """验证预告胶囊推迟绝不击穿 BEDTIME/NAP 互斥锁，且能作废 200ms 队列竞态中的过期 STRETCH_SESSION。"""
    repo = _make_isolated_repo(tmp_path)
    cur_dt = [datetime(2026, 12, 6, 10, 0, 0)]
    events = []

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: 0.0,
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )

    # 1. 处于 NAP 模态时点滞后预告胶囊的推迟 -> 不清空 active_modal
    sched.trigger_nap_now()
    assert sched.active_modal == "NAP"
    sched.on_stretch_pre_alert_snoozed()
    assert sched.active_modal == "NAP"
    sched.on_nap_finished(completed=True, actual_minutes=20)
    assert sched.active_modal is None

    # 2. 模拟 200ms 队列竞态：STRETCH_SESSION 刚入队但尚未被主线程 show，用户点了预告胶囊推迟
    sched.trigger_stretch_now()
    stale_epoch = events[-1][1]["modal_epoch"]
    assert sched.is_modal_epoch_current("STRETCH", stale_epoch) is True
    sched.on_stretch_pre_alert_snoozed()
    assert sched.active_modal is None
    assert sched.is_modal_epoch_current("STRETCH", stale_epoch) is False


def test_stretch_esc_during_auto_settle_grace_keeps_medal(shared_tk_root):
    """验证倒计时归零已判定完成后的 2.2s 缓冲期内按 Esc 绝不误判为推迟吞掉勋章。"""
    from core.stretches import get_routine_by_index
    from ui.stretch_window import StretchSessionWindow

    root = shared_tk_root
    voice = VoiceAnnouncer(enabled=False)
    bgm = BgmPlayer(enabled=False)
    routine = get_routine_by_index(0)
    finishes = []
    snoozes = []

    try:
        win = StretchSessionWindow(
            parent=root,
            routine=routine,
            duration_sec=15,
            stretch_done=0,
            stretch_target=5,
            target_bedtime="22:00",
            voice=voice,
            bgm=bgm,
            on_finish=lambda ok, rid: finishes.append((ok, rid)),
            on_snooze=lambda: snoozes.append(True),
            idle_provider=lambda: 15.0,
        )
        win.show()
        win.win.after = lambda _ms, _fn: "job"
        for rem in range(14, -1, -1):
            win.remaining_sec = rem
            win._tick_countdown()
        assert win._settled_result is True
        # 缓冲期内用户顺手按 Esc -> 必须按 completed=True 收窗，严禁触发 snooze
        win._close_with_snooze()
        assert finishes == [(True, routine["id"])]
        assert snoozes == []
    finally:
        voice.shutdown()
        bgm.stop()


def test_malformed_legacy_nap_null_and_none_schema_version(tmp_path):
    """验证历史 habit_data 含 nap:null 或 config 含 schema_version:None 时平稳自愈不崩溃。"""
    import json
    from core.config import deep_merge_config

    merged = deep_merge_config({"schema_version": None, "sleep": {"target_bedtime": "22:00"}})
    assert merged["schema_version"] == 9
    assert merged["nap"]["duration_minutes"] == 20

    # 验证白名单清洗 v2 历史残渣字段，同时保留合法自定义值
    cleaned = deep_merge_config(
        {
            "schema_version": 9,
            "pomodoro": {"default": {"work_duration": 25}},
            "music_path": "old.mp3",
            "audio": {"volume": 0.3, "reminder_rest_path": "legacy.wav"},
        }
    )
    assert "pomodoro" not in cleaned
    assert "music_path" not in cleaned
    assert "reminder_rest_path" not in cleaned["audio"]
    assert cleaned["audio"]["volume"] == 0.3

    repo = _make_isolated_repo(tmp_path)
    with open(repo.habit_store.filepath, "w", encoding="utf-8") as f:
        json.dump(
            {
                "schema_version": 1,
                "days": {
                    "2026-12-06": {
                        "sleep": {"target_bedtime": "22:00"},
                        "stretch": {"completed_count": 2},
                        "nap": None,
                    }
                },
            },
            f,
        )
    rec = repo.get_day_record("2026-12-06")
    assert isinstance(rec["nap"], dict)
    assert rec["nap"]["completed"] is False
    summary = repo.get_recent_summary(days_count=3, now=datetime(2026, 12, 6, 13, 0, 0))
    assert summary["history"][-1]["nap_completed"] is False


def test_away_reset_after_pc_sleep_resume_and_mouse_micro_jitter(tmp_path):
    """回归验证：1) 电脑休眠/现代待机 40 分钟后摸鼠标唤醒必重算满血 35m；2) 离席中途鼠标微抖不清空离席累计。"""
    repo = _make_isolated_repo(tmp_path)
    cur_dt = [datetime(2026, 12, 6, 14, 30, 0)]
    idle_val = [0.0]
    events = []

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: idle_val[0],
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )

    total = sched.work_total_sec  # 2100s (35m)
    # 1. 工作 30 分钟，还剩 5 分钟
    sched.tick(1800.0)
    assert int(sched.work_remaining_sec) == total - 1800

    # 模拟电脑休眠/Modern Standby 40 分钟后，用户一晃鼠标唤醒：idle=0.1, locked=False, run_forever 截断 dt_sec=5.0
    cur_dt[0] += timedelta(minutes=40)
    idle_val[0] = 0.1
    sched.tick(5.0, raw_mono_gap=2400.0)
    assert int(sched.work_remaining_sec) == total
    assert events == []

    # 2. 再次工作 30 分钟，还剩 5 分钟
    cur_dt[0] += timedelta(seconds=1)
    sched.tick(1800.0)
    assert int(sched.work_remaining_sec) == total - 1800

    # 离开电脑 12 分钟（720s < 900s），期间鼠标光头偶发微抖 2 秒，随后继续离开 5 分钟（总计 17 分钟 >= 15 分钟）
    idle_val[0] = 720.0
    sched.tick(5.0)
    assert int(sched.work_remaining_sec) == total - 1800

    # 偶发微抖 2 秒（< 6s 复工确认门限），不应抹掉前 12 分钟的离席累计，且不误扣工作倒计时
    idle_val[0] = 0.0
    sched.tick(2.0)
    assert sched._away_accumulated_sec >= 720.0
    assert int(sched.work_remaining_sec) == total - 1800

    # 离散微抖间歇爬升期（idle=10s）清零 _active_return_sec 且绝不阻断 22:00 睡前拦截
    idle_val[0] = 10.0
    sched.tick(1.0)
    assert sched._active_return_sec == 0.0
    assert int(sched.work_remaining_sec) == total - 1800

    # 继续离开 5 分钟（300s），累计 1020s >= 900s -> 满血重置 35 分钟！
    idle_val[0] = 300.0
    sched.tick(5.0)
    assert int(sched.work_remaining_sec) == total


def test_away_edge_cases_short_sleep_no_double_count_and_modal_isolation(tmp_path):
    """回归验证：1) 10m 短休眠无人唤醒不双重计为 20m 误重置；2) 爬升期不阻断 22:00 拦截；3) 模态结束清理离席残留。"""
    repo = _make_isolated_repo(tmp_path)
    cur_dt = [datetime(2026, 12, 6, 14, 30, 0)]
    idle_val = [0.0]
    locked_val = [False]
    events = []

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: idle_val[0],
        locked_fn=lambda: locked_val[0],
        eeg_listener=EegSentinelListener(enabled=False),
    )

    total = sched.work_total_sec
    sched.tick(1200.0)
    assert int(sched.work_remaining_sec) == total - 1200

    # 1. 短休眠 10 分钟（600s < 900s）后无人唤醒（idle=600s）：绝不能 600+600=1200 双重累加误重置！
    cur_dt[0] += timedelta(minutes=10)
    idle_val[0] = 600.0
    sched.tick(5.0, raw_mono_gap=600.0)
    assert sched._away_accumulated_sec == 600.0
    assert int(sched.work_remaining_sec) == total - 1200

    # 2. 模态结束/推迟必须清空离席累计，且全屏 Esc 短暂放行精准为 60s（不复弹 30s 预告胶囊）
    sched.trigger_stretch_now()
    sched.on_stretch_snoozed()
    assert sched._away_accumulated_sec == 0.0
    assert int(sched.work_remaining_sec) == 60
    assert sched._pre_alert_sent_for_cycle is True

    # 3. 离席后微抖爬升期（idle=10s）若恰巧进入 22:01 睡前红线，绝不阻断 SLEEP_BEDTIME 拦截
    idle_val[0] = 120.0
    sched.tick(1.0)
    assert sched._away_accumulated_sec >= 120.0
    cur_dt[0] = datetime(2026, 12, 6, 22, 1, 0)
    idle_val[0] = 10.0
    sched.tick(1.0, raw_mono_gap=1.0)
    assert any(et == "SLEEP_BEDTIME" for et, _ in events)
