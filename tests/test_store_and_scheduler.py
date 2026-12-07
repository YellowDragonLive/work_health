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
        health_path=os.path.join(tmp_path, "health_data.json"),
        journal_path=os.path.join(tmp_path, "journal_data.json"),
        life_game_path=os.path.join(tmp_path, "life_game.json"),
    )


def test_default_config_calibrated_schedule(tmp_path):
    repo = _make_repo(tmp_path)
    cfg = repo.load_config()
    assert cfg["schema_version"] == 10
    assert cfg["current_week"] == 1
    assert cfg["nap"]["enabled"] is True
    assert cfg["nap"]["start_time"] == "12:45"
    assert cfg["nap"]["duration_minutes"] == 20
    assert cfg["stretch"]["pre_alert_seconds"] == 30
    assert cfg["stretch"]["bp_morning_time"] == "11:15"
    assert cfg["stretch"]["bp_relief_time"] == "16:45"
    assert cfg["sleep"]["ai_prep_time"] == "19:30"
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
            "wind_down_time": "21:00",
            "target_bedtime": "21:30",
            "curfew_end": "04:30",
        },
    }
    merged = deep_merge_config(old_v3)
    assert merged["schema_version"] == 10
    assert merged["sleep"]["ai_prep_time"] == "19:30"
    assert merged["sleep"]["calm_time"] == "20:30"
    assert merged["sleep"]["bath_time"] == "21:00"
    assert merged["sleep"]["scan_time"] == "21:50"
    assert merged["sleep"]["target_bedtime"] == "22:00"
    assert merged["sleep"]["curfew_end"] == "06:00"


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
    sched.tick(1200)
    assert int(sched.work_remaining_sec) == total - 1200

    # 外出爬山离开电脑 20 分钟自动满血重置计时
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


def test_ai_dispatch_1930_to_0600_and_dual_bp_relief_prompts(tmp_path):
    """验证 11:15 / 16:45 双时段血管减压操提醒 + 19:30 AI 备单 + 次日 06:00 多行指令完整兑现。"""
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

    # 1. 上午 11:20 触发第一轮血管减压操加餐提醒 (BP_RELIEF_PROMPT)
    sched.tick(1.0)
    assert events[-1][0] == "BP_RELIEF_PROMPT"
    assert events[-1][1]["bp_relief_time"] == "11:15"

    # 用户点击专享减压操并完成：不打乱常规 _routine_cursor 序列，且 _bp_relief_cursor 轮转至下一套
    orig_cursor = sched._routine_cursor
    sched.trigger_bp_relief_now()
    assert events[-1][0] == "STRETCH_SESSION"
    first_bp_id = events[-1][1]["routine"]["id"]
    sched.on_stretch_finished(True, first_bp_id)
    assert sched._routine_cursor == orig_cursor
    assert sched._bp_relief_cursor == 1

    # 2. 傍晚 16:50（首 tick 消化跨时段墙钟休眠断层，次 tick 正常触发第二轮血管减压操提醒）
    cur_dt[0] = datetime(2026, 12, 7, 16, 50, 0)
    sched.tick(1.0)
    sched.tick(1.0)
    assert events[-1][0] == "BP_RELIEF_PROMPT"
    assert events[-1][1]["bp_relief_time"] == "16:45"
    sched.trigger_bp_relief_now()
    second_bp_id = events[-1][1]["routine"]["id"]
    assert second_bp_id != first_bp_id
    sched.on_stretch_finished(True, second_bp_id)

    # 3. 晚上 19:35 触发 AI 无人值守备单提醒 (SLEEP_AI_PREP)
    cur_dt[0] = datetime(2026, 12, 7, 19, 35, 0)
    sched.tick(1.0)
    assert events[-1][0] == "SLEEP_AI_PREP"
    assert events[-1][1]["ai_prep_time"] == "19:30"

    # 用户保存多行 AI 任务清单（即使当晚提前离开电脑未点 22:00 锁屏按钮，明早 06:00 也能正常兑现）
    plan_multiline = "1. 跑全量回归单测\n2. 审计边界竞态并输出报告"
    repo.save_ai_dispatch_plan(plan_multiline, now=cur_dt[0])

    # 4. 次日清晨 06:05 起床 -> 弹出晨起卡片完整带回多行 AI 派单指令
    cur_dt[0] = datetime(2026, 12, 8, 6, 5, 0)
    sched.tick(1.0)
    assert events[-1][0] == "MORNING_CHECKIN"
    assert events[-1][1]["sleep_date"] == "2026-12-07"
    assert events[-1][1]["elephant_note"] == plan_multiline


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
