"""语音守护管道、拉伸处方完备性与 UI 组件生命周期冒烟测试。"""

import tkinter as tk
from core.media import BgmPlayer, VoiceAnnouncer
from core.stretches import (
    BP_RELIEF_ROUTINE_IDS,
    STRETCH_ROUTINES,
    get_bp_relief_routine,
    get_routine_by_index,
)


def test_stretch_routines_have_three_voice_steps():
    assert len(STRETCH_ROUTINES) == 8
    assert len(BP_RELIEF_ROUTINE_IDS) == 4
    # 验证奇偶 1:1 交替：奇数下标全部为循证血管/迷走减压操，偶数下标为筋膜关节松解
    for idx in range(8):
        r = get_routine_by_index(idx)
        if idx % 2 == 1:
            assert r["id"] in BP_RELIEF_ROUTINE_IDS
        else:
            assert r["id"] not in BP_RELIEF_ROUTINE_IDS

    seen_bp = {get_bp_relief_routine(i)["id"] for i in range(4)}
    assert seen_bp == set(BP_RELIEF_ROUTINE_IDS)

    bilateral_count = 0
    for idx in range(8):
        routine = get_routine_by_index(idx)
        assert routine.get("intro_voice")
        steps = routine.get("steps", [])
        assert len(steps) == 3
        for s in steps:
            assert s.get("name") and s.get("detail") and s.get("voice")
            if s.get("is_bilateral"):
                assert s.get("mid_voice"), f"{s['name']} 缺少半程自动换边语音 mid_voice"
                bilateral_count += 1
    assert bilateral_count >= 8


def test_voice_announcer_worker_lifecycle():
    voice = VoiceAnnouncer(enabled=True, rate=0, volume=0)
    try:
        voice.speak("单元测试语音守护管道连通性。")
        voice.speak("测试慢语速沉重感扫描引导。", rate_override=-2)
        assert voice._proc is not None
        assert voice._proc.poll() is None
        voice.stop()
    finally:
        voice.shutdown()
        assert voice._proc is None


def test_ui_windows_instantiate_and_close_cleanly(tmp_path):
    from core.store import HabitRepository
    from ui.sleep_window import BedtimeFullscreenWindow, MorningCheckinDialog
    from ui.stretch_window import StretchSessionWindow
    from ui.week1_board import Week1Dashboard

    repo = HabitRepository(
        config_path=str(tmp_path / "cfg.json"),
        habit_path=str(tmp_path / "hab.json"),
    )
    voice = VoiceAnnouncer(enabled=False)
    bgm = BgmPlayer(enabled=False)

    root = tk.Tk()
    root.withdraw()
    try:
        # 1. 测试 7 日看板渲染
        board = Week1Dashboard(
            parent=root,
            repo=repo,
            voice=voice,
            on_trigger_stretch=lambda: None,
            on_trigger_bedtime=lambda: None,
        )
        board.show()
        root.update_idletasks()
        assert board.is_alive()
        board._on_close()

        # 2. 测试全屏语音拉伸窗与打卡回调
        finished = []
        s_win = StretchSessionWindow(
            parent=root,
            routine=get_routine_by_index(0),
            duration_sec=30,
            stretch_done=2,
            stretch_target=5,
            target_bedtime="22:00",
            voice=voice,
            bgm=bgm,
            on_finish=lambda ok, rid: finished.append((ok, rid)),
            on_snooze=lambda: None,
        )
        s_win.show()
        root.update_idletasks()
        s_win._finish_and_close(completed=True)
        assert finished == [(True, "hip_iliopsoas")]

        # 3. 测试 22:00 大象停车场锁屏回调、Shift+Enter 换行不误触锁屏与 dawn_guard 模式渲染
        saved_notes = []
        b_win = BedtimeFullscreenWindow(
            parent=root,
            mode="dawn_guard",
            target_bedtime="22:00",
            curfew_end="06:00",
            can_snooze=False,
            snooze_minutes=15,
            existing_note="测试Google Ultra",
            stretch_done=3,
            stretch_target=5,
            voice=voice,
            on_confirm_sleep=lambda note: (saved_notes.append(note), False)[1],
            on_snooze=lambda: None,
            on_curfew_dismiss=lambda: None,
        )
        b_win.show()
        root.update()
        # 模拟在多行文本框内按下 Shift+Return：必须只换行、绝不冒泡触发锁屏关闭窗口！
        b_win.entry_note.focus_force()
        b_win.entry_note.event_generate("<Shift-Return>")
        root.update()
        assert b_win._closed is False
        assert saved_notes == []
        # 纯 Return 则正常保存并触发锁屏
        b_win.entry_note.event_generate("<Return>")
        root.update()
        assert b_win._closed is True
        assert saved_notes == ["测试Google Ultra"]

        # 4. 测试带 AI 派单兑现与剪贴板一键复制的晨起睡眠确认卡片
        checked = []
        m_dlg = MorningCheckinDialog(
            parent=root,
            sleep_date="2026-12-02",
            elephant_note="第一项：跑回归单测\n第二项：整理报告",
            target_bedtime="22:00",
            on_submit=lambda d, t: checked.append((d, t)),
        )
        m_dlg.show()
        root.update_idletasks()
        m_dlg._copy_dispatch_note()
        assert root.clipboard_get() == "第一项：跑回归单测\n第二项：整理报告"
        m_dlg._choose("on_time")
        assert checked == [("2026-12-02", "on_time")]

        # 5. 测试 25 分钟自由活动结束浮窗与 ToastManager 统一销毁生命周期
        from ui.nap_window import show_free_rest_done_toast
        from ui.toast_manager import active_toast_keys, dismiss_all_toasts

        show_free_rest_done_toast(
            parent=root,
            work_minutes=15,
            free_rest_minutes=25,
            pending_count=1,
            top_titles=["[work_health] 验收台"],
            voice=voice,
            on_start_work=lambda: None,
            on_extend_free_rest=lambda: None,
        )
        root.update_idletasks()
        assert "free_rest" in active_toast_keys()
        dismiss_all_toasts()
        assert active_toast_keys() == []
    finally:
        import gc
        voice.shutdown()
        root.destroy()
        gc.collect()


def test_sleep_delta_ambient_audio_isolation_and_loop():
    bgm = BgmPlayer(enabled=True, volume=0.0, sleep_ambient_volume=0.0)
    try:
        assert bgm.sleep_ambient_path is not None
        assert bgm.sleep_ambient_path.endswith("delta_singing_bowl.mp3")
        # 严密确保日间拉伸音轨与晚间 Delta 颂钵音轨物理隔离
        assert bgm.bgm_path != bgm.sleep_ambient_path
        if bgm._ready:
            ok = bgm.play_sleep_ambient_loop(auto_stop_minutes=75, volume=0.0)
            assert ok is True
            assert bgm.is_sleep_ambient_playing() is True
            assert bgm._sleep_fade_timer is not None
            bgm.stop_sleep_ambient(fade_ms=200)
            assert bgm._sleep_fade_timer is None
            assert bgm._sleep_loop_active is False
    finally:
        bgm.stop()


def test_daytime_surprise_bag_no_repeat_shuffle(tmp_path):
    for i in range(4):
        (tmp_path / f"rpg_theme_{i}.mp3").write_bytes(b"")
    bgm = BgmPlayer(enabled=False, surprise_dir=str(tmp_path))
    pool = bgm._collect_daytime_tracks()
    assert len(pool) >= 4
    first_round = [bgm._draw_next_surprise_track_locked() for _ in range(len(pool))]
    # 完整一轮洗牌袋内绝无重复
    assert len(set(first_round)) == len(pool)
    # 新一轮首曲不与上一轮末曲撞车
    next_first = bgm._draw_next_surprise_track_locked()
    assert next_first != first_round[-1]


def test_stretch_window_hands_off_auto_complete_vs_typing_block():
    import pytest
    from ui.stretch_window import StretchSessionWindow

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"当前测试环境无可用 Tk 显示器: {exc}")
    root.withdraw()

    voice = VoiceAnnouncer(enabled=False)
    bgm = BgmPlayer(enabled=False)
    routine = get_routine_by_index(0)
    rid_expected = routine["id"]

    try:
        # 场景 1：全程离键鼠拉伸（elapsed>=5 后 11 次采样中仅穿插 1 次点换歌，脱手率 ~91%），倒计时归零自动 completed=True
        res_hands_off = []
        idle_seq = iter([10.0] * 5 + [0.0] + [12.0] * 10)
        win1 = StretchSessionWindow(
            parent=root,
            routine=routine,
            duration_sec=15,
            stretch_done=0,
            stretch_target=5,
            target_bedtime="22:00",
            voice=voice,
            bgm=bgm,
            on_finish=lambda ok, rid: res_hands_off.append((ok, rid)),
            on_snooze=lambda: None,
            idle_provider=lambda: next(idle_seq, 10.0),
        )
        win1.show()
        # 拦截 after 回调立即执行终点结算
        scheduled = []
        win1.win.after = lambda _ms, fn: scheduled.append(fn) or "job"
        for rem in range(14, -1, -1):
            win1.remaining_sec = rem
            win1._tick_countdown()
        assert win1._compute_hands_off_ratio() >= 0.70
        # 触发归零后的自动结算回调
        assert scheduled
        scheduled[-1]()
        assert res_hands_off == [(True, rid_expected)]

        # 场景 2：拉伸倒计时期间持续敲键盘/动鼠标（idle < 2s），归零不自动冒领勋章
        res_typing = []
        win2 = StretchSessionWindow(
            parent=root,
            routine=routine,
            duration_sec=15,
            stretch_done=0,
            stretch_target=5,
            target_bedtime="22:00",
            voice=voice,
            bgm=bgm,
            on_finish=lambda ok, rid: res_typing.append((ok, rid)),
            on_snooze=lambda: None,
            idle_provider=lambda: 0.2,
        )
        win2.show()
        scheduled2 = []
        win2.win.after = lambda _ms, fn: scheduled2.append(fn) or "job"
        for rem in range(14, -1, -1):
            win2.remaining_sec = rem
            win2._tick_countdown()
        assert win2._compute_hands_off_ratio() < 0.70
        assert scheduled2
        scheduled2[-1]()
        assert res_typing == [(False, rid_expected)]

        # 场景 3：右下角紧急重置控件（长按未满 3s 松手取消、满 3s 触发、配额为 0 彻底隐身）
        reset_hits = []
        win3 = StretchSessionWindow(
            parent=root,
            routine=routine,
            duration_sec=15,
            stretch_done=0,
            stretch_target=5,
            target_bedtime="22:00",
            voice=voice,
            bgm=bgm,
            on_finish=lambda ok, rid: None,
            on_snooze=lambda: None,
            on_emergency_reset=lambda rid: reset_hits.append(rid),
            emergency_resets_left=3,
            emergency_resets_max=3,
        )
        win3.show()
        assert win3._lbl_emergency_reset is not None
        win3.win.after = lambda _ms, _fn: "hold_job"
        # 按下但未满 3 秒就松手 -> 不触发
        win3._on_emergency_press()
        win3._hold_elapsed_ms = 1200
        win3._on_emergency_release()
        assert reset_hits == []
        assert not win3._closed
        # 按满 3.0 秒 -> 触发整轮紧急重置并关窗
        win3._on_emergency_press()
        win3._hold_elapsed_ms = 3000
        win3._tick_emergency_hold()
        assert reset_hits == [rid_expected]
        assert win3._closed

        # 配额用完 (left=0) -> 控件彻底隐身不创建
        win4 = StretchSessionWindow(
            parent=root,
            routine=routine,
            duration_sec=15,
            stretch_done=0,
            stretch_target=5,
            target_bedtime="22:00",
            voice=voice,
            bgm=bgm,
            on_finish=lambda ok, rid: None,
            on_snooze=lambda: None,
            on_emergency_reset=lambda rid: reset_hits.append(rid),
            emergency_resets_left=0,
            emergency_resets_max=3,
        )
        win4.show()
        assert win4._lbl_emergency_reset is None
        win4._cleanup_window()
    finally:
        voice.shutdown()
        bgm.stop()
        root.destroy()


def test_emergency_reset_daily_limit_and_scheduler_full_reset(tmp_path):
    from datetime import datetime
    from core.store import HabitRepository
    from engine.scheduler import HealthScheduler

    repo = HabitRepository(
        config_path=str(tmp_path / "cfg.json"),
        habit_path=str(tmp_path / "habit.json"),
    )
    cfg = repo.load_config()
    cfg["eeg"]["ctrl_port"] = 1
    repo.save_config(cfg)

    fixed_now = datetime(2026, 12, 6, 14, 0, 0)
    events = []
    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        idle_fn=lambda: 0.0,
        clock_fn=lambda: fixed_now,
        mono_fn=lambda: 1000.0,
    )

    for expected_left in (3, 2, 1):
        sched.work_remaining_sec = 0.0
        sched.trigger_stretch_now()
        assert events[-1][0] == "STRETCH_SESSION"
        assert events[-1][1]["emergency_resets_left"] == expected_left
        sched.on_stretch_emergency_reset(events[-1][1]["routine"]["id"])
        # 完整重置一整轮倒计时，而非 5 分钟 snooze
        assert sched.work_remaining_sec == float(sched.work_total_sec)
        assert sched.active_modal is None

    # 第 4 次弹窗时配额归零，按钮彻底隐身，且全天未点亮任何勋章
    sched.trigger_stretch_now()
    assert events[-1][1]["emergency_resets_left"] == 0
    rec = repo.get_day_record("2026-12-06")
    assert rec["stretch"]["completed_count"] == 0
    assert rec["stretch"]["emergency_resets_used"] == 3


def test_voice_announcer_cached_ojousama_playback_ducking_and_interrupt(tmp_path):
    """验证命中本地声纹缓存时零 SAPI5 启动、精准触发并释放 Audio Ducking，且支持 slow/std 回退与即时打断。"""
    import time
    import wave
    from core.media import voice_cache_key

    def _write_silent_wav(path, duration_sec: float = 0.25, sr: int = 22050):
        n_frames = int(sr * duration_sec)
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(b"\x00\x00" * n_frames)

    text_short = "测试温柔声纹缓存命中。"
    text_long = "测试温柔声纹缓存即时打断。"
    _write_silent_wav(tmp_path / f"{voice_cache_key(text_short, slow_mode=False)}.wav", 0.25)
    _write_silent_wav(tmp_path / f"{voice_cache_key(text_long, slow_mode=True)}.wav", 1.50)

    bgm = BgmPlayer(enabled=False, volume=0.20, duck_ratio=0.20)
    voice = VoiceAnnouncer(enabled=True, rate=0, volume=0, cache_dir=str(tmp_path))
    voice.set_speaking_callback(bgm.set_ducked)

    try:
        # 1. slow_mode=-2 请求 text_short 时可优雅回退至 std 缓存，且不拉起 SAPI5 子进程
        assert voice._resolve_cached_clip(text_short, target_rate=-2) is not None
        assert voice._resolve_cached_clip(text_long, target_rate=-2).endswith(
            f"{voice_cache_key(text_long, slow_mode=True)}.wav"
        )

        voice.speak(text_short, rate_override=-2)
        assert voice._proc is None
        assert bgm.is_ducked()

        # 等待 0.25s 静音样本播完后自动释放 Audio Ducking
        deadline = time.time() + 3.0
        while time.time() < deadline and bgm.is_ducked():
            time.sleep(0.04)
        assert not bgm.is_ducked()
        assert voice._proc is None

        # 2. 长样本播放中途调用 stop() 立即停播并释放闪避
        voice.speak(text_long, rate_override=-2)
        assert bgm.is_ducked()
        voice.stop()
        assert not bgm.is_ducked()
        assert voice._proc is None

        # 3. 通道音量隔离：VoiceAnnouncer(volume=0) 绝不能污染后续 MeditationBlindBoxPlayer 的通道增益
        import pygame
        from core.meditation_player import MeditationBlindBoxPlayer
        med_dir = tmp_path / "meds"
        med_dir.mkdir()
        _write_silent_wav(med_dir / "track_test.wav", 0.30)
        med = MeditationBlindBoxPlayer(
            meditations_dir=str(med_dir),
            sessions_file=str(tmp_path / "med_sessions.json"),
            enable_audio=True,
        )
        try:
            voice.speak(text_long, rate_override=-2)
            track = med.play_random(context="test", volume=0.85)
            assert track is not None
            assert med._channel is not None
            assert med._channel is not voice._clip_channel
            assert med._channel.get_volume() == 1.0
            med.stop(fade_ms=100)
        finally:
            med.stop(fade_ms=100)
            voice.stop()

        # 4. shutdown() 置位终态后，晚到的 speak() 不会重建子进程或重新锁死 ducking
        voice.shutdown()
        voice.speak(text_short)
        assert not bgm.is_ducked()
        assert voice._proc is None
    finally:
        voice.shutdown()
        bgm.stop()


def test_production_ojousama_voice_cache_covers_core_scripts():
    """验证生产环境核心播报语句均已预合成 ojousama 温柔声纹缓存（干净仓库无本地缓存时优雅跳过）。"""
    import os
    import pytest
    from core.voice_scripts import (
        FREE_REST_DONE_VOICE_SCRIPT,
        HEAVY_SCAN_VOICE_SCRIPT,
        NAP_PROMPT_VOICE_SCRIPT,
        NAP_START_VOICE_SCRIPT,
        NAP_WAKE_VOICE_SCRIPT,
        NIGHTWATCH_POWER_VOICE_SCRIPT,
        STRETCH_PRE_ALERT_VOICE_SCRIPT,
        XUNXIANG_MASTER_VOICE_SCRIPT,
    )
    from core.media import VOICE_CACHE_DIR, voice_cache_key
    from core.stretches import COOLING_FIREFIGHT_ROUTINE

    if not os.path.isdir(VOICE_CACHE_DIR) or not any(
        f.endswith(".mp3") for f in os.listdir(VOICE_CACHE_DIR)
    ):
        pytest.skip("本地未生成 ojousama 声纹缓存，跳过生产缓存覆盖率检查")

    voice = VoiceAnnouncer(enabled=False)
    for txt in (HEAVY_SCAN_VOICE_SCRIPT, NAP_START_VOICE_SCRIPT):
        resolved = voice._resolve_cached_clip(txt, -2)
        assert resolved is not None and resolved.endswith(
            f"{voice_cache_key(txt, slow_mode=True)}.mp3"
        ), f"缺少慢语速缓存: {txt[:20]}"

    for txt, rate in (
        (NAP_PROMPT_VOICE_SCRIPT, -1),
        (NAP_WAKE_VOICE_SCRIPT, -1),
        (NIGHTWATCH_POWER_VOICE_SCRIPT, -1),
        (XUNXIANG_MASTER_VOICE_SCRIPT, 0),
        (STRETCH_PRE_ALERT_VOICE_SCRIPT, 0),
        (FREE_REST_DONE_VOICE_SCRIPT, 0),
    ):
        assert voice._resolve_cached_clip(txt, rate) is not None, f"缺少声纹缓存: {txt[:20]}"

    for routine in list(STRETCH_ROUTINES) + [COOLING_FIREFIGHT_ROUTINE]:
        intro_step1 = f"{routine['intro_voice']} {routine['steps'][0]['voice']}"
        assert voice._resolve_cached_clip(intro_step1, 0) is not None, f"缺少拉伸开场缓存: {routine['id']}"
        for step in routine["steps"]:
            assert voice._resolve_cached_clip(step["voice"], 0) is not None
            if step.get("mid_voice"):
                assert voice._resolve_cached_clip(step["mid_voice"], 0) is not None
