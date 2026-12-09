"""🐘 驯象人（/xunxiang）HTML 验收台生成器、8m 收束提醒与每整 35 分钟收件箱巡检单元测试。"""

import importlib.util
import json
import os
import subprocess
import sys
import tkinter as tk
from datetime import datetime

SRC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from core.job_store import AgentJobRepository
from core.memo_store import VoiceMemoRepository
from core.store import HabitRepository
from engine.scheduler import HealthScheduler, compute_inbox_digest_slot
from ui.review_inbox_window import dismiss_active_review_toast, show_review_inbox_toast

XUNXIANG_DIR = r"C:\Users\13410\.gemini\config\skills\xunxiang"
XUNXIANG_SCRIPTS = os.path.join(XUNXIANG_DIR, "scripts")


def _load_module(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
        self.stopped = 0

    def speak(self, text, **_kwargs):
        self.spoken.append(text)

    def stop(self):
        self.stopped += 1


def test_compute_inbox_digest_slot_exact_35min_boundaries():
    # 08:30 起每整 35 分钟拍点：08:30, 09:05, 09:40, 10:15, 10:50, 11:25... 到 20:30 前止
    assert compute_inbox_digest_slot(datetime(2026, 12, 9, 8, 29)) is None
    assert compute_inbox_digest_slot(datetime(2026, 12, 9, 8, 30)) == ("2026-12-09_0", "08:30")
    assert compute_inbox_digest_slot(datetime(2026, 12, 9, 9, 5)) == ("2026-12-09_1", "09:05")
    assert compute_inbox_digest_slot(datetime(2026, 12, 9, 10, 15)) == ("2026-12-09_3", "10:15")
    assert compute_inbox_digest_slot(datetime(2026, 12, 9, 10, 25)) is None
    assert compute_inbox_digest_slot(datetime(2026, 12, 9, 10, 50)) == ("2026-12-09_4", "10:50")
    # 20:30 脱屏茶氨酸宵禁起彻底安静，绝不打扰 21:00 颂钵助眠
    assert compute_inbox_digest_slot(datetime(2026, 12, 9, 20, 45), end_hhmm="20:30") is None
    assert compute_inbox_digest_slot(datetime(2026, 12, 9, 3, 0), end_hhmm="20:30") is None


def test_scheduler_35m_inbox_digest_silent_when_empty_and_yields_to_fullscreen_modals(tmp_path):
    hab_repo = HabitRepository(
        config_path=str(tmp_path / "config.json"),
        habit_path=str(tmp_path / "habits.json"),
    )
    job_repo = AgentJobRepository(filepath=str(tmp_path / "agent_jobs.json"))
    events = []
    cur_now = [datetime(2026, 12, 9, 10, 50, 5)]
    cur_mono = [100.0]
    cur_locked = [True]
    cur_idle = [300.0]

    sched = HealthScheduler(
        repository=hab_repo,
        ui_dispatcher=lambda et, p: events.append((et, p)),
        clock_fn=lambda: cur_now[0],
        idle_fn=lambda: cur_idle[0],
        locked_fn=lambda: cur_locked[0],
        eeg_listener=_DummyEeg(),
        mono_fn=lambda: cur_mono[0],
        job_repository=job_repo,
    )

    # 1. 10:50 整拍但收件箱为空 -> 完全静默不打扰
    sched.tick(1.0)
    assert [e for e in events if e[0] == "INBOX_DIGEST_PROMPT"] == []

    # 2. 11:05 有一项交付物静默进入收件箱（未到 11:25 整拍）-> 依然静默不打扰
    job = job_repo.register_job("demo", "HTML验收台", power_policy="none", now=datetime(2026, 12, 9, 10, 55))
    job_repo.finish_job(job["id"], outcome="pass", summary="已生成验收台", now=datetime(2026, 12, 9, 11, 5))
    cur_now[0] = datetime(2026, 12, 9, 11, 5, 10)
    cur_mono[0] += 6.0
    sched.tick(1.0)
    assert [e for e in events if e[0] == "INBOX_DIGEST_PROMPT"] == []

    # 3. 12:00 整拍恰逢 STRETCH_SESSION 同 tick 触发 -> 必须让路给全屏拉伸且不消费槽位！
    cur_locked[0] = False
    cur_idle[0] = 0.0
    sched._clear_away_tracking_locked()
    sched._last_wall_dt = datetime(2026, 12, 9, 11, 59, 59)
    sched.work_remaining_sec = 0.5
    cur_now[0] = datetime(2026, 12, 9, 12, 0, 3)
    cur_mono[0] += 6.0
    sched.tick(1.0)
    assert any(e[0] == "STRETCH_SESSION" for e in events)
    assert [e for e in events if e[0] == "INBOX_DIGEST_PROMPT"] == []

    # 4. 拉伸关闭后，仍在 12:00~12:02 窗口内 -> 立即补喊 1 次，且同槽不重复
    sched.active_modal = None
    cur_locked[0] = True
    cur_idle[0] = 300.0
    cur_now[0] = datetime(2026, 12, 9, 12, 1, 0)
    cur_mono[0] += 6.0
    sched.tick(1.0)
    digests = [e for e in events if e[0] == "INBOX_DIGEST_PROMPT"]
    assert len(digests) == 1
    assert digests[0][1]["pending_count"] == 1
    assert digests[0][1]["review_time"] == "12:00"

    cur_now[0] = datetime(2026, 12, 9, 12, 1, 15)
    cur_mono[0] += 6.0
    sched.tick(1.0)
    assert len([e for e in events if e[0] == "INBOX_DIGEST_PROMPT"]) == 1

    # 5. 配置为非法字符串也不崩溃（落到 12:35 整拍仍安全回退 35m 正常触发）
    sched.cfg["sleep"]["inbox_digest_interval_minutes"] = "bad_value"
    cur_now[0] = datetime(2026, 12, 9, 12, 35, 2)
    cur_mono[0] += 6.0
    sched.tick(1.0)
    assert len([e for e in events if e[0] == "INBOX_DIGEST_PROMPT"]) == 2


def test_digest_toast_ui_instantiates_and_dismisses_cleanly():
    voice = _DummyVoice()
    opened = []
    root = tk.Tk()
    root.withdraw()
    try:
        show_review_inbox_toast(
            parent=root,
            review_time="11:25",
            pending_count=2,
            top_titles=["[work_health] 驯象人验收台"],
            voice=voice,
            on_open_inbox=lambda: opened.append(True),
            is_digest=True,
            interval_minutes=35,
        )
        dismiss_active_review_toast()
    finally:
        dismiss_active_review_toast()
        root.destroy()


def test_render_review_workbench_security_and_malformed_input_resilience(tmp_path):
    render_mod = _load_module(
        "render_review_workbench",
        os.path.join(XUNXIANG_SCRIPTS, "render_review_workbench.py"),
    )
    spec_path = tmp_path / "spec.json"
    out_html = tmp_path / "验收台.html"
    spec = {
        "project": "a&b\n</script>\\",
        "title": "驯象人 <script>alert(1)</script> 冲刺",
        "outcome": "pass",
        "before_after": {
            "summary": "从即时打断升级为每整 35 分钟按需巡检",
            "text_diffs": [
                {"dimension": None, "before": "随时滴滴打断", "after": "每整35分钟有货才喊、没货闭嘴"}
            ],
            "image_pairs": [
                {"label": "UNC与XSS防护", "before_src": r"\\evil-host\share\leak.png", "after_src": "data:image/svg+xml,<svg/>"},
                {"label": "远程file防护", "before_src": "file://evil-host/a.png", "after_src": "javascript:alert(1)"},
            ],
        },
        "assets": [{"tag": "文档", "name": "demo.md", "size": "2 KB", "path": str(tmp_path / "demo.md")}],
        "checklist": [{"id": "c1", "label": "全量单测", "detail": "全绿", "auto_passed": True}],
        "xray_3lines": "单字符串也能优雅降级不按字符拆分",
    }
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    assert render_mod.main(["--spec", str(spec_path), "--out", str(out_html)]) == 0
    content = out_html.read_text(encoding="utf-8")
    assert "🔄 前后变化" in content
    assert "每整35分钟有货才喊、没货闭嘴" in content
    assert "<script>alert(1)</script>" not in content
    assert "evil-host" not in content
    assert "data:image/svg+xml" not in content
    assert "javascript:alert(1)" not in content
    assert "\\u003c/script\\u003e" in content
    assert "<div class='xray-card'>单字符串也能优雅降级不按字符拆分</div>" in content
    # 非法 JSON 文件返回退出码 2 而非 traceback
    assert render_mod.main(["--spec", str(tmp_path / "missing.json"), "--out", str(out_html)]) == 2


def test_xunxiang_timer_arm_cancel_non_utf8_and_skill_cli_contract(tmp_path):
    timer_cli = os.path.join(XUNXIANG_SCRIPTS, "xunxiang_timer.py")
    memo_file = str(tmp_path / "voice_memos.json")

    proc_arm = subprocess.run(
        [sys.executable, "-X", "utf8=0", timer_cli, "--file", memo_file, "arm", "--minutes", "8", "--topic", "   "],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
    )
    assert proc_arm.returncode == 0
    res = json.loads(proc_arm.stdout)
    assert res["ok"] is True
    mid = res["memo_id"]

    repo = VoiceMemoRepository(filepath=memo_file)
    items = repo.list_memos()
    assert len(items) == 1
    assert "当前讨论" in items[0]["title"]
    assert "只做目前阶段已经明确的内容" in items[0]["speak_text"]

    proc_cancel = subprocess.run(
        [sys.executable, "-X", "utf8=0", timer_cli, "--file", memo_file, "cancel", mid],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
    )
    assert proc_cancel.returncode == 0
    assert repo.list_memos() == []

    # 校验 SKILL.md 交卷指令与 nightwatch_job.py --job-id 契约一致
    skill_text = open(os.path.join(XUNXIANG_DIR, "SKILL.md"), encoding="utf-8").read()
    assert "finish --job-id" in skill_text
