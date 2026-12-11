"""🐘 驯象人（/xunxiang）HTML 验收台生成器与总台 10m 全局单例沙漏单元测试。"""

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

from core.config import XUNXIANG_MASTER_MINUTES, XUNXIANG_MASTER_TIMER_ID
from core.job_store import AgentJobRepository
from core.memo_store import VoiceMemoRepository
from core.store import HabitRepository
from ui.review_inbox_window import (
    ReviewInboxWindow,
    open_review_inbox,
    refresh_active_inbox_if_open,
)

XUNXIANG_DIR = r"C:\Users\13410\.gemini\config\skills\riding"
XUNXIANG_SCRIPTS = os.path.join(XUNXIANG_DIR, "scripts")


def _load_module(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
        "xray_3lines": "单字符串触发防橡皮图章门禁拦截",
    }
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    # 现代 /riding 门禁：不足 3 句 xray_3lines 必须返回退出码 2 拒绝渲染
    assert render_mod.main(["--spec", str(spec_path), "--out", str(out_html)]) == 2

    spec["xray_3lines"] = [
        "动了哪块：验收台安全渲染与防橡皮图章门禁",
        "为什么这么动：防止空壳交卷与 XSS/UNC 泄漏",
        "以后坏了看哪：查看 render_review_workbench.py 退出码与输出 HTML",
    ]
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
    assert "动了哪块：验收台安全渲染与防橡皮图章门禁" in content
    # 非法 JSON 文件返回退出码 2 而非 traceback
    assert render_mod.main(["--spec", str(tmp_path / "missing.json"), "--out", str(out_html)]) == 2


def test_arm_singleton_memo_reuses_active_and_snoozed_and_rearms_after_expiry(tmp_path):
    repo = VoiceMemoRepository(filepath=str(tmp_path / "voice_memos.json"))

    # 1. 10:00 首次开启总台 10m 单例沙漏
    t0 = datetime(2026, 12, 9, 10, 0, 10)
    entry1, armed1 = repo.arm_singleton_memo(
        memo_id=XUNXIANG_MASTER_TIMER_ID,
        title="🐘 总台 10m 批阅发包沙漏",
        minutes=10,
        speak_text="总台 10 分钟时间到了",
        skip_if_active=True,
        now=t0,
    )
    assert armed1 is True
    assert entry1["id"] == XUNXIANG_MASTER_TIMER_ID
    assert entry1["trigger_at"] == "2026-12-09 10:10"

    # 2. 10:04 子仓 B 接入时复用原沙漏，绝不新建第二条也不续杯延长
    t1 = datetime(2026, 12, 9, 10, 4, 0)
    entry2, armed2 = repo.arm_singleton_memo(
        memo_id=XUNXIANG_MASTER_TIMER_ID,
        title="🐘 总台 10m 批阅发包沙漏（子仓B）",
        minutes=10,
        speak_text="不应覆盖",
        skip_if_active=True,
        now=t1,
    )
    assert armed2 is False
    assert entry2["trigger_at"] == "2026-12-09 10:10"
    assert len(repo.list_memos(include_archived=True)) == 1

    # 3. 10:10 到点响铃后用户推迟 5 分钟（snooze_until = 10:15:10）-> 期间仍判活且绝不被子仓覆盖
    due = repo.consume_due_memos(now=datetime(2026, 12, 9, 10, 10, 5))
    assert len(due) == 1
    snoozed = repo.snooze_memo(XUNXIANG_MASTER_TIMER_ID, minutes=5, now=datetime(2026, 12, 9, 10, 10, 10))
    assert snoozed is not None
    active_snoozed = repo.get_active_singleton_memo(
        XUNXIANG_MASTER_TIMER_ID, now=datetime(2026, 12, 9, 10, 12, 0)
    )
    assert active_snoozed is not None
    assert active_snoozed["effective_trigger_at"] == "2026-12-09 10:15"

    entry3, armed3 = repo.arm_singleton_memo(
        memo_id=XUNXIANG_MASTER_TIMER_ID,
        title="子仓C尝试覆盖",
        minutes=10,
        skip_if_active=True,
        now=datetime(2026, 12, 9, 10, 12, 0),
    )
    assert armed3 is False
    assert entry3["effective_trigger_at"] == "2026-12-09 10:15"

    # 4. 到期后（10:20）再次开启 -> 全新 10m 沙漏
    entry4, armed4 = repo.arm_singleton_memo(
        memo_id=XUNXIANG_MASTER_TIMER_ID,
        title="下一轮总台 10m",
        minutes=10,
        skip_if_active=True,
        now=datetime(2026, 12, 9, 10, 20, 0),
    )
    assert armed4 is True
    assert entry4["trigger_at"] == "2026-12-09 10:30"
    assert len(repo.list_memos(include_archived=True)) == 1

    # 5. 旧轮次浮窗携带旧 created_at 点知道了/推迟 -> 绝不误杀新一轮同 ID 单例！
    assert repo.mark_done(XUNXIANG_MASTER_TIMER_ID, expected_created_at=entry1["created_at"]) is None
    assert repo.snooze_memo(XUNXIANG_MASTER_TIMER_ID, minutes=5, expected_created_at=entry1["created_at"]) is None
    assert repo.get_active_singleton_memo(XUNXIANG_MASTER_TIMER_ID, now=datetime(2026, 12, 9, 10, 25, 0)) is not None

    # 6. 秒数进位边界（:29 不进位 vs :30 进位 +1m）+ fired/expired 后再次 arm
    repo.consume_due_memos(now=datetime(2026, 12, 9, 10, 30, 5))  # 变为 fired
    e29, a29 = repo.arm_singleton_memo(
        memo_id=XUNXIANG_MASTER_TIMER_ID, title="边界29", minutes=10,
        skip_if_active=True, now=datetime(2026, 12, 9, 11, 0, 29),
    )
    assert a29 is True and e29["trigger_at"] == "2026-12-09 11:10"
    repo.consume_due_memos(now=datetime(2026, 12, 9, 12, 30, 0))  # 超过宽限窗变为 expired
    e30, a30 = repo.arm_singleton_memo(
        memo_id=XUNXIANG_MASTER_TIMER_ID, title="边界30", minutes=10,
        skip_if_active=True, now=datetime(2026, 12, 9, 13, 0, 30),
    )
    assert a30 is True and e30["trigger_at"] == "2026-12-09 13:11"

    # 7. 超过 120 条已归档历史触发 _prune_unlocked 时，活跃单例绝不被误删
    for i in range(125):
        m = repo.add_memo(f"历史{i}", "2026-12-01 09:00", repeat="once", now=datetime(2026, 12, 1, 8, 0))
        repo.mark_done(m["id"], now=datetime(2026, 12, 1, 9, 5))
    assert repo.get_active_singleton_memo(XUNXIANG_MASTER_TIMER_ID, now=datetime(2026, 12, 9, 13, 5, 0)) is not None


def test_review_inbox_master_timer_button_arm_and_cancel(tmp_path):
    job_repo = AgentJobRepository(filepath=str(tmp_path / "agent_jobs.json"))
    memo_repo = VoiceMemoRepository(filepath=str(tmp_path / "voice_memos.json"))
    changed_hits = []
    root = tk.Tk()
    root.withdraw()
    inbox = None
    try:
        # 先以 memo_repo=None 打开，再二次调用补挂 memo_repo，验证单例复用补注生效
        inbox = open_review_inbox(parent=root, job_repo=job_repo, memo_repo=None)
        assert inbox.memo_repo is None
        inbox2 = open_review_inbox(
            parent=root,
            job_repo=job_repo,
            on_changed=lambda: changed_hits.append(True),
            memo_repo=memo_repo,
        )
        assert inbox2 is inbox
        assert isinstance(inbox, ReviewInboxWindow)
        assert inbox.memo_repo is memo_repo
        assert inbox._get_active_master_timer() is None

        inbox._arm_master_timer()
        active = memo_repo.get_active_singleton_memo(XUNXIANG_MASTER_TIMER_ID)
        assert active is not None
        assert inbox._get_active_master_timer() is not None
        refresh_active_inbox_if_open()

        inbox._cancel_master_timer()
        assert memo_repo.get_active_singleton_memo(XUNXIANG_MASTER_TIMER_ID) is None
        assert inbox._get_active_master_timer() is None
        assert len(changed_hits) == 2
    finally:
        if inbox is not None:
            inbox._close()
        root.destroy()


def test_work_health_app_tray_menu_syncs_on_external_cli_change(tmp_path):
    from main import WorkHealthApp

    hab_repo = HabitRepository(
        config_path=str(tmp_path / "config.json"),
        habit_path=str(tmp_path / "habits.json"),
    )
    app = WorkHealthApp(repository=hab_repo, test_mode=True)

    class _FakeTray:
        def __init__(self):
            self.updates = 0

        def update_menu(self):
            self.updates += 1

    fake_tray = _FakeTray()
    app.tray_icon = fake_tray
    try:
        # 首次初始化基准签名
        app._last_tray_sync_mono = -10.0
        app._poll_external_tray_sync()
        assert fake_tray.updates == 0
        assert "开启总台" in app._format_xunxiang_timer_label()

        # 外部子仓写入总台 10m 单例 -> 心跳立即触发 update_menu() 且菜单文案切为运行中
        app.scheduler.memo_repo.arm_singleton_memo(
            memo_id=XUNXIANG_MASTER_TIMER_ID,
            title="外部子仓开启",
            minutes=10,
            skip_if_active=True,
        )
        app._last_tray_sync_mono = -10.0
        app._poll_external_tray_sync()
        assert fake_tray.updates == 1
        assert "结束总台" in app._format_xunxiang_timer_label()
        assert app._is_xunxiang_master_timer_active() is True

        # 销账后再次同步触发 update_menu()
        app.scheduler.memo_repo.delete_memo(XUNXIANG_MASTER_TIMER_ID)
        app._last_tray_sync_mono = -10.0
        app._poll_external_tray_sync()
        assert fake_tray.updates == 2
        assert "开启总台" in app._format_xunxiang_timer_label()

        # 验证瘦身后托盘主菜单严格精简为 ≤ 10 项非分隔项 + 折叠高级设置子菜单
        menu = app._build_tray_menu()
        top_items = [it for it in menu.items if it.text != "- - - -" and it.text]
        assert len(top_items) <= 10
        assert any("音频与高级设置" in str(it.text) and it.submenu is not None for it in top_items)
    finally:
        app.scheduler.stop()
        app.voice.shutdown()
        app.bgm.stop()


def test_xunxiang_timer_arm_cancel_non_utf8_and_skill_cli_contract(tmp_path):
    from core.config import PROJECT_ROOT, SRC_DIR

    timer_cli = os.path.join(XUNXIANG_SCRIPTS, "xunxiang_timer.py")
    memo_file = str(tmp_path / "voice_memos.json")
    bridge_env = {**os.environ, "WORK_HEALTH_ROOT": PROJECT_ROOT, "WORK_HEALTH_SRC": SRC_DIR}

    # 1. 子仓 A 首次接入总台 10m 单例沙漏
    proc_arm1 = subprocess.run(
        [sys.executable, "-X", "utf8=0", timer_cli, "--file", memo_file, "arm", "--topic", "子仓A"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, env=bridge_env,
    )
    assert proc_arm1.returncode == 0
    res1 = json.loads(proc_arm1.stdout)
    assert res1["ok"] is True
    assert res1["memo_id"] == XUNXIANG_MASTER_TIMER_ID
    assert res1["newly_armed"] is True
    assert res1["reused"] is False

    # 2. 子仓 B 紧接着接入 -> 必须复用原单例，绝不新建第二条闹钟、绝不篡改原到期时间
    proc_arm2 = subprocess.run(
        [sys.executable, "-X", "utf8=0", timer_cli, "--file", memo_file, "arm", "--minutes", "5", "--topic", "子仓B"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, env=bridge_env,
    )
    assert proc_arm2.returncode == 0
    res2 = json.loads(proc_arm2.stdout)
    assert res2["ok"] is True
    assert res2["memo_id"] == XUNXIANG_MASTER_TIMER_ID
    assert res2["newly_armed"] is False
    assert res2["reused"] is True
    assert res2["trigger_at"] == res1["trigger_at"]

    repo = VoiceMemoRepository(filepath=memo_file)
    items = repo.list_memos()
    assert len(items) == 1
    assert f"总台 {XUNXIANG_MASTER_MINUTES}m" in items[0]["title"]
    assert "只做目前阶段已经明确的内容" in items[0]["speak_text"]

    # 3. --force-reset 可显式重置总台沙漏
    proc_reset = subprocess.run(
        [sys.executable, "-X", "utf8=0", timer_cli, "--file", memo_file, "arm", "--force-reset", "--topic", "   "],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, env=bridge_env,
    )
    assert proc_reset.returncode == 0
    res3 = json.loads(proc_reset.stdout)
    assert res3["newly_armed"] is True
    assert len(repo.list_memos()) == 1

    # 4. 无参数 cancel 默认销账总台唯一沙漏；重复销账幂等返回 0；未知非单例 ID 返回 1
    proc_cancel = subprocess.run(
        [sys.executable, "-X", "utf8=0", timer_cli, "--file", memo_file, "cancel"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, env=bridge_env,
    )
    assert proc_cancel.returncode == 0
    assert json.loads(proc_cancel.stdout)["deleted"] is True
    assert repo.list_memos() == []

    proc_cancel_again = subprocess.run(
        [sys.executable, "-X", "utf8=0", timer_cli, "--file", memo_file, "cancel"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, env=bridge_env,
    )
    assert proc_cancel_again.returncode == 0
    assert json.loads(proc_cancel_again.stdout)["already_absent"] is True

    proc_cancel_unknown = subprocess.run(
        [sys.executable, "-X", "utf8=0", timer_cli, "--file", memo_file, "cancel", "memo_unknown_999"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, env=bridge_env,
    )
    assert proc_cancel_unknown.returncode == 1

    # 5. 校验现代 riding v1.6 SKILL.md 与 runtime_bridges.py 交卷及总台 10m 单例契约一致
    skill_text = open(os.path.join(XUNXIANG_DIR, "SKILL.md"), encoding="utf-8").read()
    assert "finish --job-id" in skill_text
    assert "riding_preflight.py" in skill_text
    assert "RHYTHM_POLICY" in skill_text
    assert "INTENT_MAP" in skill_text
    bridge_text = open(os.path.join(XUNXIANG_SCRIPTS, "preflight_engine", "runtime_bridges.py"), encoding="utf-8").read()
    assert XUNXIANG_MASTER_TIMER_ID in bridge_text or "XUNXIANG_MASTER_TIMER_ID" in bridge_text
