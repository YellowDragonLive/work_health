"""针对 core.eeg_bridge 与 HealthScheduler 脑电佩戴接管/摘下解耦机制的集成测试。

所有 UDP 监听均绑定 port=0（系统随机空闲端口），绝不抢占本机 9199 生产端口。
"""

import json
import os
import socket
import struct
import threading
import time
from datetime import date, datetime

from core.eeg_bridge import (
    EegSentinelListener,
    _send_ws_text_once,
    get_recent_eeg_retrospective,
    notify_eeg_sentinel,
    query_eeg_sentinel_status,
    read_recent_eeg_telemetry,
    read_today_eeg_summary,
)
from core.store import HabitRepository
from engine.scheduler import HealthScheduler


def _make_repo(tmp_path) -> HabitRepository:
    repo = HabitRepository(
        config_path=os.path.join(tmp_path, "config.json"),
        habit_path=os.path.join(tmp_path, "habit_data.json"),
        health_path=os.path.join(tmp_path, "health_data.json"),
        journal_path=os.path.join(tmp_path, "journal_data.json"),
        life_game_path=os.path.join(tmp_path, "life_game.json"),
    )
    # 隔离测试端口与临时 sdk_root，确保单测绝不向运行中的生产端口 9198/9090 发包
    cfg = repo.load_config()
    cfg["eeg"]["ctrl_port"] = 1
    cfg["eeg"]["ws_port"] = 1
    cfg["eeg"]["sdk_root"] = str(tmp_path)
    repo.save_config(cfg)
    return repo


def _send_udp(port: int, payload: dict) -> None:
    data = json.dumps(payload).encode("utf-8")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.sendto(data, ("127.0.0.1", port))
    # 给本机环回内核缓冲区极短时间入队
    time.sleep(0.02)


def _bound_port(listener: EegSentinelListener) -> int:
    assert listener._sock is not None
    return int(listener._sock.getsockname()[1])


def test_eeg_listener_wearing_vs_away_and_stale_timeout():
    listener = EegSentinelListener(host="127.0.0.1", port=0, stale_timeout_sec=0.15, enabled=True)
    try:
        port = _bound_port(listener)

        # 初始无包：离线
        st0 = listener.get_live_status()
        assert st0["online"] is False
        assert st0["wearing_active"] is False

        # 1. 收到 flow_green 佩戴数据包 -> online=True, wearing_active=True
        _send_udp(port, {"v": 1, "state": "flow_green", "strain": 31.4, "bucket_pct": 8.0})
        listener.poll()
        st1 = listener.get_live_status()
        assert st1["online"] is True
        assert st1["wearing_active"] is True
        assert st1["state"] == "flow_green"
        assert st1["strain"] == 31.4

        # 2. 摘下头环 -> state="away" -> online=True 但 wearing_active=False（彻底解耦）
        _send_udp(port, {"v": 1, "state": "away", "strain": 0.0, "bucket_pct": 0.0})
        listener.poll()
        st2 = listener.get_live_status()
        assert st2["online"] is True
        assert st2["wearing_active"] is False
        assert st2["state"] == "away"

        # 3. 哨兵未启动 -> state="idle" -> wearing_active=False
        _send_udp(port, {"v": 1, "state": "idle", "strain": 0.0, "bucket_pct": 0.0})
        listener.poll()
        st3 = listener.get_live_status()
        assert st3["online"] is True
        assert st3["wearing_active"] is False

        # 4. 超时无新包 -> 降级为离线
        time.sleep(0.2)
        st4 = listener.get_live_status()
        assert st4["online"] is False
        assert st4["wearing_active"] is False
        assert st4["state"] == "offline"

        # 5. 热关闭开关 -> 立即释放 socket 且状态离线
        listener.set_enabled(False)
        assert listener._sock is None
        assert listener.get_live_status()["online"] is False
    finally:
        listener.close()


def test_scheduler_flow_green_defer_and_hard_cap(tmp_path):
    repo = _make_repo(tmp_path)
    events = []
    cur_dt = [datetime(2026, 12, 4, 10, 0, 0)]
    idle_val = [0.2]  # 正在打字

    listener = EegSentinelListener(host="127.0.0.1", port=0, stale_timeout_sec=10.0, enabled=True)
    try:
        port = _bound_port(listener)
        sched = HealthScheduler(
            repository=repo,
            ui_dispatcher=lambda et, pl: events.append((et, pl)),
            test_mode=False,
            clock_fn=lambda: cur_dt[0],
            idle_fn=lambda: idle_val[0],
            locked_fn=lambda: False,
            eeg_listener=listener,
        )

        # 佩戴头环且处于低紧绷绿区心流
        _send_udp(port, {"v": 1, "state": "flow_green", "strain": 28.0, "bucket_pct": 5.0})

        # 常规 35 分钟走完 -> 应被绿区心流柔性顺延，不打断！
        sched.tick(sched.work_total_sec + 1.0)
        assert len(events) == 0

        # 顺延 600 秒（仍在 900s 上限内）-> 继续不打断
        sched.tick(600.0)
        assert len(events) == 0

        # 再顺延 305 秒（达到 900s 硬上限，但用户仍在打字 idle=0.2s < 2.5s）-> 等待自然停顿点
        sched.tick(305.0)
        assert len(events) == 0

        # 用户敲完回车停顿 3.0s -> 立刻触发常规拉伸弹窗
        idle_val[0] = 3.0
        sched.tick(1.0)
        assert len(events) == 1
        assert events[0][0] == "STRETCH_SESSION"
        assert events[0][1].get("is_eeg_firefight", False) is False
    finally:
        listener.close()


def test_scheduler_away_decouples_back_to_regular_timer(tmp_path):
    repo = _make_repo(tmp_path)
    events = []
    cur_dt = [datetime(2026, 12, 4, 10, 30, 0)]

    listener = EegSentinelListener(host="127.0.0.1", port=0, stale_timeout_sec=10.0, enabled=True)
    try:
        port = _bound_port(listener)
        sched = HealthScheduler(
            repository=repo,
            ui_dispatcher=lambda et, pl: events.append((et, pl)),
            test_mode=False,
            clock_fn=lambda: cur_dt[0],
            idle_fn=lambda: 0.0,  # 持续打字，常规模式不受 2.5s 门控阻塞
            locked_fn=lambda: False,
            eeg_listener=listener,
        )

        # 先在佩戴绿区顺延一段时间
        _send_udp(port, {"v": 1, "state": "flow_green", "strain": 25.0, "bucket_pct": 0.0})
        sched.tick(sched.work_total_sec + 10.0)
        assert len(events) == 0

        # 摘下头环 -> state="away" -> 立即解耦退回常规计时，不再顺延
        _send_udp(port, {"v": 1, "state": "away", "strain": 0.0, "bucket_pct": 0.0})
        sched.tick(1.0)
        assert len(events) == 1
        assert events[0][0] == "STRETCH_SESSION"
        assert events[0][1].get("is_eeg_firefight", False) is False
    finally:
        listener.close()


def test_scheduler_cooling_recovery_triggers_firefight_immediately(tmp_path):
    repo = _make_repo(tmp_path)
    events = []
    cur_dt = [datetime(2026, 12, 4, 14, 0, 0)]

    listener = EegSentinelListener(host="127.0.0.1", port=0, stale_timeout_sec=10.0, enabled=True)
    try:
        port = _bound_port(listener)
        sched = HealthScheduler(
            repository=repo,
            ui_dispatcher=lambda et, pl: events.append((et, pl)),
            test_mode=False,
            clock_fn=lambda: cur_dt[0],
            idle_fn=lambda: 0.0,
            locked_fn=lambda: False,
            eeg_listener=listener,
        )

        # 刚坐下 5 分钟，远未到 35 分钟常规拉伸
        sched.tick(300.0)
        assert len(events) == 0

        # 脑电哨兵触发热反应红灯熔断 -> 立即切入物理灭火语音领做
        _send_udp(port, {"v": 1, "state": "cooling_recovery", "strain": 84.5, "bucket_pct": 100.0})
        sched.tick(1.0)
        assert len(events) == 1
        assert events[0][0] == "STRETCH_SESSION"
        assert events[0][1]["is_eeg_firefight"] is True
        assert events[0][1]["routine"]["id"] == "eeg_cooling_firefight"

        # 手动完成并销假后，60s 冷却锁期内即使仍是红灯包也不重复弹窗
        sched.on_stretch_finished(completed=True, routine_id="eeg_cooling_firefight")
        _send_udp(port, {"v": 1, "state": "cooling_recovery", "strain": 70.0, "bucket_pct": 80.0})
        sched.tick(1.0)
        assert len(events) == 1
    finally:
        listener.close()


def test_read_today_eeg_summary_parsing(tmp_path):
    sentinel_dir = os.path.join(tmp_path, "sessions", "sentinel")
    os.makedirs(sentinel_dir, exist_ok=True)

    jsonl_path = os.path.join(sentinel_dir, "jitai_20261204.jsonl")
    lines = [
        json.dumps({"event": "micro_cue", "ts": 1}),
        json.dumps({"event": "micro_cue", "ts": 2}),
        json.dumps({"event": "hard_break_triggered", "ts": 3}),
        json.dumps({"event": "hard_break_recovered", "recovery_sec": 95.0}),
        json.dumps({"event": "hard_break_triggered", "ts": 4}),
        json.dumps({"event": "hard_break_recovered", "recovery_sec": 125.0}),
        "{broken_json_line",
    ]
    with open(jsonl_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    history_path = os.path.join(tmp_path, "sessions", "history_index.json")
    history = [
        {"timestamp": "2026/12/4 06:12:49", "duration_sec": 600},
        {"timestamp": "2026/12/04 14:20:00", "duration_sec": 300},
        {"timestamp": "2026/12/3 21:00:00", "duration_sec": 900},  # 昨日，不应计入
        {"timestamp": "2026/12/40 10:00:00", "duration_sec": 900},  # 异常前缀，不应误匹配
    ]
    with open(history_path, "w", encoding="utf-8") as fh:
        json.dump(history, fh)

    res = read_today_eeg_summary(sdk_root=str(tmp_path), target_date=date(2026, 12, 4))
    assert res["micro_cues"] == 2
    assert res["hard_breaks"] == 2
    assert res["recovered_breaks"] == 2
    assert res["avg_recovery_sec"] == 110.0
    assert res["nfb_count"] == 2
    assert res["nfb_minutes"] == 15


def test_firefight_cooldown_after_180s_finish_and_snooze(tmp_path):
    """回归测试（阻断项 1）：180s 灭火结束（无论完成/超时）或推迟后均不秒级死循环重弹。"""
    repo = _make_repo(tmp_path)
    events = []
    cur_dt = [datetime(2026, 12, 4, 14, 0, 0)]
    mono_val = [1000.0]

    listener = EegSentinelListener(host="127.0.0.1", port=0, stale_timeout_sec=10.0, enabled=True)
    try:
        port = _bound_port(listener)
        sched = HealthScheduler(
            repository=repo,
            ui_dispatcher=lambda et, pl: events.append((et, pl)),
            test_mode=False,
            clock_fn=lambda: cur_dt[0],
            idle_fn=lambda: 0.0,
            locked_fn=lambda: False,
            eeg_listener=listener,
            mono_fn=lambda: mono_val[0],
        )

        # 触发第 1 次红灯灭火
        _send_udp(port, {"v": 1, "state": "cooling_recovery", "strain": 85.0, "bucket_pct": 100.0})
        sched.tick(1.0)
        assert len(events) == 1

        # 模拟用户做了整整 185 秒物理灭火后点击完成（早期的 60s 冷却早已过去）
        mono_val[0] += 185.0
        sched.on_stretch_finished(completed=False, routine_id="eeg_cooling_firefight")

        # 刚结束 5 秒内仍收到红灯包，必须被结束时刻重设的 60s 冷却锁挡住，不得死循环重弹
        mono_val[0] += 5.0
        _send_udp(port, {"v": 1, "state": "cooling_recovery", "strain": 82.0, "bucket_pct": 95.0})
        sched.tick(1.0)
        assert len(events) == 1

        # 满 60 秒后冷却解除，可正常再次触发
        mono_val[0] += 60.0
        _send_udp(port, {"v": 1, "state": "cooling_recovery", "strain": 82.0, "bucket_pct": 95.0})
        sched.tick(1.0)
        assert len(events) == 2

        # 用户按 Esc 短暂放行 60s，在 45s 时不得无视放行强弹；通过预告胶囊推迟 5 分钟在 200s 时也不强弹
        sched.on_stretch_snoozed()
        mono_val[0] += 45.0
        _send_udp(port, {"v": 1, "state": "cooling_recovery", "strain": 80.0, "bucket_pct": 90.0})
        sched.tick(1.0)
        assert len(events) == 2

        sched.on_stretch_pre_alert_snoozed()
        mono_val[0] += 200.0
        _send_udp(port, {"v": 1, "state": "cooling_recovery", "strain": 80.0, "bucket_pct": 90.0})
        sched.tick(1.0)
        assert len(events) == 2
    finally:
        listener.close()


def test_strain_amber_only_waits_25s_pause_not_900s_flow_defer(tmp_path):
    """回归测试（阻断项 2）：非深心流态（strain_amber）持续敲字最多只等 25s 自然停顿，不误享 900s 顺延。"""
    repo = _make_repo(tmp_path)
    events = []
    cur_dt = [datetime(2026, 12, 4, 11, 0, 0)]

    listener = EegSentinelListener(host="127.0.0.1", port=0, stale_timeout_sec=10.0, enabled=True)
    try:
        port = _bound_port(listener)
        sched = HealthScheduler(
            repository=repo,
            ui_dispatcher=lambda et, pl: events.append((et, pl)),
            test_mode=False,
            clock_fn=lambda: cur_dt[0],
            idle_fn=lambda: 0.2,  # 持续敲字
            locked_fn=lambda: False,
            eeg_listener=listener,
        )

        _send_udp(port, {"v": 1, "state": "strain_amber", "strain": 58.0, "bucket_pct": 45.0})
        # 走完 35 分钟 + 10 秒：仍在 25s 自然停顿窗口内，暂不打断
        sched.tick(sched.work_total_sec + 10.0)
        assert len(events) == 0

        # 再过 20 秒（累计等待 30s > 25s）：必须立刻触发拉伸，不能顺延到 900s
        sched.tick(20.0)
        assert len(events) == 1
        assert events[0][0] == "STRETCH_SESSION"
    finally:
        listener.close()


def test_ws_text_once_graceful_close_and_malformed_udp_safety():
    """回归测试（阻断项 3 + 畸形 UDP 容错）：验证 RFC 6455 掩码文本帧 + Close 帧优雅握手。"""
    received = []
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    ws_port = srv.getsockname()[1]

    def _mock_ws_server() -> None:
        conn, _ = srv.accept()
        try:
            conn.settimeout(2.0)
            req = conn.recv(2048)
            assert b"Upgrade: websocket" in req
            conn.sendall(
                b"HTTP/1.1 101 Switching Protocols\r\n"
                b"Upgrade: websocket\r\n"
                b"Connection: Upgrade\r\n\r\n"
            )
            raw = b""
            while True:
                chunk = conn.recv(1024)
                if not chunk:
                    break
                raw += chunk
            received.append(raw)
        finally:
            conn.close()
            srv.close()

    t = threading.Thread(target=_mock_ws_server, daemon=True)
    t.start()

    ok = _send_ws_text_once("0.0.0.0", ws_port, json.dumps({"cmd": "jitai_ack_break"}))
    t.join(timeout=2.0)
    assert ok is True
    assert len(received) == 1

    # 解析首帧（Text 0x81）与尾帧（Close 0x88）
    buf = received[0]
    assert buf[0] == 0x81
    plen = buf[1] & 0x7F
    mask = buf[2:6]
    decoded = bytes(b ^ mask[i % 4] for i, b in enumerate(buf[6 : 6 + plen]))
    assert json.loads(decoded.decode("utf-8")) == {"cmd": "jitai_ack_break"}
    rest = buf[6 + plen :]
    assert len(rest) >= 8 and rest[0] == 0x88
    cmask = rest[2:6]
    close_code = struct.unpack("!H", bytes(b ^ cmask[i % 4] for i, b in enumerate(rest[6:8])))[0]
    assert close_code == 1000

    # 验证畸形 strain/bucket_pct 字段不会导致 get_live_status 抛错
    listener = EegSentinelListener(host="127.0.0.1", port=0, stale_timeout_sec=5.0, enabled=True)
    try:
        uport = _bound_port(listener)
        _send_udp(uport, {"v": 1, "state": "flow_green", "strain": "N/A", "bucket_pct": None})
        listener.poll()
        st = listener.get_live_status()
        assert st["wearing_active"] is True
        assert st["strain"] == 0.0
        assert st["bucket_pct"] == 0.0
    finally:
        listener.close()


def test_udp_9198_snooze_ack_and_status_query(tmp_path):
    """验证弹窗推迟 5 分钟、灭火销假与 15 分钟快照查询均通过 UDP 控制口（9198 协议）打通。"""
    ctrl_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ctrl_sock.bind(("127.0.0.1", 0))
    ctrl_sock.settimeout(1.5)
    ctrl_port = int(ctrl_sock.getsockname()[1])

    received_cmds = []

    def _mock_ctrl_daemon() -> None:
        try:
            for _ in range(4):
                raw, addr = ctrl_sock.recvfrom(4096)
                req = json.loads(raw.decode("utf-8"))
                received_cmds.append(req)
                if req.get("cmd") == "status":
                    resp = {
                        "ble_state": "connected",
                        "ble_active": True,
                        "sqi_af8": 97.5,
                        "yielded": False,
                        "state": "flow_green",
                        "strain_score": 32.0,
                        "bucket_pct": 6.0,
                        "dominant_cause": "平稳心流",
                        "telemetry": {
                            "window_minutes": 15.0,
                            "sample_count": 6,
                            "worn_seconds": 60.0,
                            "mean_sqi": 96.0,
                            "motion_active_pct": 12.0,
                            "mean_alpha": 22.5,
                            "mean_beta": 15.0,
                            "mean_gamma": 2.8,
                            "mean_calm_ratio": 1.5,
                            "mean_strain": 33.0,
                            "start_strain": 40.0,
                            "end_strain": 28.0,
                            "peak_strain": 45.0,
                            "minute_timeline": [],
                        },
                    }
                    ctrl_sock.sendto(json.dumps(resp).encode("utf-8"), addr)
        finally:
            ctrl_sock.close()

    t = threading.Thread(target=_mock_ctrl_daemon, daemon=True)
    t.start()

    repo = _make_repo(tmp_path)
    cfg = repo.load_config()
    cfg["eeg"]["ctrl_port"] = ctrl_port
    cfg["eeg"]["sdk_root"] = str(tmp_path)
    repo.save_config(cfg)

    events = []
    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda et, pl: events.append((et, pl)),
        test_mode=False,
        clock_fn=lambda: datetime(2026, 12, 4, 15, 0, 0),
        idle_fn=lambda: 0.0,
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )

    # 1. 全屏 Esc 短暂紧急操作 60s -> 发送 {"cmd": "snooze", "minutes": 1}；预告胶囊推迟 5m -> 发送 minutes=5
    sched.on_stretch_snoozed()
    sched.on_stretch_pre_alert_snoozed()
    # 2. 完成物理灭火 -> 首选 UDP 发送 {"cmd": "ack_break"}
    sched.on_stretch_finished(completed=True, routine_id="eeg_cooling_firefight")
    # 3. 实时查询 15 分钟快照 -> 发送 {"cmd": "status", "minutes": 15.0} 并收包
    live = query_eeg_sentinel_status(minutes=15.0, host="127.0.0.1", ctrl_port=ctrl_port, timeout=1.0)

    t.join(timeout=2.0)
    assert live is not None
    assert live["ble_state"] == "connected"
    assert live["telemetry"]["end_strain"] == 28.0
    assert any(c.get("cmd") == "snooze" and c.get("minutes") == 1 for c in received_cmds)
    assert any(c.get("cmd") == "snooze" and c.get("minutes") == 5 for c in received_cmds)
    assert any(c.get("cmd") == "ack_break" for c in received_cmds)
    assert any(c.get("cmd") == "status" and c.get("minutes") == 15.0 for c in received_cmds)


def test_read_recent_eeg_telemetry_15m_retrospective(tmp_path):
    """验证离线纯标准库读取 telemetry_YYYYMMDD.jsonl 的 15 分钟窗过滤、体动占比与逐分钟切片。"""
    sentinel_dir = os.path.join(tmp_path, "sessions", "sentinel")
    os.makedirs(sentinel_dir, exist_ok=True)

    now_epoch = time.mktime((2026, 12, 4, 16, 50, 0, 0, 0, -1))
    day_str = time.strftime("%Y%m%d", time.localtime(now_epoch))
    fpath = os.path.join(sentinel_dir, f"telemetry_{day_str}.jsonl")

    records = [
        # 20 分钟前（超过 15m 窗口，应被过滤掉）
        {
            "ts": "2026-12-04 16:30:00",
            "epoch": now_epoch - 1200.0,
            "state": "strain_amber",
            "sqi": 95.0,
            "valid_pct": 100.0,
            "motion_pct": 0.0,
            "alpha": 10.0,
            "beta": 30.0,
            "gamma": 9.0,
            "calm_ratio": 0.33,
            "strain": 99.0,
        },
        # 10 分钟前：刚起身摇摆拉伸（高体动 motion_pct=60）
        {
            "ts": "2026-12-04 16:40:10",
            "epoch": now_epoch - 590.0,
            "state": "flow_green",
            "sqi": 92.0,
            "valid_pct": 80.0,
            "motion_pct": 60.0,
            "alpha": 20.0,
            "beta": 20.0,
            "gamma": 4.0,
            "calm_ratio": 1.0,
            "strain": 62.0,
        },
        # 5 分钟前：静坐听歌放松（低体动、高松弛比）
        {
            "ts": "2026-12-04 16:45:10",
            "epoch": now_epoch - 290.0,
            "state": "flow_green",
            "sqi": 98.0,
            "valid_pct": 100.0,
            "motion_pct": 10.0,
            "alpha": 30.0,
            "beta": 15.0,
            "gamma": 2.0,
            "calm_ratio": 2.0,
            "strain": 30.0,
        },
        # 2 分钟前：短暂未佩戴（valid_pct=0，不应拉偏 strain/alpha 均值）
        {
            "ts": "2026-12-04 16:48:10",
            "epoch": now_epoch - 110.0,
            "state": "away",
            "sqi": 10.0,
            "valid_pct": 0.0,
            "motion_pct": 0.0,
            "alpha": 0.0,
            "beta": 0.0,
            "gamma": 0.0,
            "calm_ratio": 0.0,
            "strain": 0.0,
        },
    ]
    with open(fpath, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")

    res = read_recent_eeg_telemetry(sdk_root=str(tmp_path), minutes=15.0, now_epoch=now_epoch)
    assert res["sample_count"] == 3
    assert res["worn_seconds"] == 20.0  # 2 条 valid_pct >= 30 的 10s 帧
    assert res["start_strain"] == 62.0
    assert res["end_strain"] == 30.0
    assert res["peak_strain"] == 62.0
    assert res["mean_strain"] == 46.0
    assert res["mean_alpha"] == 25.0
    assert res["mean_calm_ratio"] == 1.5
    assert len(res["minute_timeline"]) == 3
    assert res["minute_timeline"][0]["minute"] == "16:40"
    assert res["minute_timeline"][1]["minute"] == "16:45"

    # 验证统一入口在离线回退模式下能正常工作
    fallback_res = get_recent_eeg_retrospective(
        sdk_root=str(tmp_path),
        minutes=15.0,
        ctrl_port=1,  # 不可达端口
        prefer_live=False,
    )
    assert isinstance(fallback_res, dict)
    assert "minute_timeline" in fallback_res
    assert notify_eeg_sentinel("noop", ctrl_port=1) in (True, False)


def test_corrupt_utf8_nan_telemetry_and_bad_port_never_locks_modal(tmp_path):
    """回归测试（阻断项 1 & 2）：坏 UTF-8 截断字节、NaN 遥测及越界端口绝不击穿或锁死调度器。"""
    sentinel_dir = os.path.join(tmp_path, "sessions", "sentinel")
    os.makedirs(sentinel_dir, exist_ok=True)
    now_epoch = time.mktime((2026, 12, 4, 20, 0, 0, 0, 0, -1))
    day_str = time.strftime("%Y%m%d", time.localtime(now_epoch))
    fpath = os.path.join(sentinel_dir, f"telemetry_{day_str}.jsonl")

    valid_line = json.dumps(
        {
            "ts": "2026-12-04 19:58:10",
            "epoch": now_epoch - 110.0,
            "state": "flow_green",
            "sqi": 95.0,
            "valid_pct": 100.0,
            "motion_pct": 5.0,
            "alpha": 24.0,
            "beta": 12.0,
            "gamma": 2.5,
            "calm_ratio": 2.0,
            "strain": float("nan"),  # NaN 不得污染均值
        }
    ).encode("utf-8")
    # 末尾写入非法半截 UTF-8 字节序列
    with open(fpath, "wb") as fh:
        fh.write(valid_line + b"\n" + b'{"ts":"2026-12-04 19:59:10","cause":"\xe4\xb8\n')

    res = read_recent_eeg_telemetry(sdk_root=str(tmp_path), minutes=15.0, now_epoch=now_epoch)
    assert res["sample_count"] == 1
    assert res["mean_strain"] == 0.0  # NaN 已安全归零
    assert notify_eeg_sentinel("snooze", ctrl_port=70000, minutes=5) is False
    assert query_eeg_sentinel_status(ctrl_port=-1) is None

    # 越界端口配置下，on_stretch_snoozed 必须依然安全释放 active_modal
    repo = _make_repo(tmp_path)
    cfg = repo.load_config()
    cfg["eeg"]["ctrl_port"] = 70000
    repo.save_config(cfg)
    sched = HealthScheduler(
        repository=repo,
        ui_dispatcher=lambda _et, _pl: None,
        test_mode=False,
        clock_fn=lambda: datetime(2026, 12, 4, 15, 0, 0),
        idle_fn=lambda: 0.0,
        locked_fn=lambda: False,
        eeg_listener=EegSentinelListener(enabled=False),
    )
    sched.active_modal = "STRETCH"
    sched.on_stretch_snoozed()
    assert sched.active_modal is None
