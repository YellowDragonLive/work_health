# Work Health v3.0 架构设计文档 (ARCHITECTURE.md)

## 1. 概述与设计哲学 (Overview)

| 维度 | 详细内容 |
| :--- | :--- |
| **项目名称** | Work Health v3.0 (渐进式身心筑基助手) |
| **核心技术栈** | Python 3.10, Tkinter, System.Speech (离线中文 TTS 管道), Pygame, Pystray, JSON |
| **运行环境** | 独立 Conda 环境 `work_health`（隔离依赖，避免全局 `user-site` DLL 污染） |
| **核心工程哲学** | **生理能量先于心理重塑**：按首月 4 周渐进门控（Stage-Gated）架构设计，第 1 周 100% 聚焦 **「四阶驯象睡眠守护（22:00 顺困意锁屏 + 06:00 防早醒禁区）」** 与 **「爬山互补型久坐语音拉伸」**，零问卷打字负担。 |
| **最后更新** | 2026-12-03 (v3.1 生理节律与药理窗口校准版) |

---

## 2. 首月四阶演进框架 (Month-1 Stage-Gated Roadmap)

底层通过 `config.json` 中的 `current_week` 阶段开关与 [modules/__init__.py](file:///x:/work_code/work_health/src/modules/__init__.py) 按周渐进解锁，避免好高骛远：

1. **第 1 周 · 生理筑基周 (`current_week = 1`，当前激活)**：
   - **四阶驯象睡眠守护 (`SleepGuardian`)**：
     - `20:30` 一阶降速提醒：语音+右上角卡片提醒服用 1 粒 L-茶氨酸（`200mg`），启动“新奇盲盒宵禁”；
     - `21:30` 二阶授时缓冲：提醒服用甘氨酸镁 + 低量褪黑素，手机移出卧室充电；
     - `22:00` 三阶困意冲浪锁屏：精准卡点天然困意洪峰，内置 **「🐘 大象欲望停车场」** 输入框寄存明早任务，回车即调用 `LockWorkStation` 锁屏上床冥想；
     - `22:30 ~ 06:00` 深夜宵禁 & 黎明防早醒电子禁区（`03:00~06:00` 专属拦截凌晨早醒悸动，引导回床做内观冥想守住黄金 REM，次日 `06:00` 后解禁并兑现昨晚寄存的大象头等舱任务）。
   - **爬山互补语音拉伸 (`StretchCoach`)**：针对每日已有爬山运动的特点，剔除高冲击下肢疲劳动作，精选 **髂腰肌、胸椎斜方肌、小腿比目鱼肌、远眺与手腕** 四套三步松解处方，全程由常驻离线中文 TTS 分步语音领做，闭眼或站到窗边即可跟练。
2. **第 2 周 · 体征反馈周 (`current_week = 2`，预留插槽)**：晨起 10 秒体重/血压单次快照 + 14 天趋势折线图（无缝读取历史 `health_data.json`）。
3. **第 3 周 · 专注诚实周 (`current_week = 3`，预留插槽)**：晨间无手机冲刺 + 休息时 1 秒诚实度微投票。
4. **第 4 周 · 价值唤醒周 (`current_week = 4`，预留插槽)**：在充沛精力之上确立 3 条个人核心长期主义信条与周度轻复盘。

---

## 3. 系统分层架构 (System Architecture)

```mermaid
flowchart TB
    subgraph Tray_UI["展示层 (src/ui/ & src/main.py)"]
        Tray["系统托盘 (WorkHealthApp / Pystray)"]
        StretchWin["全屏分步语音拉伸窗 (StretchSessionWindow)"]
        SleepWin["睡前Toast / 21:30熄灯锁屏窗 / 晨起校准卡"]
        Board["7日双轨热力筑基看板 (Week1Dashboard)"]
    end

    subgraph Engine_Layer["双轨调度引擎层 (src/engine/)"]
        Scheduler["HealthScheduler (睡眠优先级抑制 / 爬山离席自动重置)"]
    end

    subgraph Core_Layer["稳态基座层 (src/core/)"]
        Config["config.py & stretches.py (默认配置 / 四套拉伸处方)"]
        Store["store.py (RLock + JsonStore 原子落盘 / 04:30 逻辑自然日)"]
        Runtime["runtime.py (45678单例锁 / OpenInputDesktop锁屏感知 / LockWorkStation)"]
        Media["media.py (常驻 PowerShell Base64 中文TTS管道 / 低音量提示音)"]
    end

    Tray --> Scheduler
    Scheduler -->|gui_queue 主线程派发| StretchWin
    Scheduler -->|gui_queue 主线程派发| SleepWin
    Tray -->|打开/刷新| Board
    Scheduler --> Store
    Scheduler --> Runtime
    StretchWin --> Media
    SleepWin --> Media
    SleepWin --> Runtime
```

---

## 4. 关键工程决策与可靠性设计

* **常驻低延迟中文 TTS 管道 (`VoiceAnnouncer`)**：
  启动单个隐藏窗口的常驻 PowerShell `System.Speech` 守护进程，主进程通过 UTF-8 Base64 编码向其 `stdin` 发送 `SPEAK|<b64>` 或 `STOP` 指令。既彻底规避了每次发声冷启动进程的延迟与 Windows GBK/UTF-8 编码乱码，又支持关窗/静音时毫秒级中断播报。
* **逻辑自然日 (`04:30` 跨日边界)**：
  `get_logical_date_str()` 将凌晨 `00:00 ~ 04:29` 的宵禁或晚睡锁屏归入前一日夜晚记录，避免跨午夜熬夜被误判为次日清晨提前睡觉。
* **智能离席满血重置**：
  当检测到电脑锁屏或键鼠无输入达到 15 分钟（例如外出爬山或用餐），归来后自动重置全新一轮 35 分钟久坐倒计时，杜绝刚回座位立刻弹窗的体验问题。
* **历史资产 100% 保护**：
  旧版代码完整归档于 `archive_v2/`；根目录下的 `health_data.json`、`journal_data.json` 原地无损保留。

---

## 5. 目录结构 (Directory Structure)

```text
work_health/
├── src/
│   ├── core/
│   │   ├── config.py          # 全局常量、首月四阶元数据与默认配置合并
│   │   ├── stretches.py       # 爬山互补型四套分步中文语音拉伸处方
│   │   ├── store.py           # RLock 原子 JSON 存储与 7 日汇总仓储
│   │   ├── runtime.py         # 单例端口锁、无黑窗切换、自启动、锁屏检测与调用
│   │   └── media.py           # 常驻离线中文 TTS 语音引擎与轻柔背景音
│   ├── engine/
│   │   └── scheduler.py       # 21:30 三阶睡眠守护 + 久坐拉伸双轨状态机
│   ├── ui/
│   │   ├── theme.py           # 日间森系富氧色板 & 夜间零蓝光烛光琥珀色板
│   │   ├── stretch_window.py  # 全屏三步语音领做拉伸与诚实打卡窗口
│   │   ├── sleep_window.py    # 21:00 预警条 / 21:30 熄灯锁屏窗 / 晨起确认卡
│   │   └── week1_board.py     # 首月路线条 + 近 7 日睡眠×拉伸热力看板
│   ├── modules/               # Week 2 ~ Week 4 渐进解锁插槽注册契约
│   ├── assets/                # 静态图标与音频媒体资源
│   └── main.py                # 托盘与主线程 GUI 队列入口
├── tests/                     # pytest 自动化单元测试套件
├── archive_v2/                # v2 旧版代码安全归档
├── habit_data.json            # 每日睡眠与拉伸打卡数据库
├── config.json                # 系统运行配置 (默认 22:00 困意锁屏 / 06:00 黎明防早醒)
├── PLAYBOOK.md                # 全天候防崩盘生理应对手册（午休/雨天/失眠/降压急救）
├── EEG_INTEGRATION_GUIDE.md   # 关联脑电工程 (X:\eeg\eeg_alg_sdk & eeg_sentinel) 联动总契约
├── EEG_UPDATE_20261204.md     # 2026-12-04 晚脑电独立微胶囊拆分、防误伤与连续遥测升级通告
├── work_health_start.bat      # 正式后台无窗启动脚本
└── run_test_mode.bat          # 快速体验与调试启动脚本
```

---

## 6. 跨工程脑电协同契约 (EEG Neuro-Biofeedback Integration)

本项目可与本地单通道前额脑电系统 **`X:\eeg\eeg_sentinel`**（零浏览器独立桌面微胶囊）及 **`X:\eeg\eeg_alg_sdk`**（冥想台与五合一底座）零耦合协同，完整对接契约详见 [EEG_INTEGRATION_GUIDE.md](EEG_INTEGRATION_GUIDE.md) 及最新变更 [EEG_UPDATE_20261204.md](EEG_UPDATE_20261204.md)：

* **零依赖实时联动（推荐）**：通过 Python 标准库 `socket` 非阻塞监听 `127.0.0.1:9199`（JITAI 办公哨兵 0.5s UDP 状态流），在 `cooling_recovery` 触发 3 分钟热反应灭火/拉伸窗，或在低紧绷 `flow_green` 时柔性顺延机械久坐提醒。
* **双向控制与实时快照（UDP `9198`）**：日常办公哨兵已独立运行（不再开 `9090`），统一通过 `127.0.0.1:9198` 发送 `snooze`（与「推迟 5 分钟」联动）、`ack_break`（完成拉伸销假）与 `status`（查实时快照与最近 15 分钟脑波摘要）。
* **连续遥测与离线账本直读**：可直接读取 `X:\eeg\eeg_alg_sdk\sessions\sentinel\telemetry_YYYYMMDD.jsonl`（10 秒级连续脑电与体动行车记录仪）、`jitai_YYYYMMDD.jsonl`（过载拦截日志）与 `sessions\history_index.json`（冥想/NSDR 训练摘要），与 `health_data.json` 舒张压趋势交叉印证。
