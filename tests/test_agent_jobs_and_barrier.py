"""跨项目守夜人工单账本、多窗口电源栅栏、09:30 待确认提醒与收件箱 UI 回归测试。"""

import json
import os
import subprocess
import sys
import tkinter as tk
from datetime import datetime

from core.eeg_bridge import EegSentinelListener
from core.job_store import AgentJobRepository
from core.media import VoiceAnnouncer
from core.store import HabitRepository
from engine.scheduler import HealthScheduler
from ui.review_inbox_window import (
    ReviewInboxWindow,
    classify_artifact_open_action,
    dismiss_active_power_toast,
    dismiss_active_review_toast,
    show_power_countdown_toast,
    show_review_inbox_toast,
)


def _make_repo(tmp_path) -> HabitRepository:
    return HabitRepository(
        config_path=str(tmp_path / "config.json"),
        habit_path=str(tmp_path / "habit_data.json"),
    )


def test_multi_window_job_barrier_waits_for_last_job_and_fires_once(tmp_path):
    """验证多窗口栅栏：兄弟窗口仍在 running 时绝不关机；全员交卷后保守取 sleep 且仅触发 1 次。"""
    jrepo = AgentJobRepository(filepath=str(tmp_path / "agent_jobs.json"))
    t0 = datetime(2026, 12, 8, 20, 0, 0)

    j1 = jrepo.register_job("vmd_studio_repo", "物理防穿模寻优", power_policy="sleep", cutoff_hhmm="09:15", now=t0)
    j2 = jrepo.register_job("cadence-speech", "韵律音频压榨", power_policy="shutdown", cutoff_hhmm="09:15", now=t0)

    # 1. j1 在 01:00 先交卷，但 j2 仍在 running -> 栅栏绝不放行电源动作！
    t1 = datetime(2026, 12, 9, 1, 0, 0)
    jrepo.finish_job(j1["id"], artifact_path="a.png", summary="穿模 -65%", outcome="pass", now=t1)
    assert jrepo.consume_ready_power_action(now=t1) is None

    # 2. j2 在 02:30 交卷 -> running 归零，保守原则（sleep + shutdown -> sleep）放行一次！
    t2 = datetime(2026, 12, 9, 2, 30, 0)
    jrepo.finish_job(j2["id"], artifact_path="b.wav", summary="响度稳态通过", outcome="pass", now=t2)
    action = jrepo.consume_ready_power_action(now=t2)
    assert action is not None
    assert action["mode"] == "sleep"
    assert len(action["jobs"]) == 2

    # 3. 唤醒后再次轮询 -> power_handled 已原子消费，绝不循环休眠！
    assert jrepo.consume_ready_power_action(now=datetime(2026, 12, 9, 9, 25, 0)) is None

    # 4. 两项均安静躺在待确认收件箱，主人销账后归档
    grouped = jrepo.list_jobs(now=datetime(2026, 12, 9, 9, 30, 0))
    assert len(grouped["pending"]) == 2
    assert jrepo.resolve_job(j1["id"]) is True
    assert jrepo.get_counts()["pending"] == 1


def test_blocked_or_stale_job_suppresses_auto_power_off(tmp_path):
    """验证同批存在 blocked 失败单或超时僵尸单时，保守不关机以保留排查现场。"""
    jrepo = AgentJobRepository(filepath=str(tmp_path / "agent_jobs.json"))
    t0 = datetime(2026, 12, 8, 20, 0, 0)
    j1 = jrepo.register_job("repoA", "正常主任务", power_policy="shutdown", cutoff_hhmm="09:15", now=t0)
    j2 = jrepo.register_job("repoB", "遇阻任务", power_policy="shutdown", cutoff_hhmm="09:15", now=t0)

    t1 = datetime(2026, 12, 9, 1, 0, 0)
    jrepo.finish_job(j1["id"], outcome="pass", now=t1)
    jrepo.finish_job(j2["id"], outcome="blocked", summary="缺第三方凭证", now=t1)
    # 同批存在 blocked -> 抑制关机并保留现场
    assert jrepo.consume_ready_power_action(now=t1) is None
    assert jrepo.get_counts()["pending"] == 2

    # 测试僵尸超时自愈（超过 cutoff 09:15 + 20m = 09:35）
    j3 = jrepo.register_job("repoC", "半夜崩溃卡死", power_policy="sleep", cutoff_hhmm="09:15", now=t0)
    t_late = datetime(2026, 12, 9, 9, 40, 0)
    assert jrepo.consume_ready_power_action(now=t_late) is None
    grouped = jrepo.list_jobs(now=t_late)
    assert len(grouped["running"]) == 0
    stale = [x for x in grouped["pending"] if x["id"] == j3["id"]][0]
    assert stale["status"] == "stale_timeout"
    assert stale["outcome"] == "timeout"


def test_scheduler_locked_night_power_trigger_and_digest_review_prompt(tmp_path):
    """验证锁屏夜间全员交卷自动触发安全睡眠 + 白天每整 35m 巡检在有待审项时触发收件箱提醒（绝不与晨起叠窗）。"""
    repo = _make_repo(tmp_path)
    cfg = repo.load_config()
    cfg["sleep"]["inbox_digest_enabled"] = True
    repo.save_config(cfg)
    jrepo = AgentJobRepository(filepath=str(tmp_path / "agent_jobs.json"))
    events = []
    power_calls = []

    cur_dt = [datetime(2026, 12, 8, 23, 0, 0)]
    is_locked = [True]
    mono_ts = [100.0]

    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: 600.0 if is_locked[0] else 0.0,
        locked_fn=lambda: is_locked[0],
        eeg_listener=EegSentinelListener(enabled=False),
        mono_fn=lambda: mono_ts[0],
        job_repository=jrepo,
        power_launcher=lambda m, d, ig: (power_calls.append((m, d, ig)), True)[1],
    )

    # 1. 夜间 23:00 锁屏态，守夜人登记并交卷 -> 即使 locked=True 也能触发统一电源收尾（传 idle_guard=85 避免刚锁屏被 120 拦停）
    job = jrepo.register_job("vmd_studio", "通宵寻优", power_policy="sleep", cutoff_hhmm="09:15", now=cur_dt[0])
    jrepo.finish_job(job["id"], artifact_path="cmp.png", summary="全绿", outcome="pass", now=datetime(2026, 12, 9, 2, 0, 0))
    cur_dt[0] = datetime(2026, 12, 9, 2, 0, 10)
    mono_ts[0] = 200.0
    sched.tick(1.0)
    assert power_calls == [("sleep", 90, 85.0)]

    # 2. 次日 09:40（每整 35m 巡检拍点）主人解锁坐回电脑 -> 先礼貌弹出 MORNING_CHECKIN，1 秒打卡后立即弹出 INBOX_DIGEST_PROMPT（绝不叠窗！）
    cur_dt[0] = datetime(2026, 12, 9, 9, 40, 0)
    is_locked[0] = False
    mono_ts[0] = 300.0
    sched.tick(1.0)
    assert events[-1][0] == "MORNING_CHECKIN"
    assert [e for e in events if e[0] == "INBOX_DIGEST_PROMPT"] == []
    sched.on_morning_checkin_done("2026-12-08", "on_time")

    mono_ts[0] = 306.0
    sched.tick(1.0)
    review_events = [e for e in events if e[0] == "INBOX_DIGEST_PROMPT"]
    assert len(review_events) == 1
    assert review_events[0][1]["pending_count"] == 1
    assert review_events[0][1]["review_time"] == "09:40"

    # 3. 若主人在屏期间完成另一批授权休息任务 -> 弹出可视化倒计时取消条；到期未取消时传递 idle_guard=55
    job2 = jrepo.register_job("mmd-media", "短渲染", power_policy="sleep", cutoff_hhmm="11:00", now=cur_dt[0])
    jrepo.finish_job(job2["id"], outcome="pass", now=cur_dt[0])
    mono_ts[0] = 320.0
    sched.tick(1.0)
    power_prompts = [e for e in events if e[0] == "NIGHTWATCH_POWER_PROMPT"]
    assert len(power_prompts) == 1
    assert power_prompts[0][1]["mode"] == "sleep"
    sched.execute_confirmed_power_off("sleep", delay_sec=5, idle_guard_sec=55.0)
    assert power_calls[-1] == ("sleep", 5, 55.0)


def test_stale_sweep_before_barrier_still_blocks_power_and_terminal_guard(tmp_path):
    """回归验证：外部 list_jobs() 抢先 sweep 出僵尸超时单或两单错峰超时，栅栏仍严格阻断同批关机；终态不可复活。"""
    jrepo = AgentJobRepository(filepath=str(tmp_path / "agent_jobs.json"))
    t0 = datetime(2026, 12, 8, 20, 0, 0)
    j_a = jrepo.register_job("repoA", "正常单", power_policy="sleep", cutoff_hhmm="09:15", now=t0)
    j_b = jrepo.register_job("repoB", "先超时僵尸单", power_policy="sleep", cutoff_hhmm="08:00", now=t0)

    # 1. 08:25 看板/外部调用 list_jobs() 率先将 j_b sweep 为 stale_timeout（此时 j_a 仍在 running）
    t_sweep = datetime(2026, 12, 9, 8, 25, 0)
    grouped = jrepo.list_jobs(now=t_sweep)
    assert len(grouped["running"]) == 1
    assert any(x["id"] == j_b["id"] and x["status"] == "stale_timeout" for x in grouped["pending"])

    # 2. 09:00 j_a 正常交卷 -> 即使之前已 sweep 过，栅栏仍必须检测到同批 j_b 超时而拒绝休眠！
    t_fin = datetime(2026, 12, 9, 9, 0, 0)
    jrepo.finish_job(j_a["id"], outcome="pass", now=t_fin)
    assert jrepo.consume_ready_power_action(now=t_fin) is None

    # 3. 终态守卫：已 canceled/resolved 的工单收到滞后 finish_job 绝不被复活为 pending_review
    j_c = jrepo.register_job("repoC", "被取消任务", power_policy="none", cutoff_hhmm="10:00", now=t_fin)
    assert jrepo.cancel_job(j_c["id"], now=t_fin) is True
    after_late = jrepo.finish_job(j_c["id"], outcome="pass", now=t_fin)
    assert after_late is not None and after_late["status"] == "canceled"


def test_artifact_open_security_guard_blocks_executables_and_unc(tmp_path):
    """验证实物预览安全审计：严拒 UNC 网络路径，严禁直接执行 .bat/.ps1/.exe，纯代码走 notepad，图片走 startfile。"""
    assert classify_artifact_open_action(r"\\evil-host\share\report.png")[0] == "reject"
    assert classify_artifact_open_action("")[0] == "reject"

    img_p = tmp_path / "compare.png"
    bat_p = tmp_path / "danger.bat"
    ps1_p = tmp_path / "script.ps1"
    py_p = tmp_path / "helper.py"
    for f in (img_p, bat_p, ps1_p, py_p):
        f.write_text("demo", encoding="utf-8")

    assert classify_artifact_open_action(str(img_p))[0] == "startfile"
    assert classify_artifact_open_action(str(bat_p))[0] == "reveal"
    assert classify_artifact_open_action(str(ps1_p))[0] == "reveal"
    assert classify_artifact_open_action(str(py_p))[0] == "notepad"


def test_review_inbox_ui_and_nightwatch_job_cli_non_utf8(tmp_path):
    """验证待确认收件箱 UI 生命周期 + 跨仓 CLI nightwatch_job.py 在非 UTF-8 环境下零崩溃。"""
    jobs_file = str(tmp_path / "agent_jobs.json")
    cli = r"C:\Users\13410\.gemini\config\skills\nightwatch\scripts\nightwatch_job.py"
    if os.path.exists(cli):
        r1 = subprocess.run(
            [
                sys.executable, "-X", "utf8=0", cli, "--jobs-file", jobs_file,
                "start", "--project", "vmd_studio", "--title", "🦉 物理防穿模寻优", "--power", "sleep",
            ],
            capture_output=True,
        )
        assert r1.returncode == 0, r1.stderr.decode("utf-8", "replace")
        started = json.loads(r1.stdout.decode("utf-8", "replace"))
        assert started["status"] == "running"

        r2 = subprocess.run(
            [
                sys.executable, "-X", "utf8=0", cli, "--jobs-file", jobs_file,
                "finish", "--job-id", started["id"], "--artifact", "demo.png",
                "--summary", "✅ 穿模降 66%，对比图已备齐", "--outcome", "pass",
            ],
            capture_output=True,
        )
        assert r2.returncode == 0, r2.stderr.decode("utf-8", "replace")
        finished = json.loads(r2.stdout.decode("utf-8", "replace"))
        assert finished["status"] == "pending_review"
    else:
        jrepo_init = AgentJobRepository(filepath=jobs_file)
        jrepo_init.submit_pending_review("vmd_studio", "物理防穿模寻优", "demo.png", "穿模降 66%")

    jrepo = AgentJobRepository(filepath=jobs_file)
    voice = VoiceAnnouncer(enabled=False)
    root = tk.Tk()
    root.withdraw()
    try:
        win = ReviewInboxWindow(parent=root, job_repo=jrepo)
        win.show()
        root.update_idletasks()
        assert win.is_alive()
        pending_id = jrepo.list_jobs()["pending"][0]["id"]
        win._resolve_job(pending_id)
        assert jrepo.get_counts()["pending"] == 0
        win._close()

        show_review_inbox_toast(
            parent=root,
            review_time="09:30",
            pending_count=1,
            top_titles=["[vmd_studio] 物理防穿模寻优"],
            voice=voice,
            on_open_inbox=lambda: None,
        )
        show_power_countdown_toast(
            parent=root,
            mode="sleep",
            countdown_sec=60,
            jobs=[{"project": "vmd_studio", "title": "物理防穿模寻优"}],
            voice=voice,
            on_confirm_power=lambda _m: None,
        )
        root.update_idletasks()
        dismiss_active_review_toast()
        dismiss_active_power_toast()
    finally:
        voice.shutdown()
        root.destroy()


def test_park_and_unpark_job_silences_35m_digest_and_preserves_barrier(tmp_path):
    """验证暂存搁置区（等网络/待打磨）：移入 parked 后不计入 pending、35m 巡检彻底静音、不被归档裁剪、不阻塞电源栅栏，且可一键移回。"""
    repo = _make_repo(tmp_path)
    cfg = repo.load_config()
    cfg["sleep"]["inbox_digest_enabled"] = True
    repo.save_config(cfg)
    jrepo = AgentJobRepository(filepath=str(tmp_path / "agent_jobs.json"))
    events = []
    cur_dt = [datetime(2026, 12, 9, 10, 50, 5)]

    j1 = jrepo.submit_pending_review("image", "Flow壁纸", summary="等网络")
    j2 = jrepo.register_job("sleep", "产品孵化", power_policy="none", cutoff_hhmm="10:00", now=datetime(2026, 12, 9, 9, 0))
    jrepo.finish_job(j2["id"], artifact_path="demo.html", summary="待打磨", outcome="pass", now=datetime(2026, 12, 9, 9, 30))

    # 1. 移入暂存区后 pending 归零，parked == 2
    assert jrepo.park_job(j1["id"], reason="网络环境待恢复", now=cur_dt[0]) is True
    assert jrepo.park_job(j2["id"], reason="还有细节待打磨", now=cur_dt[0]) is True
    counts = jrepo.get_counts(now=cur_dt[0])
    assert counts["pending"] == 0
    assert counts["parked"] == 2

    # 2. 即使到整 35m 巡检拍点（10:50），因 pending==0 彻底静音不弹窗打扰
    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        clock_fn=lambda: cur_dt[0],
        idle_fn=lambda: 300.0,
        locked_fn=lambda: True,
        eeg_listener=EegSentinelListener(enabled=False),
        mono_fn=lambda: 100.0,
        job_repository=jrepo,
    )
    sched.tick(1.0)
    assert [e for e in events if e[0] == "INBOX_DIGEST_PROMPT"] == []

    # 3. 禁止误把 running / resolved / canceled 工单 park；历史归档 > 100 条绝不误裁 parked
    j_run = jrepo.register_job("active", "运行中", power_policy="sleep", cutoff_hhmm="23:00", now=cur_dt[0])
    assert jrepo.park_job(j_run["id"], reason="不应生效", now=cur_dt[0]) is False
    j_can = jrepo.register_job("can", "取消单", power_policy="none", cutoff_hhmm="23:00", now=cur_dt[0])
    jrepo.cancel_job(j_can["id"], now=cur_dt[0])
    assert jrepo.park_job(j_can["id"], reason="不应生效") is False
    last_res_id = ""
    for i in range(95):
        tmp_j = jrepo.submit_pending_review("old", f"历史{i}", now=cur_dt[0])
        jrepo.resolve_job(tmp_j["id"], now=cur_dt[0])
        last_res_id = tmp_j["id"]
    assert jrepo.park_job(last_res_id, reason="不应生效") is False
    assert len(jrepo.list_jobs(now=cur_dt[0])["parked"]) == 2

    # 4. 新任务完工交卷 -> parked 绝不阻塞电源栅栏，且 unpark 回待批后不会复活旧电源策略
    jrepo.finish_job(j_run["id"], outcome="pass", now=cur_dt[0])
    action = jrepo.consume_ready_power_action(now=cur_dt[0])
    assert action is not None and action["mode"] == "sleep"
    assert jrepo.unpark_job(j1["id"], now=cur_dt[0]) is True
    assert jrepo.get_counts(now=cur_dt[0])["pending"] == 2  # j1 + j_run
    assert jrepo.consume_ready_power_action(now=cur_dt[0]) is None

    # 4.5 回归防漏防：同批未消费 A(sleep, pass) 与 B(blocked) 并存，手动 park B 必须同步否决同批 A 的自动休眠！
    t_b = datetime(2026, 12, 9, 22, 0, 0)
    ja = jrepo.register_job("batchA", "正常睡", power_policy="sleep", cutoff_hhmm="09:00", now=t_b)
    jb = jrepo.register_job("batchB", "遇阻毒丸", power_policy="sleep", cutoff_hhmm="09:00", now=t_b)
    jrepo.finish_job(ja["id"], outcome="pass", now=t_b)
    jrepo.finish_job(jb["id"], outcome="blocked", now=t_b)
    assert jrepo.park_job(jb["id"], reason="网络环境待恢复", now=t_b) is True
    assert jrepo.consume_ready_power_action(now=t_b) is None

    # 5. UI 交互冒烟：一键暂存与移回
    root = tk.Tk()
    root.withdraw()
    try:
        win = ReviewInboxWindow(parent=root, job_repo=jrepo)
        win.show()
        root.update_idletasks()
        win._park_job(j1["id"], "网络环境待恢复")
        assert jrepo.get_counts()["parked"] == 3
        win._unpark_job(j2["id"])
        assert jrepo.get_counts()["parked"] == 2
        win._close()
    finally:
        root.destroy()
