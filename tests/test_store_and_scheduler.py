"""针对 core.store 与 engine.scheduler 的核心单元与边界测试套件（v4 驯象整觉时间轴）。"""

import os
from datetime import datetime, time as dt_time

from core.config import deep_merge_config
from core.eeg_bridge import EegSentinelListener
from core.store import HabitRepository, get_logical_date_str
from engine.scheduler import HealthScheduler, is_time_in_window


def _make_repo(tmp_path) -> HabitRepository:
    return HabitRepository(
        config_path=os.path.join(tmp_path, "config.json"),
        habit_path=os.path.join(tmp_path, "habit_data.json"),
    )


def test_default_config_calibrated_schedule(tmp_path):
    repo = _make_repo(tmp_path)
    cfg = repo.load_config()
    assert cfg["schema_version"] == 12
    assert "current_week" not in cfg
    assert cfg["nap"]["enabled"] is True
    assert cfg["nap"]["start_time"] == "12:45"
    assert cfg["nap"]["duration_minutes"] == 20
    assert cfg["stretch"]["work_start_time"] == "09:00"
    assert cfg["stretch"]["work_minutes"] == 15
    assert cfg["stretch"]["stretch_seconds"] == 600
    assert cfg["stretch"]["free_rest_minutes"] == 25
    assert cfg["stretch"]["pre_alert_seconds"] == 60
    assert cfg["stretch"]["snooze_minutes"] == 2
    assert "bp_morning_time" not in cfg["stretch"]
    assert cfg["stretch"]["bp_relief_time"] == "16:45"
    assert "ai_prep_time" not in cfg["sleep"]
    assert "review_reminder_time" not in cfg["sleep"]
    assert cfg["sleep"]["calm_time"] == "20:30"
    assert cfg["sleep"]["bath_time"] == "21:00"
    assert cfg["sleep"]["wind_down_time"] == "21:30"
    assert cfg["sleep"]["scan_time"] == "21:50"
    assert cfg["sleep"]["target_bedtime"] == "22:00"
    assert cfg["sleep"]["dawn_guard_start"] == "03:00"
    assert cfg["sleep"]["curfew_end"] == "06:00"
    assert cfg["sleep"]["auto_lock_screen"] is True
    assert cfg["eeg"]["enabled"] is True
    assert cfg["eeg"]["ctrl_port"] == 9198
    assert cfg["eeg"]["max_flow_defer_seconds"] == 900


def test_v3_config_migrates_to_v4_sleep_schedule():
    old_v3 = {
        "schema_version": 3,
        "current_week": 1,
        "sleep": {
            "ai_prep_time": "19:30",
            "wind_down_time": "21:00",
            "target_bedtime": "21:30",
            "curfew_end": "04:30",
        },
    }
    merged = deep_merge_config(old_v3)
    assert merged["schema_version"] == 12
    assert "current_week" not in merged
    assert "ai_prep_time" not in merged["sleep"]
    assert merged["sleep"]["calm_time"] == "20:30"
    assert merged["sleep"]["bath_time"] == "21:00"
    assert merged["sleep"]["scan_time"] == "21:50"
    assert merged["sleep"]["target_bedtime"] == "22:00"
    assert merged["sleep"]["curfew_end"] == "06:00"


def test_v10_config_and_legacy_habit_upgrade_to_v11_cleanly(tmp_path):
    """回归固化：真实 v10 配置（含退役键与用户自定义音量）无损升至 v11，历史 habit_data 字段完好兼容。"""
    import json

    cfg_path = tmp_path / "config.json"
    hab_path = tmp_path / "habit_data.json"
    cfg_path.write_text(
        json.dumps(
            {
                "schema_version": 10,
                "current_week": 1,
                "sleep": {
                    "review_reminder_time": "09:30",
                    "ai_prep_time": "19:30",
                    "target_bedtime": "22:00",
                },
                "stretch": {"bp_morning_time": "11:15", "bp_relief_time": "16:45"},
                "audio": {"volume": 0.3, "reminder_bgm_path": "old.mp3"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    hab_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "days": {
                    "2026-12-08": {
                        "sleep": {"review_notified": True, "ai_prep_notified": True, "achieved": True},
                        "stretch": {"bp_morning_notified": True, "completed_count": 5, "target_count": 5},
                        "metrics": {"bp_low": 86},
                        "focus_votes": ["high"],
                    }
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    repo = HabitRepository(config_path=str(cfg_path), habit_path=str(hab_path))
    cfg = repo.load_config()
    assert cfg["schema_version"] == 12
    assert cfg["audio"]["volume"] == 0.3
    assert "current_week" not in cfg
    assert "ai_prep_time" not in cfg["sleep"]
    assert "review_reminder_time" not in cfg["sleep"]
    assert "bp_morning_time" not in cfg["stretch"]
    assert "reminder_bgm_path" not in cfg["audio"]

    rec = repo.get_day_record("2026-12-08", cfg)
    assert rec["metrics"] == {"bp_low": 86}
    assert rec["focus_votes"] == ["high"]
    summary = repo.get_recent_summary(days_count=3, now=datetime(2026, 12, 9, 10, 0))
    assert summary["dual_achieved_days"] == 1


def test_logical_date_0600_boundary():
    # 凌晨 04:50 早醒摸屏依然归属昨夜 (12-02)，绝不误算入新一天
    dawn_wake = datetime(2026, 12, 3, 4, 50, 0)
    assert get_logical_date_str(dawn_wake, "06:00") == "2026-12-02"

    # 清晨 06:15 解禁后归属今日 (12-03)
    morning_ok = datetime(2026, 12, 3, 6, 15, 0)
    assert get_logical_date_str(morning_ok, "06:00") == "2026-12-03"


def test_is_time_in_window_cross_midnight():
    start = dt_time(22, 30)
    end = dt_time(6, 0)
    assert is_time_in_window(dt_time(23, 15), start, end) is True
    assert is_time_in_window(dt_time(4, 49), start, end) is True
    assert is_time_in_window(dt_time(6, 0), start, end) is False
    assert is_time_in_window(dt_time(15, 0), start, end) is False


def test_honest_stretch_and_elephant_note_persistence(tmp_path):
    repo = _make_repo(tmp_path)
    d1_bed = datetime(2026, 12, 1, 21, 58, 0)
    repo.record_bedtime_lock(elephant_note="明早试 Google Ultra 深度研究", now=d1_bed)
    repo.record_morning_sleep_checkin("2026-12-01", "on_time")

    d2_bed = datetime(2026, 12, 2, 22, 8, 0)  # 在 10 分钟宽限期内
    repo.record_bedtime_lock(elephant_note="阅读架构笔记", now=d2_bed)
    repo.record_morning_sleep_checkin("2026-12-02", "on_time")

    now_day3 = datetime(2026, 12, 3, 10, 0, 0)
    repo.record_stretch(completed=True, routine_id="hip_iliopsoas", now=now_day3)
    repo.record_stretch(completed=False, routine_id="thoracic_neck", now=now_day3)

    day1_rec = repo.get_day_record("2026-12-01")
    assert day1_rec["sleep"]["elephant_note"] == "明早试 Google Ultra 深度研究"

    summary = repo.get_recent_summary(days_count=7, now=now_day3)
    assert summary["sleep_streak"] == 2
    assert summary["history"][-1]["stretch_done"] == 1


def test_scheduler_daytime_stretch_and_hiking_away_reset(tmp_path):
    repo = _make_repo(tmp_path)
    events = []
    cur_dt = [datetime(2026, 12, 3, 9, 0, 0)]
    idle_val = [0.0]

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        test_mode=False,
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: idle_val[0],
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )

    total = sched.work_total_sec
    sched.tick(400)
    assert int(sched.work_remaining_sec) == total - 400

    # 外出运动离开电脑 20 分钟自动满血重置计时
    idle_val[0] = 1200.0
    sched.tick(5)
    assert int(sched.work_remaining_sec) == total

    idle_val[0] = 0.0
    sched.tick(total + 1)
    assert len(events) == 1
    assert events[0][0] == "STRETCH_SESSION"


def test_scheduler_four_stage_sleep_dawn_guard_and_elephant_redemption(tmp_path):
    repo = _make_repo(tmp_path)
    events = []
    cur_dt = [datetime(2026, 12, 3, 20, 35, 0)]

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        test_mode=False,
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: 0.0,
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )

    # 1. 20:35 触发茶氨酸+备爬山包提醒 (SLEEP_CALM)
    sched.tick(1.0)
    assert events[-1][0] == "SLEEP_CALM"

    # 1.5 21:05 触发脱屏去泡脚/洗浴提醒 (SLEEP_BATH)
    cur_dt[0] = datetime(2026, 12, 3, 21, 5, 0)
    sched.tick(1.0)
    assert events[-1][0] == "SLEEP_BATH"

    # 2. 21:32 触发甘氨酸镁+翻纸质书提醒 (SLEEP_WIND_DOWN)
    cur_dt[0] = datetime(2026, 12, 3, 21, 32, 0)
    sched.tick(1.0)
    assert events[-1][0] == "SLEEP_WIND_DOWN"

    # 2.5 21:52 触发关灯「沉重感扫描」慢语速引导 (SLEEP_SCAN)
    cur_dt[0] = datetime(2026, 12, 3, 21, 52, 0)
    sched.tick(1.0)
    assert events[-1][0] == "SLEEP_SCAN"
    assert events[-1][1]["scan_time"] == "21:50"

    # 3. 22:01 触发天然困意冲浪锁屏窗 (mode=bedtime)
    cur_dt[0] = datetime(2026, 12, 3, 22, 1, 0)
    sched.tick(1.0)
    assert events[-1][0] == "SLEEP_BEDTIME"
    assert events[-1][1]["mode"] == "bedtime"

    # 寄存大象任务并锁屏
    should_lock = sched.on_bedtime_confirm_sleep(elephant_note="体验 Google Ultra 新模型")
    assert should_lock is True

    # 4. 凌晨 04:49 早醒伴随悸动偷偷打开电脑 -> 精准触发 dawn_guard 黎明防早醒拦截（而非晨起解禁！）
    cur_dt[0] = datetime(2026, 12, 4, 4, 49, 0)
    sched.tick(1.0)
    assert events[-1][0] == "SLEEP_BEDTIME"
    assert events[-1][1]["mode"] == "dawn_guard"
    sched.on_bedtime_confirm_sleep()

    day_rec = repo.get_day_record("2026-12-03")
    assert day_rec["sleep"]["dawn_wake_intercepts"] == 1

    # 5. 早上 06:30 正式解禁 -> 弹出晨起睡眠校准卡并兑现昨晚寄存的大象头等舱任务！
    cur_dt[0] = datetime(2026, 12, 4, 6, 30, 0)
    sched.tick(1.0)
    assert events[-1][0] == "MORNING_CHECKIN"
    assert events[-1][1]["sleep_date"] == "2026-12-03"
    assert events[-1][1]["elephant_note"] == "体验 Google Ultra 新模型"

    sched.on_morning_checkin_done("2026-12-03", "on_time")
    assert repo.get_day_record("2026-12-03")["sleep"]["achieved"] is True


def test_evening_bp_relief_prompt_no_redundant_1115_or_1930_noise(tmp_path):
    """验证减法精简：上午 11:15 与 19:30 不再冗余打扰；16:45 傍晚血压小高峰精准提醒并轮转；睡前寄存念头次日 06:00 完整带回。"""
    repo = _make_repo(tmp_path)
    events = []
    cur_dt = [datetime(2026, 12, 7, 11, 20, 0)]

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        test_mode=False,
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: 0.0,
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )

    # 1. 上午 11:20 不再额外弹窗打断（常规 35m 轮转已含 50% 减压操）
    sched.tick(1.0)
    assert [e for e in events if e[0] == "BP_RELIEF_PROMPT"] == []

    # 手动触发专享减压操仍正常轮转且不打乱常规 _routine_cursor 序列
    orig_cursor = sched._routine_cursor
    sched.trigger_bp_relief_now()
    assert events[-1][0] == "STRETCH_SESSION"
    first_bp_id = events[-1][1]["routine"]["id"]
    sched.on_stretch_finished(True, first_bp_id)
    assert sched._routine_cursor == orig_cursor
    assert sched._bp_relief_cursor == 1

    # 2. 傍晚 16:50（首 tick 消化跨时段墙钟休眠断层，次 tick 正常触发傍晚血压小高峰提醒）
    cur_dt[0] = datetime(2026, 12, 7, 16, 50, 0)
    sched.tick(1.0)
    sched.tick(1.0)
    assert events[-1][0] == "BP_RELIEF_PROMPT"
    assert events[-1][1]["bp_relief_time"] == "16:45"
    sched.trigger_bp_relief_now()
    second_bp_id = events[-1][1]["routine"]["id"]
    assert second_bp_id != first_bp_id
    sched.on_stretch_finished(True, second_bp_id)

    # 3. 晚上 19:35 不再弹出已退场的旧版手写派单舱提醒
    cur_dt[0] = datetime(2026, 12, 7, 19, 35, 0)
    sched.tick(1.0)
    assert [e for e in events if e[0] == "SLEEP_AI_PREP"] == []

    # 4. 睡前锁屏寄存念头 -> 次日清晨 06:05 起床在晨起卡片完整带回
    note = "明早先散步，再按 35m 节拍收验收台"
    repo.record_bedtime_lock(elephant_note=note, now=datetime(2026, 12, 7, 22, 0, 0))
    cur_dt[0] = datetime(2026, 12, 8, 6, 5, 0)
    sched.tick(1.0)
    assert events[-1][0] == "MORNING_CHECKIN"
    assert events[-1][1]["sleep_date"] == "2026-12-07"
    assert events[-1][1]["elephant_note"] == note


def test_dedicated_bp_relief_snooze_60s_resumes_bp_relief_not_regular_stretch(tmp_path):
    """回归验证：专享血管减压操按 Esc 推迟 60s 后，到期必须续播原专享减压操，且不误吞数小时后的傍晚提醒。"""
    repo = _make_repo(tmp_path)
    cfg = repo.load_config()
    cfg["eeg"]["ctrl_port"] = 1
    repo.save_config(cfg)

    events = []
    cur_dt = [datetime(2026, 12, 7, 14, 15, 0)]
    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        test_mode=False,
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: 0.0,
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )

    # 14:15 主动点击专享减压操 -> 弹出 wall_sit_bp_relief（而常规 _routine_cursor=0 是 hip_iliopsoas）
    sched.trigger_bp_relief_now()
    assert events[-1][0] == "STRETCH_SESSION"
    bp_id = events[-1][1]["routine"]["id"]
    assert bp_id == "wall_sit_bp_relief"

    # 按 Esc 短暂紧急操作放行 60 秒 -> 61 秒后归零重弹必须是同一套 wall_sit_bp_relief！
    sched.on_stretch_snoozed()
    sched.tick(61.0)
    assert events[-1][0] == "STRETCH_SESSION"
    assert events[-1][1]["routine"]["id"] == bp_id

    # 完成这轮下午 14:15 主动减压操后，16:45 傍晚血压小高峰主动提醒依然正常触发（不被 14:15 提前吞掉）
    sched.on_stretch_finished(True, bp_id)
    assert sched._routine_cursor == 0
    assert sched._bp_relief_cursor == 1

    cur_dt[0] = datetime(2026, 12, 7, 16, 48, 0)
    sched.tick(1.0)
    sched.tick(1.0)
    assert events[-1][0] == "BP_RELIEF_PROMPT"
    assert events[-1][1]["bp_relief_time"] == "16:45"


def test_single_track_0900_work15_exercise10_freerest25_cycle(tmp_path):
    """验证单轨生理节律：09:00 前静默 -> 15m 工作(14m预告) -> 10m 语音带练 -> 25m 自由活动 -> 到点报收件箱并支持续休。"""
    from core.job_store import AgentJobRepository

    repo = _make_repo(tmp_path)
    job_repo = AgentJobRepository(filepath=str(tmp_path / "agent_jobs.json"))
    events = []
    cur_dt = [datetime(2026, 12, 10, 8, 30, 0)]
    cur_locked = [False]

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        test_mode=False,
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: 0.0,
        locked_fn=lambda: cur_locked[0],
        eeg_listener=EegSentinelListener(enabled=False),
        job_repository=job_repo,
    )

    assert sched.work_total_sec == 900
    assert sched.stretch_duration_sec == 600
    assert sched.free_rest_duration_sec == 1500
    assert sched.pre_alert_sec == 60

    # 1. 08:30（09:00 前）：pre_work 静默，不扣减工作倒计时、不弹任何带练提醒
    snap_pre = sched.get_status_snapshot()
    assert snap_pre["phase"] == "pre_work"
    sched.tick(300.0)
    assert sched.work_remaining_sec == 900.0
    assert events == []

    # 2. 09:00 正式开工 -> 工作 14 分钟（840s）弹出 60 秒预告胶囊 -> 第 15 分钟强制弹出 10 分钟带练窗
    cur_dt[0] = datetime(2026, 12, 10, 9, 0, 0)
    sched.tick(1.0)  # 消化跨时段墙钟跳变
    assert sched.get_status_snapshot()["phase"] == "work"
    sched.tick(845.0)
    assert events[-1][0] == "STRETCH_PRE_ALERT"
    assert events[-1][1]["stretch_minutes"] == 10

    sched.tick(60.0)
    assert events[-1][0] == "STRETCH_SESSION"
    assert events[-1][1]["duration_sec"] == 600
    routine_id = events[-1][1]["routine"]["id"]

    # 3. 10 分钟带练完成 -> 自动切入 25 分钟完全离屏自由活动期（期间绝不扣工作计时、绝不弹窗）
    cur_dt[0] = datetime(2026, 12, 10, 9, 25, 0)
    sched.on_stretch_finished(True, routine_id)
    snap_free = sched.get_status_snapshot()
    assert snap_free["phase"] == "free_rest"
    assert snap_free["free_rest_remaining_sec"] == 1500

    # 自由活动期内即使坐在电脑前也不扣工作倒计时
    cur_dt[0] = datetime(2026, 12, 10, 9, 35, 0)
    sched.tick(1.0)
    assert sched.work_remaining_sec == 900.0
    assert [e for e in events if e[0] == "FREE_REST_DONE"] == []

    # 4. 自由活动期间有一项 AI 交付物进收件箱，25 分钟到期（即使已锁屏）-> 温柔播报 FREE_REST_DONE 并带待批阅数
    j = job_repo.register_job("demo", "验收台", power_policy="none", now=datetime(2026, 12, 10, 9, 40, 0))
    job_repo.finish_job(j["id"], outcome="pass", summary="ok", now=datetime(2026, 12, 10, 9, 45, 0))
    cur_locked[0] = True
    cur_dt[0] = datetime(2026, 12, 10, 9, 50, 5)
    sched.tick(1.0)
    assert events[-1][0] == "FREE_REST_DONE"
    assert events[-1][1]["pending_count"] == 1
    assert events[-1][1]["work_minutes"] == 15
    assert events[-1][1]["free_rest_minutes"] == 25

    # 5. 支持一键续休 25 分钟
    sched.extend_free_rest()
    assert sched.get_status_snapshot()["phase"] == "free_rest"
    assert sched.get_status_snapshot()["free_rest_remaining_sec"] == 1500
