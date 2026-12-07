# Work Health 架构设计文档 (ARCHITECTURE.md)

## 1. 概述与设计哲学 (Overview)

| 维度 | 详细内容 |
| :--- | :--- |
| **项目定位** | AI 错峰异步协同 × 循证护血管减压 × 22:00 顺势整觉桌面副驾驶 |
| **核心技术栈** | Python 3.10, Tkinter, System.Speech + C# `TtsStateBridge` (常驻离线 TTS 与精确帧序闪避), Pygame, Pystray, JSON |
| **运行环境** | 独立 Conda 环境 `work_health`（隔离 DLL 依赖，零重型第三方包） |
| **核心工程哲学** | **把烧脑与盯屏交给错峰的 AI，把血管弹性与深睡还给身体**：零日常手填问卷负担，全天跟随血压双峰节律调度工作与恢复。 |
| **配置 Schema** | `schema_version = 10`（白名单深度合并，自动剥离历史废弃残渣字段） |

---

## 2. 全天护血管 × AI 错峰协同时间轴

1. **`06:00 ~ 09:30` 黎明解禁 & 晨峰零动脑派单 (`MORNING_CHECKIN`)**：
   - `06:00` 跨日界解禁后弹出早安卡片：一键复制昨晚拟好的 AI 无人值守指令喂给 AI 干活，本人出门平路散步避开清晨血压高峰；同时 1 秒点选昨晚「脱屏上床静默时间」（CBT-I 行为考核，不惩罚偶发入睡潜伏期波动）。
2. **`09:30 ~ 12:45` 黄金稳态验收与攻坚 + `11:15` 减压操加餐 (`BP_RELIEF_PROMPT`)**：
   - 晨峰退去后验收 AI 成果；每 35 分钟久坐提前 30 秒弹出非抢焦点预告胶囊 (`STRETCH_PRE_ALERT`)，奇偶交替领做筋膜拉伸与循证减压操；`11:15` 主动提醒一轮专享血管减压操。
3. **`12:45 ~ 13:55` 午后黄金小憩 (`NAP_PROMPT` / `NAP_SESSION`)**：
   - 提醒午间随餐服 Q10+牛磺酸多维，开启 20 分钟限时 Power Nap / NSDR，完成后满血重置下午久坐计时。
4. **`16:45 ~ 17:50` 傍晚血压小高峰专享减压 (`BP_RELIEF_PROMPT`)**：
   - 主动邀请跟练 3 分钟循证降舒张压动作（靠墙浅蹲 / 等长握拳迷走叹息 / 太阳穴松颌共振慢呼吸 / 扩胸微抖排压），17:30 后工作温和降档。
5. **`19:30 ~ 22:00` AI 备单与四阶脱屏着陆**：
   - `19:30` (`SLEEP_AI_PREP`)：提醒打开 `AiDispatchPlannerDialog` 与 AI 拟好明早 `06:00` 任务单；
   - `20:30` (`SLEEP_CALM`)：服茶氨酸、禁拆新盲盒；
   - `21:00` (`SLEEP_BATH`)：温水泡脚/洗浴 + 自动开启低音量 Delta 颂钵循环（75 分钟自动渐隐）；
   - `21:30` (`SLEEP_WIND_DOWN`)：服甘氨酸镁 1~2 粒，手机留客厅，暖灯翻纸质书；
   - `21:50` (`SLEEP_SCAN`)：免检入眠慢语速引导；
   - `22:00` (`SLEEP_BEDTIME`)：全屏困意冲浪锁屏；`22:30~03:00` 宵禁劝睡；`03:00~06:00` 黎明防早醒电子禁区。

---

## 3. 系统分层架构 (System Architecture)

```mermaid
flowchart TB
    subgraph UI_Layer["展示层 (src/ui/ & src/main.py)"]
        Tray["系统托盘与主线程队列 (WorkHealthApp)"]
        StretchWin["全屏分步语音拉伸/减压窗 (StretchSessionWindow)"]
        NapWin["30s预告胶囊 / 11:15&16:45减压卡 / 20m午休窗 (nap_window.py)"]
        SleepWin["19:30 AI派单舱 / 四阶脱屏Toast / 22:00锁屏 / 06:00一键派发卡 (sleep_window.py)"]
        Board["全天6站节律指挥舱与7日热力看板 (Week1Dashboard)"]
    end

    subgraph Engine_Layer["核心调度层 (src/engine/)"]
        Scheduler["HealthScheduler (休眠断层检测 / 抗微抖离席重置 / 模态代数锁 modal_epoch)"]
    end

    subgraph Core_Layer["稳态基座层 (src/core/)"]
        Config["config.py & stretches.py (Schema v10 / 8套奇偶交替拉伸与循证减压库)"]
        Store["store.py (RLock 原子 JSON 落盘 / 06:00 逻辑自然日 / AI 派单持久化)"]
        Runtime["runtime.py (45678单例接管 / Win32 锁屏与空闲感知 / LockWorkStation)"]
        Media["media.py (C# TtsStateBridge 精确序号TTS / 广播级 Audio Ducking / BGM洗牌袋)"]
        EEG["eeg_bridge.py (纯 UDP 9199 实时监听 / UDP 9198 双向控制与 15m 回溯)"]
    end

    Tray --> Scheduler
    Scheduler -->|gui_queue| StretchWin
    Scheduler -->|gui_queue| NapWin
    Scheduler -->|gui_queue| SleepWin
    Tray --> Board
    Scheduler --> Store
    Scheduler --> Runtime
    Scheduler --> EEG
    StretchWin --> Media
    NapWin --> Media
    SleepWin --> Media
```

---

## 4. 关键工程可靠性设计

* **广播级 Audio Ducking 与并发安全 (`media.py`)**：
  常驻 PowerShell 进程内嵌 C# `ConcurrentDictionary<Prompt, int>` 追踪精确语音序号 `seq`，配合 `_notify_lock` 串行化回调：语音开口 100ms 将 BGM/颂钵平滑压低至 18%，播毕 480ms 丝滑回升，连续打断或 `stop()` 后立即 `speak()` 绝不误杀看门狗或锁死音量。
* **系统休眠墙钟断层与抗鼠标微抖 (`scheduler.py`)**：
  同时比对墙钟与 `time.monotonic()` 识别 Windows S3/Modern Standby 休眠挂起；离席唤醒需连续真实键鼠输入 `>= 6s` 才清零离席累计，观察期仅置 `skip_work_tick=True` 冻结久坐扣减，绝不阻塞夜间锁屏或晨起派单弹窗。
* **模态代数令牌防竞态 (`modal_epoch`)**：
  为全屏模态分配单调递增 `modal_epoch` 并提供 `abort_active_modal` 异常回收兜底，彻底杜绝 200ms 队列空窗期推迟操作与全屏弹窗互踩锁死。
* **看板零闪烁异步 I/O (`week1_board.py`)**：
  脑电哨兵状态条一次性创建控件骨架，磁盘 JSONL 扫描与 `UDP 9198` 探测下沉至 15s 节流后台线程，主线程每 3s 执行 `<0.5ms` 纯内存原地 `.configure()`。

---

## 5. 目录结构 (Directory Structure)

```text
work_health/
├── src/
│   ├── core/
│   │   ├── config.py          # 全局常量、默认配置 (Schema v10) 与引导语音脚本
│   │   ├── stretches.py       # 8 套奇偶交替分步语音处方（4套筋膜松解 + 4套循证血管减压）
│   │   ├── store.py           # RLock 原子 JSON 存储、06:00 逻辑自然日与 AI 派单仓储
│   │   ├── runtime.py         # 45678 单例端口锁、自启动、Win32 锁屏与空闲感知
│   │   ├── media.py           # C# TtsStateBridge 离线中文 TTS 与 Audio Ducking 混音器
│   │   └── eeg_bridge.py      # 纯 UDP 9199/9198 脑电哨兵联动与 JSONL 遥测读取
│   ├── engine/
│   │   └── scheduler.py       # 全天生理节律、AI 备单、血管减压与久坐拉伸核心状态机
│   ├── ui/
│   │   ├── theme.py           # 日间森系富氧色板、午休深靛色板 & 夜间零蓝光琥珀色板
│   │   ├── stretch_window.py  # 全屏三步语音领做窗（键鼠脱手率自动结算 + 3s长按紧急重置）
│   │   ├── nap_window.py      # 30s 预告胶囊、11:15/16:45 血管减压邀请卡 & 20m 午休全屏窗
│   │   ├── sleep_window.py    # 19:30 AI 派单舱、四阶脱屏 Toast、22:00 锁屏窗 & 06:00 晨起派发卡
│   │   └── week1_board.py     # 全天 6 站节律导航条 + 脑电遥测条 + 7 日诚实记录看板
│   ├── assets/                # 图标、柔和提示音与晚间 Delta 颂钵音频资源
│   └── main.py                # 托盘菜单与主线程 Tkinter 事件分发入口
├── tests/                     # pytest 自动化单元与并发边界测试套件
├── archive_v2/                # v2 历史旧版代码只读归档
├── PLAYBOOK.md                # 全天候防崩盘生理应对手册
├── EEG_INTEGRATION_GUIDE.md   # 外部脑电哨兵 (UDP 9199/9198) 对接总契约
├── work_health_start.bat      # 正式后台无窗启动脚本
└── run_test_mode.bat          # 快速体验与调试启动脚本
```
