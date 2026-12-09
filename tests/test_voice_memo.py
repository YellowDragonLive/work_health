"""语音定时备忘（Timed Voice Memo）仓储、CLI、UI 与调度器联动单元测试。"""

import json
import os
import subprocess
import sys
import tkinter as tk
from datetime import datetime

import pytest

SRC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import memo_cli
from core.memo_store import VoiceMemoRepository, normalize_trigger_spec
from core.store import HabitRepository
from engine.scheduler import HealthScheduler
from ui.memo_window import (
    dismiss_active_memo_toast,
    open_voice_memo_manager,
    show_voice_memo_toast,
)


class _DummyEeg:
    def poll(self):
        return None

    def get_live_status(self):
        return {"wearing_active": False}

    def close(self):
        return None


class _DummyVoice:
    def __init__(self):
        self.spoken = []

    def speak(self, text, **_kwargs):
        self.spoken.append(text)


def test_once_memo_fires_once_and_does_not_repeat(tmp_path):
    repo = VoiceMemoRepository(filepath=str(tmp_path / "voice_memos.json"))
    t0 = datetime(2026, 12, 8, 12, 30, 0)
    m = repo.add_memo(
        title="测晚间血压",
        trigger_at="2026-12-08 20:30",
        speak_text="晚上八点半了，请静坐五分钟测血压。",
        now=t0,
    )
    assert m["repeat"] == "once"
    assert repo.get_active_count() == 1

    assert repo.consume_due_memos(now=datetime(2026, 12, 8, 20, 29, 59)) == []

    due = repo.consume_due_memos(now=datetime(2026, 12, 8, 20, 30, 5))
    assert len(due) == 1
    assert due[0]["id"] == m["id"]

    assert repo.consume_due_memos(now=datetime(2026, 12, 8, 20, 30, 10)) == []

    done = repo.mark_done(m["id"], now=datetime(2026, 12, 8, 20, 31, 0))
    assert done is not None and done["status"] == "done"
    assert repo.list_memos(include_archived=False) == []


def test_once_memo_expired_and_terminal_snooze_rejected(tmp_path):
    repo = VoiceMemoRepository(filepath=str(tmp_path / "voice_memos.json"))
    m = repo.add_memo(
        title="旧备忘",
        trigger_at="2026-12-08 08:00",
        now=datetime(2026, 12, 8, 7, 0, 0),
    )
    due = repo.consume_due_memos(now=datetime(2026, 12, 8, 11, 30, 0))
    assert due == []
    all_items = repo.list_memos(include_archived=True)
    assert all_items[0]["id"] == m["id"]
    assert all_items[0]["status"] == "expired"

    # 终态守卫：expired/done 严禁再被 snooze 复活成幽灵项
    assert repo.snooze_memo(m["id"], minutes=10, now=datetime(2026, 12, 8, 11, 31, 0)) is None


def test_daily_memo_respects_start_date_and_fires_once_per_day(tmp_path):
    repo = VoiceMemoRepository(filepath=str(tmp_path / "voice_memos.json"))
    m = repo.add_memo(
        title="晨起先测压再吃药",
        trigger_at="07:00",
        repeat="daily",
        start_date="2026-12-10",
        now=datetime(2026, 12, 8, 12, 0, 0),
    )
    assert repo.consume_due_memos(now=datetime(2026, 12, 9, 7, 0, 5)) == []

    due1 = repo.consume_due_memos(now=datetime(2026, 12, 10, 7, 0, 5))
    assert len(due1) == 1 and due1[0]["id"] == m["id"]
    assert repo.consume_due_memos(now=datetime(2026, 12, 10, 7, 5, 0)) == []

    due2 = repo.consume_due_memos(now=datetime(2026, 12, 11, 7, 1, 0))
    assert len(due2) == 1 and due2[0]["id"] == m["id"]


def test_daily_cross_midnight_snooze_and_grace_window(tmp_path):
    repo = VoiceMemoRepository(filepath=str(tmp_path / "voice_memos.json"))
    # 场景 1：23:55 的每日备忘在 23:55 响后推迟 10 分钟到次日 00:05，绝不能吞掉次日 23:55！
    m1 = repo.add_memo(
        title="睡前关灯",
        trigger_at="23:55",
        repeat="daily",
        now=datetime(2026, 12, 8, 12, 0, 0),
    )
    assert len(repo.consume_due_memos(now=datetime(2026, 12, 8, 23, 55, 5))) == 1
    assert repo.snooze_memo(m1["id"], minutes=10, now=datetime(2026, 12, 8, 23, 55, 10)) is not None

    # 次日 00:05 snooze 重响
    due_sn = repo.consume_due_memos(now=datetime(2026, 12, 9, 0, 5, 15))
    assert len(due_sn) == 1 and due_sn[0]["id"] == m1["id"]

    # 次日 23:55 仍必须正常触发（未被 00:05 吞掉）
    due_next = repo.consume_due_memos(now=datetime(2026, 12, 9, 23, 55, 5))
    assert len(due_next) == 1 and due_next[0]["id"] == m1["id"]

    # 场景 2：23:30 的每日备忘，电脑休眠到次日 00:10 唤醒（迟到 40m <= 90m 宽限窗），仍能补播
    m2 = repo.add_memo(
        title="23点半提醒",
        trigger_at="23:30",
        repeat="daily",
        start_date="2026-12-08",
        now=datetime(2026, 12, 8, 12, 0, 0),
    )
    due_grace = repo.consume_due_memos(now=datetime(2026, 12, 9, 0, 10, 0))
    assert any(x["id"] == m2["id"] for x in due_grace)


def test_snooze_memo_refires_after_10_minutes(tmp_path):
    repo = VoiceMemoRepository(filepath=str(tmp_path / "voice_memos.json"))
    m = repo.add_memo(
        title="吃降压药",
        trigger_at="2026-12-08 08:00",
        now=datetime(2026, 12, 8, 7, 0, 0),
    )
    due1 = repo.consume_due_memos(now=datetime(2026, 12, 8, 8, 0, 5))
    assert len(due1) == 1

    sn = repo.snooze_memo(m["id"], minutes=10, now=datetime(2026, 12, 8, 8, 0, 10))
    assert sn is not None and sn["snooze_until"] == "2026-12-08T08:10:10"

    assert repo.consume_due_memos(now=datetime(2026, 12, 8, 8, 9, 59)) == []
    due2 = repo.consume_due_memos(now=datetime(2026, 12, 8, 8, 10, 15))
    assert len(due2) == 1 and due2[0]["id"] == m["id"]


def test_normalize_trigger_validation():
    now = datetime(2026, 12, 8, 21, 0, 0)
    rep, trig, _ = normalize_trigger_spec("once", "08:00", now=now)
    assert rep == "once" and trig == "2026-12-09 08:00"

    rep2, trig2, _ = normalize_trigger_spec("once", "21:30", now=now)
    assert rep2 == "once" and trig2 == "2026-12-08 21:30"

    # 拒绝无时分部分的纯日期字符串
    with pytest.raises(ValueError):
        normalize_trigger_spec("once", "2026-12-10", now=now)


def test_memo_cli_end_to_end_and_non_utf8_subprocess(tmp_path, capsys):
    f = str(tmp_path / "voice_memos.json")
    rc = memo_cli.main([
        "--file", f, "add",
        "--title", "测血压",
        "--at", "2026-12-08 20:30",
        "--speak", "请测血压",
    ])
    assert rc == 0
    created = json.loads(capsys.readouterr().out)
    mid = created["id"]

    # 非法时间返回退出码 2 而非未捕获 traceback
    assert memo_cli.main(["--file", f, "add", "--title", "坏时间", "--at", "2026-12-10"]) == 2

    assert memo_cli.main(["--file", f, "list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 1 and listed[0]["id"] == mid

    assert memo_cli.main(["--file", f, "done", mid]) == 0
    # 已完成不可再 snooze
    assert memo_cli.main(["--file", f, "snooze", mid, "--minutes", "10"]) == 1
    assert memo_cli.main(["--file", f, "delete", mid]) == 0

    # 子进程非 UTF-8 控制台兼容冒烟测试
    cli_path = os.path.join(SRC_DIR, "memo_cli.py")
    proc = subprocess.run(
        [sys.executable, "-X", "utf8=0", cli_path, "--file", f, "list"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    assert proc.returncode == 0


def test_scheduler_dispatches_voice_memo_when_locked_and_pauses_in_fullscreen_modals(tmp_path):
    hab_repo = HabitRepository(
        config_path=str(tmp_path / "config.json"),
        habit_path=str(tmp_path / "habits.json"),
    )
    memo_repo = VoiceMemoRepository(filepath=str(tmp_path / "voice_memos.json"))
    memo_repo.add_memo(
        title="锁屏也要响的血压提醒",
        trigger_at="2026-12-08 20:30",
        speak_text="请测晚间血压",
        now=datetime(2026, 12, 8, 12, 0, 0),
    )

    events = []
    cur_now = [datetime(2026, 12, 8, 20, 30, 5)]
    cur_mono = [100.0]

    sched = HealthScheduler(
        repository=hab_repo,
        ui_dispatcher=lambda et, p: events.append((et, p)),
        clock_fn=lambda: cur_now[0],
        idle_fn=lambda: 300.0,
        locked_fn=lambda: True,
        eeg_listener=_DummyEeg(),
        mono_fn=lambda: cur_mono[0],
        memo_repository=memo_repo,
    )

    # 任意全屏模态（NAP / STRETCH / BEDTIME）期间暂缓防打断引导语音
    for modal in ("NAP", "STRETCH", "BEDTIME"):
        sched.active_modal = modal
        cur_mono[0] += 6.0
        sched.tick(1.0)
    assert [e for e in events if e[0] == "VOICE_MEMO_ALERT"] == []

    # 模态结束（即使系统仍锁屏），宽限窗内立即补播
    sched.active_modal = None
    cur_mono[0] += 6.0
    sched.tick(1.0)
    memo_events = [e for e in events if e[0] == "VOICE_MEMO_ALERT"]
    assert len(memo_events) == 1
    assert memo_events[0][1]["memos"][0]["title"] == "锁屏也要响的血压提醒"


def test_voice_memo_ui_toast_and_manager_lifecycle(tmp_path):
    repo = VoiceMemoRepository(filepath=str(tmp_path / "voice_memos.json"))
    m1 = repo.add_memo("提醒1", "2026-12-08 20:30", speak_text="第一条", chime=False, now=datetime(2026, 12, 8, 12, 0))
    m2 = repo.add_memo("提醒2", "2026-12-08 20:31", speak_text="第二条", chime=False, now=datetime(2026, 12, 8, 12, 0))
    voice = _DummyVoice()

    root = tk.Tk()
    root.withdraw()
    try:
        # 1. 弹出第一条浮窗（无字体 AttributeError 崩溃）
        w1 = show_voice_memo_toast(root, [m1], voice=voice, memo_repo=repo)
        assert w1 is not None and w1.winfo_exists()
        assert len(voice.spoken) == 1

        # 2. 未关闭前紧接弹出第二条 -> 合并而非静默丢弃
        w2 = show_voice_memo_toast(root, [m2], voice=voice, memo_repo=repo)
        assert w2 is not None and w2.winfo_exists()
        dismiss_active_memo_toast()

        # 3. 管理面板实例化、渲染与关闭
        mgr = open_voice_memo_manager(root, memo_repo=repo, voice=voice)
        assert mgr.is_alive()
        mgr._title_var.set("UI新增测试")
        mgr._repeat_var.set("daily")
        mgr._time_var.set("07:00")
        mgr._on_add_clicked()
        assert any(x["title"] == "UI新增测试" for x in repo.list_memos())
        mgr._on_close()
        assert not mgr.is_alive()
    finally:
        dismiss_active_memo_toast()
        root.destroy()
