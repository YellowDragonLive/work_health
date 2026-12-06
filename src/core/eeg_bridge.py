"""脑电神经反馈与 JITAI 办公哨兵跨项目零依赖桥接模块。

对接协议（与 X:\\eeg\\eeg_alg_sdk 完全一致，不引入任何第三方依赖）：
1. EegSentinelListener: 非阻塞监听 127.0.0.1:9199 的 0.5s UDP JSON 广播，具备鲜活度超时降级门控。
2. send_jitai_ack_break_async: 纯标准库 RFC 6455 极简本地 WebSocket 客户端，在完成灭火后反向通知 9090 销假。
3. read_today_eeg_summary: 只读解析离线账本 jitai_YYYYMMDD.jsonl 与 history_index.json，供看板展示客观战绩。
"""

import base64
import json
import logging
import math
import os
import socket
import struct
import threading
import time
from datetime import date
from typing import Any, Dict, List, Optional

EEG_STATE_LABELS = {
    "offline": "待机离线",
    "idle": "未启动",
    "calibrating": "60s基线校准",
    "flow_green": "心流绿区",
    "amber_deferred": "黄灯暂缓(敲字中)",
    "strain_amber": "轻度蓄压",
    "cooling_recovery": "热反应红灯熔断",
    "away": "离席休眠",
}

# 唯有处于以下 5 种真实佩戴监测状态时，才判定头环处于「佩戴接管态」；
# 摘下头环（away）或哨兵未启动（idle）时自动解耦，归还常规独立计时。
WEARING_ACTIVE_STATES = {
    "calibrating",
    "flow_green",
    "amber_deferred",
    "strain_amber",
    "cooling_recovery",
}


def _safe_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        out = float(val)
        return out if math.isfinite(out) else default
    except (TypeError, ValueError):
        return default


class EegSentinelListener:
    """非阻塞监听本地 UDP 广播（默认 127.0.0.1:9199）的脑电哨兵接收器。"""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9199,
        stale_timeout_sec: float = 6.0,
        enabled: bool = True,
    ):
        self.host = host
        self.port = int(port)
        self.stale_timeout_sec = float(stale_timeout_sec)
        self.enabled = bool(enabled)

        self._lock = threading.Lock()
        self._sock: Optional[socket.socket] = None
        self._latest_packet: Optional[Dict[str, Any]] = None
        self._last_recv_mono: float = 0.0

        if self.enabled:
            self._bind_socket()

    def _bind_socket(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.setblocking(False)
            self._sock = sock
            logging.info("EEG 脑电哨兵 UDP 监听器已就绪: %s:%d", self.host, self.port)
        except OSError as exc:
            logging.warning("EEG UDP 端口 %s:%d 绑定失败，已安全降级为离线模式: %s", self.host, self.port, exc)
            try:
                sock.close()
            except OSError:
                pass
            self._sock = None

    def poll(self) -> Optional[Dict[str, Any]]:
        """排空 UDP 接收队列，仅保留最新一帧有效 JSON 数据包。"""
        with self._lock:
            if not self.enabled or self._sock is None:
                return None
            updated = False
            while True:
                try:
                    data, _ = self._sock.recvfrom(2048)
                except BlockingIOError:
                    break
                except OSError:
                    break
                try:
                    pkt = json.loads(data.decode("utf-8"))
                    if isinstance(pkt, dict) and "state" in pkt:
                        self._latest_packet = pkt
                        self._last_recv_mono = time.monotonic()
                        updated = True
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
            return dict(self._latest_packet) if (updated and self._latest_packet) else None

    def get_live_status(self) -> Dict[str, Any]:
        """返回带鲜活度与真实佩戴状态校验的脑电哨兵快照。"""
        with self._lock:
            if not self.enabled or self._latest_packet is None or self._last_recv_mono <= 0.0:
                return {
                    "online": False,
                    "wearing_active": False,
                    "state": "offline",
                    "state_label": EEG_STATE_LABELS["offline"],
                    "strain": 0.0,
                    "bucket_pct": 0.0,
                    "age_sec": -1.0,
                }
            age = time.monotonic() - self._last_recv_mono
            if age > self.stale_timeout_sec:
                return {
                    "online": False,
                    "wearing_active": False,
                    "state": "offline",
                    "state_label": EEG_STATE_LABELS["offline"],
                    "strain": 0.0,
                    "bucket_pct": 0.0,
                    "age_sec": round(age, 1),
                }
            st = str(self._latest_packet.get("state") or "idle")
            return {
                "online": True,
                "wearing_active": st in WEARING_ACTIVE_STATES,
                "state": st,
                "state_label": EEG_STATE_LABELS.get(st, st),
                "strain": _safe_float(self._latest_packet.get("strain"), 0.0),
                "bucket_pct": _safe_float(self._latest_packet.get("bucket_pct"), 0.0),
                "age_sec": round(age, 1),
            }

    def set_enabled(self, enabled: bool) -> None:
        """支持托盘热开关脑电接管能力，关闭时立即释放端口并彻底解耦。"""
        with self._lock:
            target = bool(enabled)
            if target == self.enabled:
                return
            self.enabled = target
            if not target:
                if self._sock is not None:
                    try:
                        self._sock.close()
                    except OSError:
                        pass
                    self._sock = None
                self._latest_packet = None
                self._last_recv_mono = 0.0
            else:
                if self._sock is None:
                    self._bind_socket()

    def close(self) -> None:
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None


def _build_ws_client_frame(opcode: int, payload: bytes) -> bytes:
    """构造 RFC 6455 客户端掩码帧（FIN=1）。"""
    length = len(payload)
    mask_key = os.urandom(4)
    header = bytearray([0x80 | (opcode & 0x0F)])
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    header.extend(mask_key)
    masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return bytes(header) + masked


def _send_ws_text_once(host: str, port: int, payload_text: str, timeout: float = 1.0) -> bool:
    """使用纯 Python 标准库向本地 WebSocket 服务发送一条掩码文本帧并完成 RFC 6455 优雅关闭握手。"""
    target_host = "127.0.0.1" if host in ("", "0.0.0.0") else host
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((target_host, int(port)))
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            f"GET / HTTP/1.1\r\n"
            f"Host: {target_host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        sock.sendall(handshake)

        # 读取完整 HTTP 握手响应头直至 \r\n\r\n
        resp = b""
        while b"\r\n\r\n" not in resp and len(resp) < 4096:
            chunk = sock.recv(1024)
            if not chunk:
                break
            resp += chunk
        status_line = resp.split(b"\r\n", 1)[0]
        if b" 101 " not in status_line:
            return False

        # 1. 发送掩码文本帧 (opcode=0x1)
        sock.sendall(_build_ws_client_frame(0x1, payload_text.encode("utf-8")))

        # 2. 发送掩码 Close 帧 (opcode=0x8, status=1000 Normal Closure) 并半关闭写端，
        # 避免 Windows Winsock 在接收缓冲存在未读下行帧时直接发出 TCP RST 导致服务端丢包
        sock.sendall(_build_ws_client_frame(0x8, struct.pack("!H", 1000)))
        try:
            sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        sock.settimeout(0.15)
        try:
            for _ in range(4):
                if not sock.recv(1024):
                    break
        except OSError:
            pass
        return True
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _normalize_local_host(host: str) -> str:
    h = str(host or "").strip()
    return "127.0.0.1" if h in ("", "0.0.0.0") else h


def notify_eeg_sentinel(
    cmd: str,
    host: str = "127.0.0.1",
    ctrl_port: int = 9198,
    **kwargs: Any,
) -> bool:
    """向独立桌面脑电哨兵 UDP 控制口（默认 127.0.0.1:9198）发送单包指令。

    常用调用：
    - 弹窗推迟 5 分钟：notify_eeg_sentinel("snooze", minutes=5)
    - 完成物理灭火销假：notify_eeg_sentinel("ack_break")
    """
    target_host = _normalize_local_host(host)
    payload: Dict[str, Any] = {"cmd": str(cmd), **kwargs}
    try:
        port_int = int(ctrl_port)
        if not (1 <= port_int <= 65535):
            return False
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setblocking(False)
            raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            s.sendto(raw, (target_host, port_int))
        return True
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        logging.debug("发送脑电哨兵 UDP 控制指令(%s -> %s:%s)失败: %s", cmd, target_host, ctrl_port, exc)
        return False


def query_eeg_sentinel_status(
    minutes: float = 15.0,
    host: str = "127.0.0.1",
    ctrl_port: int = 9198,
    timeout: float = 0.25,
) -> Optional[Dict[str, Any]]:
    """向本地 UDP 控制口（9198）请求当前哨兵快照 + 最近 N 分钟遥测汇总（未运行返回 None）。"""
    target_host = _normalize_local_host(host)
    try:
        port_int = int(ctrl_port)
        if not (1 <= port_int <= 65535):
            return None
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(max(0.05, float(timeout)))
            req = json.dumps(
                {"cmd": "status", "minutes": float(minutes)},
                separators=(",", ":"),
            ).encode("utf-8")
            s.sendto(req, (target_host, port_int))
            raw, _ = s.recvfrom(65535)
            data = json.loads(raw.decode("utf-8", errors="replace"))
            return data if isinstance(data, dict) else None
    except (OSError, ValueError, TypeError, OverflowError, UnicodeError, json.JSONDecodeError):
        return None


def send_jitai_ack_break_async(
    host: str = "127.0.0.1",
    port: int = 9090,
    ctrl_port: int = 9198,
) -> None:
    """向脑电哨兵发送物理灭火销假指令：首选 UDP 9198，后台静默兼容旧版网页 WS 9090。"""
    target_host = _normalize_local_host(host)
    udp_ok = notify_eeg_sentinel("ack_break", host=target_host, ctrl_port=ctrl_port)
    if udp_ok:
        logging.info("已通过本地 UDP(%s:%d) 通知脑电哨兵销假(ack_break)", target_host, ctrl_port)

    def _ws_fallback_worker() -> None:
        ok = _send_ws_text_once(target_host, port, json.dumps({"cmd": "jitai_ack_break"}))
        if ok:
            logging.info("已通过本地 WebSocket(%s:%d) 反向通知网页脑电哨兵销假", target_host, port)
        else:
            logging.debug("本地 WebSocket(%s:%d) 未开启（日常独立哨兵走 UDP %d）", target_host, port, ctrl_port)

    threading.Thread(target=_ws_fallback_worker, name="EegAckBreak", daemon=True).start()


def _mean_or_zero(vals: List[float]) -> float:
    return (sum(vals) / float(len(vals))) if vals else 0.0


def read_recent_eeg_telemetry(
    sdk_root: str = r"X:\eeg\eeg_alg_sdk",
    minutes: float = 15.0,
    now_epoch: Optional[float] = None,
) -> Dict[str, Any]:
    """纯标准库离线读取 sessions/sentinel/telemetry_YYYYMMDD.jsonl，回溯最近 N 分钟连续脑电与体动轨迹。"""
    now_ts = float(now_epoch) if now_epoch is not None else time.time()
    span_min = max(1.0, float(minutes))
    cutoff = now_ts - span_min * 60.0

    empty: Dict[str, Any] = {
        "window_minutes": span_min,
        "sample_count": 0,
        "worn_seconds": 0.0,
        "mean_sqi": 0.0,
        "motion_active_pct": 0.0,
        "mean_alpha": 0.0,
        "mean_beta": 0.0,
        "mean_gamma": 0.0,
        "mean_calm_ratio": 0.0,
        "mean_strain": 0.0,
        "start_strain": 0.0,
        "end_strain": 0.0,
        "peak_strain": 0.0,
        "minute_timeline": [],
    }
    if not sdk_root or not os.path.isdir(sdk_root):
        return empty

    sentinel_dir = os.path.join(sdk_root, "sessions", "sentinel")
    if not os.path.isdir(sentinel_dir):
        return empty

    day_today = time.strftime("%Y%m%d", time.localtime(now_ts))
    day_prev = time.strftime("%Y%m%d", time.localtime(now_ts - 86400.0))
    candidate_days = [day_prev, day_today] if day_prev != day_today else [day_today]

    rows: List[Dict[str, Any]] = []
    for day in candidate_days:
        fpath = os.path.join(sentinel_dir, f"telemetry_{day}.jsonl")
        if not os.path.isfile(fpath):
            continue
        try:
            with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(rec, dict) and _safe_float(rec.get("epoch"), 0.0) >= cutoff:
                        rows.append(rec)
        except (OSError, UnicodeError):
            continue

    rows.sort(key=lambda r: _safe_float(r.get("epoch"), 0.0))
    if not rows:
        return empty

    worn_rows = [r for r in rows if _safe_float(r.get("valid_pct"), 0.0) >= 30.0]

    by_min: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        ts_str = str(r.get("ts") or "")
        key = ts_str[:16] if len(ts_str) >= 16 else ts_str[:5]
        by_min.setdefault(key, []).append(r)

    minute_timeline: List[Dict[str, Any]] = []
    for key, grp in by_min.items():
        hhmm = key[11:16] if len(key) >= 16 else key
        g_valid = [x for x in grp if _safe_float(x.get("valid_pct"), 0.0) >= 30.0]
        if g_valid:
            a_m = round(_mean_or_zero([_safe_float(x.get("alpha")) for x in g_valid]), 1)
            b_m = round(_mean_or_zero([_safe_float(x.get("beta")) for x in g_valid]), 1)
            g_m = round(_mean_or_zero([_safe_float(x.get("gamma")) for x in g_valid]), 1)
            c_m = round(_mean_or_zero([_safe_float(x.get("calm_ratio")) for x in g_valid]), 2)
            s_m = round(_mean_or_zero([_safe_float(x.get("strain")) for x in g_valid]), 1)
        else:
            a_m = b_m = g_m = c_m = s_m = 0.0
        minute_timeline.append(
            {
                "minute": hhmm,
                "samples": len(grp),
                "sqi": round(_mean_or_zero([_safe_float(x.get("sqi")) for x in grp]), 1),
                "motion_pct": round(_mean_or_zero([_safe_float(x.get("motion_pct")) for x in grp]), 1),
                "alpha": a_m,
                "beta": b_m,
                "gamma": g_m,
                "calm_ratio": c_m,
                "strain": s_m,
                "state": str(grp[-1].get("state") or "unknown"),
            }
        )

    if worn_rows:
        strains = [_safe_float(r.get("strain")) for r in worn_rows]
        mean_alpha = round(_mean_or_zero([_safe_float(r.get("alpha")) for r in worn_rows]), 2)
        mean_beta = round(_mean_or_zero([_safe_float(r.get("beta")) for r in worn_rows]), 2)
        mean_gamma = round(_mean_or_zero([_safe_float(r.get("gamma")) for r in worn_rows]), 2)
        mean_calm = round(_mean_or_zero([_safe_float(r.get("calm_ratio")) for r in worn_rows]), 3)
        mean_strain = round(_mean_or_zero(strains), 1)
        start_strain = round(strains[0], 1)
        end_strain = round(strains[-1], 1)
        peak_strain = round(max(strains), 1)
    else:
        mean_alpha = mean_beta = mean_gamma = mean_calm = 0.0
        mean_strain = start_strain = end_strain = peak_strain = 0.0

    return {
        "window_minutes": span_min,
        "sample_count": len(rows),
        "worn_seconds": round(len(worn_rows) * 10.0, 1),
        "mean_sqi": round(_mean_or_zero([_safe_float(r.get("sqi")) for r in rows]), 1),
        "motion_active_pct": round(_mean_or_zero([_safe_float(r.get("motion_pct")) for r in rows]), 1),
        "mean_alpha": mean_alpha,
        "mean_beta": mean_beta,
        "mean_gamma": mean_gamma,
        "mean_calm_ratio": mean_calm,
        "mean_strain": mean_strain,
        "start_strain": start_strain,
        "end_strain": end_strain,
        "peak_strain": peak_strain,
        "minute_timeline": minute_timeline,
    }


def get_recent_eeg_retrospective(
    sdk_root: str = r"X:\eeg\eeg_alg_sdk",
    minutes: float = 15.0,
    host: str = "127.0.0.1",
    ctrl_port: int = 9198,
    prefer_live: bool = False,
) -> Dict[str, Any]:
    """统一获取近 N 分钟脑电回溯：在线时可选优先查询 UDP 9198，否则毫秒级回退本地磁盘遥测。"""
    if prefer_live:
        live = query_eeg_sentinel_status(
            minutes=minutes,
            host=host,
            ctrl_port=ctrl_port,
            timeout=0.12,
        )
        if isinstance(live, dict) and isinstance(live.get("telemetry"), dict):
            tele = dict(live["telemetry"])
            tele["live_status"] = {
                "ble_state": live.get("ble_state"),
                "ble_active": live.get("ble_active"),
                "sqi_af8": live.get("sqi_af8"),
                "yielded": live.get("yielded"),
                "dominant_cause": live.get("dominant_cause"),
            }
            return tele
    return read_recent_eeg_telemetry(sdk_root=sdk_root, minutes=minutes)


def read_today_eeg_summary(
    sdk_root: str = r"X:\eeg\eeg_alg_sdk",
    target_date: Optional[date] = None,
) -> Dict[str, Any]:
    """安全只读汇总当日脑电静息训练（history_index.json）与办公压力拦截账本（jitai_YYYYMMDD.jsonl）。"""
    d = target_date or date.today()
    summary: Dict[str, Any] = {
        "micro_cues": 0,
        "hard_breaks": 0,
        "recovered_breaks": 0,
        "avg_recovery_sec": 0.0,
        "nfb_count": 0,
        "nfb_minutes": 0,
    }
    if not sdk_root or not os.path.isdir(sdk_root):
        return summary

    # 1. 读取今日哨兵事件账本 jitai_YYYYMMDD.jsonl
    sentinel_file = os.path.join(
        sdk_root, "sessions", "sentinel", f"jitai_{d.strftime('%Y%m%d')}.jsonl"
    )
    rec_secs = []
    if os.path.isfile(sentinel_file):
        try:
            with open(sentinel_file, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        ev = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(ev, dict):
                        continue
                    etype = ev.get("event")
                    if etype == "micro_cue":
                        summary["micro_cues"] += 1
                    elif etype == "hard_break_triggered":
                        summary["hard_breaks"] += 1
                    elif etype == "hard_break_recovered":
                        summary["recovered_breaks"] += 1
                        rsec = ev.get("recovery_sec")
                        if isinstance(rsec, (int, float)) and not isinstance(rsec, bool) and rsec > 0:
                            rec_secs.append(float(rsec))
            if rec_secs:
                summary["avg_recovery_sec"] = round(sum(rec_secs) / len(rec_secs), 1)
        except (OSError, UnicodeError):
            pass

    # 2. 读取历史神经反馈放松总账 history_index.json
    history_file = os.path.join(sdk_root, "sessions", "history_index.json")
    if os.path.isfile(history_file):
        prefixes = (
            f"{d.year}/{d.month}/{d.day}",
            f"{d.year}/{d.month:02d}/{d.day:02d}",
            d.isoformat(),
        )
        total_sec = 0.0
        try:
            with open(history_file, "r", encoding="utf-8") as fh:
                records = json.load(fh)
            if isinstance(records, list):
                for item in records:
                    if not isinstance(item, dict):
                        continue
                    ts_str = str(item.get("timestamp") or "").strip()
                    if any(ts_str.startswith(p) and (len(ts_str) == len(p) or ts_str[len(p)] in (" ", "T")) for p in prefixes):
                        summary["nfb_count"] += 1
                        dur = item.get("duration_sec", 0)
                        if isinstance(dur, (int, float)) and dur > 0:
                            total_sec += float(dur)
            summary["nfb_minutes"] = int(round(total_sec / 60.0))
        except (OSError, json.JSONDecodeError):
            pass

    return summary
