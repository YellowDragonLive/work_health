# 📢 脑电哨兵重大架构升级与联动变更通告（2026-12-04 晚）

> **致 `work_health` 工程与协作 AI**：
> 针对今晚复盘发现的「浏览器常驻耗资源」「15 分钟运动/拉伸连续脑电数据盲区」「19:42/19:51 平稳心流误响水滴」「19:27~19:36 连环爆桶与推迟未联动」四大痛点，脑电侧已完成独立极简化重构与算法根治（28/28 全量回归测试通过）。**请按本文档同步调整 `work_health` 端的查询与推迟对接方式。**

---

## 一、最关键变更提醒（⚠️ 防踩坑必读）

### 1. 日常办公哨兵已彻底脱离浏览器 → `9090` 端口平时不再开启！
- **变更内容**：原挂在 `eeg.html` 网页中的「⑤ 办公哨兵」已剥离为独立零浏览器桌面微胶囊轻应用 **`X:\eeg\eeg_sentinel`**（双击 `X:\eeg\eeg_sentinel\start_sentinel.bat` 无黑框启动，内存仅 `~35 MB`，CPU `< 0.5%`）。
- **端口变化（重要）**：
  - `ws://127.0.0.1:9090` 以后**仅在做冥想训练按需打开 `eeg.html`（`start_win.bat`）时才存在**；
  - 日常办公常驻的 `eeg_sentinel` **不开 HTTP `8080`、不开 WebSocket `9090`**！
  - 请 `work_health` 与 AI 以后统一改用：
    - **`UDP 127.0.0.1:9199`**：哨兵每 `0.5s` 主动广播实时状态帧（与此前完全兼容，零改动）；
    - **`UDP 127.0.0.1:9198`**：**新增本地双向控制与实时快照查询口**（毫秒级单包请求/响应，替代连 `9090` 查快照！）。
- **蓝牙无缝交接**：冥想台启动扫描/连接 `2992` 时会自动向 `127.0.0.1:9198` 发 `yield_ble` 让桌面哨兵松开蓝牙，冥想台断开或退出后发 `resume_ble` 自动接回，绝不抢蓝牙。

---

## 二、已修复的两大打断误伤 Bug（回应今晚 19:00~19:55 诊断）

1. **根治「平稳心流照样响水滴」（`jitai_sentinel.py#L832`）**：
   - **修复前**：仅判断历史漏桶 `>= 60s` 且冷却归零即响水滴，导致紧绷度早已回落至 `37.3`（平稳心流）仍秋后算账（今晚 19:42、19:43、19:51、19:52 四次误伤）。
   - **修复后**：新增**瞬时紧绷门控**——新发起微提示必须当前确实处于紧绷态（`strain_score >= strain_thr`）；若在敲字暂缓（`amber_deferred`）期间用户自行深呼吸降回心流绿区（`< relax_thr`），自动撤销过期水滴，只安静泄洪，100% 零打扰。
2. **根治「19:27~19:36 每 3 分钟连环爆桶」**：
   - 新增 **硬熔断恢复后 10 分钟不应期**（`hard_break_cooldown_sec: 600.0`），一次硬熔断恢复后 10 分钟内漏桶封顶在 `85%`，杜绝晚间大脑疲劳期 3 分钟一次的连环弹窗；
   - 正常佩戴下的喝水/说话/微动动作窗允许 `0.25x` 温和自然泄洪（严禁加分），避免高水位死锁；僵尸脱落窗仍严格冻结；
   - 新增跨进程 **`snooze`（免打扰推迟）** 协议，与 `work_health` 弹窗的「推迟 5 分钟」按钮彻底打通。

---

## 三、新增「10 秒连续脑电行车记录仪」（彻底消灭 15 分钟盲区）

此前 `jitai_YYYYMMDD.jsonl` 只在报警瞬间写一行，导致用户去听歌、摇摆、拉伸 15 分钟期间磁盘一片空白。现已新增连续遥测账本：

- **文件路径**：`X:\eeg\eeg_alg_sdk\sessions\sentinel\telemetry_YYYYMMDD.jsonl`
- **写入频率与保留策略**：只要佩戴头环运行哨兵（无论心流、摇摆拉伸、免打扰推迟还是熔断恢复），每 **10 秒** 自动聚合落盘 1 行，**磁盘滚动保留最近约 1 小时（~360 行，体积仅 ~50 KB）**，超过 1 小时的旧连续帧自动裁剪清理（节省空间且覆盖所有近期复盘/血压对照需求）。
- **每行字段**：
  ```json
  {
    "ts": "2026-12-04 18:15:10",
    "epoch": 1796379310.2,
    "state": "flow_green",
    "sqi": 96.5,
    "valid_pct": 90.0,
    "motion_pct": 35.0,
    "alpha": 24.6,
    "theta": 21.3,
    "beta": 18.2,
    "gamma": 3.1,
    "calm_ratio": 1.35,
    "stress": 28.4,
    "strain": 31.2,
    "bucket_pct": 8.5,
    "blink_pm": 14.2,
    "cause": "平稳心流"
  }
  ```
  - `motion_pct`：该 10 秒内体动/摇摆/说话伪影占比（`%`），可一眼区分“正在起身拉伸摇摆”还是“已静坐恢复”；
  - `calm_ratio`：`alpha / max(1, beta)` 皮层松弛退潮比；全未佩戴时自动归零不复读冻结值。

---

## 四、`work_health` 即插即用对接代码（纯 Python 标准库，零新增依赖）

### 1. 弹窗点击「推迟 5 分钟」或「已完成散热」时反向通知脑电哨兵（UDP `9198`）
```python
import json, socket

def notify_eeg_sentinel(cmd: str, **kwargs) -> None:
    """
    常用调用：
    - 点击 work_health 弹窗「推迟 5 分钟」：notify_eeg_sentinel("snooze", minutes=5)
    - 完成 3 分钟物理灭火拉伸：notify_eeg_sentinel("ack_break")
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setblocking(False)
            payload = {"cmd": cmd, **kwargs}
            s.sendto(json.dumps(payload, separators=(",", ":")).encode("utf-8"), ("127.0.0.1", 9198))
    except Exception:
        pass
```

### 2. 实时查询当前脑电状态 + 最近 15 分钟遥测汇总（替代旧 `9090` 端口）
```python
import json, socket

def query_eeg_sentinel_status(minutes: int = 15) -> dict | None:
    """毫秒级获取当前哨兵快照 + 最近 N 分钟脑波与体动摘要（哨兵未运行返回 None）。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            req = json.dumps({"cmd": "status", "minutes": minutes}).encode("utf-8")
            s.sendto(req, ("127.0.0.1", 9198))
            raw, _ = s.recvfrom(65535)
            return json.loads(raw.decode("utf-8"))
    except Exception:
        return None
```

### 3. 离线 / AI 复盘一键回溯过去 15 分钟（含逐分钟切片）CLI
即使脑电哨兵已经关闭，也可直接用一行命令调取磁盘上的 `telemetry_YYYYMMDD.jsonl`：
```powershell
$env:PYTHONPATH = "X:\eeg\eeg_alg_sdk\python"
F:\eeg_venv\Scripts\python.exe -m eeg_alg.jitai_sentinel --minutes 15 --json
```
