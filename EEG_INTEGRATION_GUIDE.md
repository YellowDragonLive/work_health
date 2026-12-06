# 🧠 脑电神经反馈与办公压力哨兵 (`eeg_alg_sdk` & `eeg_sentinel`) 特性与跨项目联动指南

> **📢 2026-12-04 晚重大架构升级通告**：办公哨兵已独立为零浏览器极简桌面微胶囊 `X:\eeg\eeg_sentinel`（日常不开 `9090`，改走 `UDP 9198` 控制查询口），新增 **10s 连续生理遥测账本** 并彻底修复心流误响水滴与连环爆桶，详见 **[EEG_UPDATE_20261204.md](./EEG_UPDATE_20261204.md)**。
>
> **文档目的**：向 `work_health`（久坐健康与生理筑基助手）完整沉淀关联工程 `X:\eeg\eeg_alg_sdk` 与 `X:\eeg\eeg_sentinel` 的核心能力、信号可靠性基线、实时/离线数据契约及推荐联动切入点，供后续跨项目开发或 AI 协作直接即插即用。

---

## 1. 项目概览与运行环境契约

| 维度 | 精确配置与路径 |
| :--- | :--- |
| **工程根目录** | 底座与冥想台：`X:\eeg\eeg_alg_sdk`<br>独立极简桌面办公哨兵：`X:\eeg\eeg_sentinel`（零浏览器、~35MB 内存、4Hz 微胶囊） |
| **独立 Python 环境** | `F:\eeg_venv\Scripts\python.exe`（含 `numpy`、`scipy`、`bleak`、`websockets`、`tkinter`） |
| **一键启动入口** | **日常办公常驻哨兵**：`X:\eeg\eeg_sentinel\start_sentinel.bat`（无黑框后台静默启动，默认 `SN 2992`）<br>**冥想训练与复盘台**：`X:\eeg\eeg_alg_sdk\start_win.bat`（启动连接时自动通过 UDP `9198` 通知桌面哨兵让出蓝牙，退出后自动恢复） |
| **无硬件模拟联调** | 办公哨兵：`start_sentinel.bat --mock`<br>冥想服务：`eeg_ble_server.py --sn 2992 --mock --no-browser --http-port 8088 --ws-port 9098` |
| **默认本地服务端口** | 办公哨兵实时 UDP 广播：`127.0.0.1:9199`（仅允许回环/私网 IP）<br>办公哨兵本地 UDP 控制与状态查询口：`127.0.0.1:9198`（支持 `status` / `ack_break` / `snooze`（如 `{"cmd":"snooze","minutes":5}` 与弹窗推迟联动） / `yield_ble` / `resume_ble`）<br>冥想台前端 HTTP / WS（按需开启）：`http://127.0.0.1:8080/eeg.html` / `ws://127.0.0.1:9090` |
| **硬件与通道基线** | `Dbay-EEG2-2992`（250 Hz，24-bit BLE）。因硬件左通道 `AF7` 存在虚接衰减，全系统默认采用 **`AF8` 右前额单通道主轨（`af8_only`）**，仅在 `AF7` 接触达标（`SQI ≥ 70`）时按需启用双通道相干性参考。 |

---

## 2. 核心技术特点与算法底座

### 2.1 五合一抗伪迹信号质量底座（已通过 175+ 份真实特殊数据集校准）
- **直流稳态预热与包内大阶跃重锚定**：`FILT1_SOS`（16 阶带通+50Hz 陷波）采用 `FILT1_ZI_UNIT * x[0]` 稳态预热，并对任意跨包/包内 `|Δx| > 5000 µV` 直流跳变自动分段重锚定（C99 与 Python 回退引擎双端同构），将连接/摸电极后的冷启动假振铃从 `41,652 µV` 压缩至 `~11 µV`。
- **硬件 `leadoff` 透传 + 超低频极化漂移识别 + 2 窗迟滞**：蓝牙帧头硬件比较器标志 `af7_leadoff`/`af8_leadoff` 全链路透传至 SQI 引擎（真机脱落召回率 **`100%`**），同时加入首尾 64 点超低频漂移（`slow_drift`）扣分与 2 窗恢复迟滞，彻底防接触边缘闪烁。
- **僵尸频谱全链路隔离（`is_stale`）**：不合格/脱落窗口统一标记 `valid: false, is_stale: true`，严禁复读旧频谱污染基线、办公哨兵漏桶或复盘曲线。
- **清醒松弛 vs 昏沉入睡（Drowsy Drift）双门控**：实测发现人真睡着时 Beta 坍缩会导致 `Alpha/Beta` 假性飙高至 `1.37–1.76`；系统现已建立 `δ+θ ≥ 74%`、`α/θ ≤ 0.55`、`β ≤ 10.5%` 连续保持门控，精准区分“清醒深度放松”与“滑入 N1/N2 浅睡边缘”。

### 2.2 四模式放松神经反馈工作台（双主题疗愈美学）
- **四套反馈范式**：
  1. `novice_pos`（新手 · 正向激励）：达标即给温暖和声渐强与颂钵，快速锚定“松眉心、松下巴、长呼气”体感；
  2. `expert_neg`（老手 · 静默纠偏）：达标全程零打扰静默，仅在漏桶确认持续走神满设定秒数才轻敲一声木鱼拉回；
  3. `tidal_breath`（进阶 · 潮汐呼吸）：粉红噪声海浪随 4 秒吸气 / 6 秒呼气同步起伏；
  4. `zen_blind`（盲测 · 极简禅修）：隐藏全部实时数字与波形，消除观察者焦虑，适合晚间 `20:30` 后脱屏闭眼静修。
- **视觉美学同频**：支持日间默认「晨雾宣纸」与晚间一键切换「🕯️ 烛光琥珀（零蓝光护眼）」，与 `work_health` 的日间森系/夜间烛光琥珀色板理念高度一致。

### 2.3 可配置脚本化生理动力学解读引擎
- **代码位置**：`X:\eeg\eeg_alg_sdk\python\eeg_alg\interpreter.py` + 规则库 `config\interpretation_rules.json`
- **核心能力**：
  - 自动识别佩戴初期电极极化沉降（拆穿 `Alpha` 绝对能量负增长假象，自动切以交感退潮比 `Alpha/Beta`、压力回落与额肌 `Gamma` 卸力为主判据）；
  - 自动切分训练中途的**睁眼/动作瞬态中断**（8 秒桥接聚类），计算剔除中断后的纯净达成率，并量化每次**闭眼后二次回潜耗时（Re-settling Time）**；
  - 结合 `work_health` 昼夜节律窗口（晨起 CAR 缓冲 / 午休 NSDR 防深睡 / 日间热反应风冷 / 晚间 20:30 脱屏着陆）输出结构化分级（`S/A/B/C`）、逐分钟切片与微调建议，支持 CLI 离线调用与网页端热调参。

### 2.4 学术界 JITAI（适时自适应干预）日常办公神经紧绷哨兵
- **代码位置**：`X:\eeg\eeg_alg_sdk\python\eeg_alg\jitai_sentinel.py` + `config\jitai_config.json`
- **核心特点（专为睁眼办公与“热反应者”体质定制）**：
  - **60s 睁眼办公稳健基线**：彻底摒弃闭眼 Alpha 指标（睁眼看屏天然 Berger 阻断），改用中位数 + `1.4826×MAD` 建立当日个人睁眼标尺（存盘于 `sessions/profiles/<subject>_jitai_base.json`）。
  - **抗跨天漂移四维紧绷融合（`StrainIndex 0–100`）**：双轨额肌 `Gamma% + Gamma_abs`（权重 `0.35`）+ 高频 Beta 焦虑内卷度 `SDK_Stress`（权重 `0.35`）+ `Beta/Theta` 比值（权重 `0.30`）+ 死盯屏幕眨眼抑制惩罚；同时对说话/大幅转头（`delta > 600`）自动冻结漏桶防误报。
  - **OS 级可打断性感知（Natural Breakpoint Gating）**：通过 Windows `GetLastInputInfo` 读取键鼠停顿秒数——达到 `60s` 黄灯微提示水位时，若正在飞速敲代码（`idle < 2.5s`）自动切入 `amber_deferred` 暂缓打断，待敲完当前行自然停顿 `≥ 2.5s` 再优雅送出一声空谷水滴音。
  - **热反应 3 分钟硬熔断与闭环降温销假**：持续紧绷累积满 `180s` 强制进入 `cooling_recovery`（提示执行 `PLAYBOOK.md` 3 分钟物理灭火协议），实时监测脑电退回绿区稳定 `15s` 后自动清零销假；离席无键鼠输入满 `180s` 或摘下头环 `15s` 自动切入 `away` 休眠。
  - **Phase 2 扩展就绪**：内置 1:1 仿真桌面呼吸灯及局域网 UDP 状态广播，未来接 ESP32 + WS2812B 实体桌面灯零协议改造成本。

---

## 3. 三种跨项目对接协议（`work_health` 可按需选用）

### 方式 A：零第三方依赖实时监听 · 本地 UDP 广播（★ 最推荐用于 `work_health` 调度联动）
独立桌面办公哨兵 `eeg_sentinel`（及冥想服务）在哨兵运行期间每 **`0.5s`** 向 `127.0.0.1:9199` 发送一帧极简 JSON（`work_health` 仅用 Python 标准库 `socket` 即可非阻塞订阅，无需在 `work_health` Conda 环境安装任何新包）：

```json
{
  "v": 1,
  "ts": 1796340001.52,
  "state": "flow_green",
  "strain": 34.2,
  "bucket_pct": 18.5,
  "breath_01": 0.642
}
```
- **`state` 枚举值**：
  - `idle`：哨兵未启动
  - `calibrating`：60s 睁眼办公基线采集中
  - `flow_green`：从容心流静默区（适合工作，可柔性顺延机械久坐打断）
  - `amber_deferred`：已达黄灯水位，检测到正在敲字暂缓中
  - `strain_amber`：已触发水滴微提示（轻度蓄压）
  - `cooling_recovery`：**🔴 持续紧绷满 3 分钟触发热反应熔断（最佳触发 `work_health` 物理灭火/拉伸窗的信号！）**
  - `away`：离席或未佩戴头环休眠

**最小接入示例（可直接嵌入 `work_health` 的 `HealthScheduler` 轮询循环）**：
```python
import json, socket

class EegSentinelListener:
    def __init__(self, host: str = "127.0.0.1", port: int = 9199) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        self._sock.setblocking(False)
        self.latest: dict | None = None

    def poll(self) -> dict | None:
        while True:
            try:
                data, _ = self._sock.recvfrom(2048)
                self.latest = json.loads(data.decode("utf-8"))
            except BlockingIOError:
                break
            except Exception:
                break
        return self.latest
```
> 注：若未来同时运行 `work_health` 与局域网实体 ESP32 灯，可在 `X:\eeg\eeg_alg_sdk\config\jitai_config.json` 中调整目标 IP，或在 `eeg_ble_server.py` 扩展多目标广播列表。

### 方式 B：双向控制与实时快照查询 · 本地 UDP `127.0.0.1:9198`（★ 独立哨兵首选）
> ⚠️ **端口变更注意**：日常常驻的独立桌面哨兵 `X:\eeg\eeg_sentinel` **不再开启 `ws://127.0.0.1:9090`**（`9090` 仅在按需打开冥想训练网页 `start_win.bat` 时存在）。日常办公反向控制与查询实时状态，请统一使用 `UDP 127.0.0.1:9198`：
- **支持的 UDP JSON 指令**：
  - `{"cmd": "snooze", "minutes": 5}`：**推荐与 `work_health` 弹窗「推迟 5 分钟」联动**，同步静默哨兵且照常记录 10s 遥测；
  - `{"cmd": "ack_break"}`：用户在 `work_health` 完成 3 分钟物理灭火拉伸后反向通知哨兵销假；
  - `{"cmd": "status", "minutes": 15}`：毫秒级单包返回当前实时状态 + 最近 15 分钟逐分钟脑波与体动摘要；
  - `{"cmd": "recalibrate"}`：触发重新标定 60s 睁眼办公基线；
  - `{"cmd": "yield_ble"}` / `{"cmd": "resume_ble"}`：蓝牙无缝让位/恢复（已由 `eeg_ble_server.py` 自动调用）。
- **（可选）冥想训练台全量 0.5s WebSocket (`ws://127.0.0.1:9090`)**：仅当按需打开冥想工作台 `start_win.bat` 时可用，推送 `eeg_packet` / `session_saved`，支持 `auto_connect`、`interpret_session` 等指令。

### 方式 C：零进程耦合离线账本与「10 秒级连续脑电行车记录仪」（★ 适合任意 15 分钟回溯 & 日报看板）
`work_health` 看板及跨会话 AI 复盘可直接只读解析以下本地文件：
1. **10 秒连续生理遥测账本（1 小时滚动环形缓存，解决运动/拉伸/听歌等近 1 小时盲区）**：`X:\eeg\eeg_alg_sdk\sessions\sentinel\telemetry_YYYYMMDD.jsonl`
   - 只要佩戴头环运行哨兵（无论心流、离席摇摆还是熔断恢复），每 **10 秒** 自动聚合写入 1 行极简 JSON，并**自动滚动裁剪只保留最近约 1 小时（~360 行，仅 ~50 KB）**，包含：`ts`, `epoch`, `state`, `sqi`, `valid_pct`, `motion_pct`（动作/摇摆伪影占比 %）, `alpha`, `theta`, `beta`, `gamma`, `calm_ratio`, `stress`, `strain`, `bucket_pct`, `blink_pm`, `cause`。
   - **一键回溯过去 N 分钟（含逐分钟切片与体动占比）CLI**：
     ```powershell
     $env:PYTHONPATH = "X:\eeg\eeg_alg_sdk\python"
     F:\eeg_venv\Scripts\python.exe -m eeg_alg.jitai_sentinel --minutes 15 --json
     ```
2. **每日办公压力拦截事件账本**：`X:\eeg\eeg_alg_sdk\sessions\sentinel\jitai_YYYYMMDD.jsonl`
   - 每行一条 JSON，记录 `micro_cue`（含 `deferred_sec`、`dominant_cause`、`strain_score`）、`hard_break_triggered`、`hard_break_recovered`（含 `recovery_sec` 物理散热耗时）。
3. **放松 / NSDR 历史训练总账**：`X:\eeg\eeg_alg_sdk\sessions\history_index.json`
   - 包含每次训练的 `timestamp`、`duration_sec`、`training_mode_name`、`calm_ratio_lift_pct`、`mean_stress`、`reward_rate_pct`、`max_calm_streak_sec`、`grade`、`auto_digest`。
4. **离线单次训练脚本解读 CLI**：
   ```powershell
   $env:PYTHONPATH = "X:\eeg\eeg_alg_sdk\python"
   F:\eeg_venv\Scripts\python.exe -m eeg_alg.interpreter --input X:\eeg\eeg_alg_sdk\sessions\nfb_20261204_064104.json --json
   ```

---

## 4. 与 `work_health` 的四大高价值联动场景蓝图

1. **🔥 热反应办公熔断 × 物理灭火 / 语音拉伸联动（替代纯时间机械弹窗）**
   - 当 `UDP 9199` 收到 `state == "cooling_recovery"` 时，直接唤醒 `work_health` 的全屏窗弹出 **「3 分钟热反应灭火协议（冷水洗脸 30s + 6 轮生理叹息 + 走廊慢走提踵）」**，并复用 `work_health` 现有的常驻离线中文 TTS（`VoiceAnnouncer`）语音领做；当脑电监测到 `state` 退回 `flow_green` 时自动核销完成一次“生理减压打卡”。
2. **🌊 心流保护柔性顺延（Flow-Aware Stretch Scheduling）**
   - 当 `HealthScheduler` 的 35 分钟久坐倒计时到期，若检测到脑电哨兵正处于低紧绷 `flow_green`（`strain < 45` 且 `bucket_pct < 20%`），允许自动柔性顺延 `5–10 分钟` 并在自然敲字停顿点再弹窗，彻底消除“写代码正顺手被生硬打断”的逆反摩擦。
3. **☀️ 黄金午休 `12:40–13:30` NSDR 防深睡守护**
   - 午休佩戴头环做闭眼 NSDR 时，若脑电连续检出浅睡边缘信号（`δ+θ ≥ 74%`、`β ≤ 10.5%`）累积达 `15–20 分钟`，由 `work_health` 触发柔和语音唤醒，精准停在 N2 浅睡清爽区，严防滑入深睡透支 `22:00` 睡眠压。
4. **🌙 晚间 `20:30` 脱屏着陆 × 次日晨起血压交叉印证（Week 2 体征看板）**
   - `work_health` 看板汇总当日 `jitai_YYYYMMDD.jsonl` 的红灯熔断次数/平均散热耗时 + `history_index.json` 的晚间盲修退潮比，与 `health_data.json` 次日晨起舒张压/静息心率并排绘出相关性趋势，用客观数据验证“白天风冷降压 → 低压稳定 `< 85`”的长期复利。
