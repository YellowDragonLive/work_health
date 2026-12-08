"""测试 Antigravity 全局保活脚本 src/ensure_running.py 的端口检测、节流与契约输出。"""

import socket

import ensure_running as er


def test_is_work_health_running_detects_bound_port():
    # 使用临时空闲端口验证 bind 探测逻辑（不碰真实 45678）
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    port = s.getsockname()[1]
    try:
        assert er.is_work_health_running("127.0.0.1", port) is True
    finally:
        s.close()
    assert er.is_work_health_running("127.0.0.1", port) is False


def test_handle_hook_payload_when_running_and_not_running(monkeypatch, tmp_path):
    stamp = str(tmp_path / "launch.ts")
    monkeypatch.setattr(er, "LAUNCH_STAMP_FILE", stamp)

    launched = []
    monkeypatch.setattr(er, "launch_work_health_silent", lambda: (launched.append(1), (True, "launched"))[1])

    # 1. 已在运行 -> 不拉起、返回空 JSON {}
    monkeypatch.setattr(er, "is_work_health_running", lambda: True)
    assert er.handle_hook_payload({"hookEventName": "PreInvocation", "invocationNum": 3}) == {}
    assert launched == []

    # 2. 未在运行 -> 拉起一次、返回 {}，且 10s 冷却期内第二次触发被节流不重复拉起
    monkeypatch.setattr(er, "is_work_health_running", lambda: False)
    assert er.handle_hook_payload({"hookEventName": "PreInvocation", "invocationNum": 4}) == {}
    assert len(launched) == 1
    assert er.handle_hook_payload({"hookEventName": "PreInvocation", "invocationNum": 5}) == {}
    assert len(launched) == 1


def test_handle_hook_payload_reports_launch_failure(monkeypatch, tmp_path):
    stamp = str(tmp_path / "launch_fail.ts")
    monkeypatch.setattr(er, "LAUNCH_STAMP_FILE", stamp)
    monkeypatch.setattr(er, "is_work_health_running", lambda: False)
    monkeypatch.setattr(er, "launch_work_health_silent", lambda: (False, "模拟解释器缺失"))

    res = er.handle_hook_payload({"hookEventName": "SessionStart"})
    assert "injectSteps" in res
    msg = res["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "模拟解释器缺失" in msg
