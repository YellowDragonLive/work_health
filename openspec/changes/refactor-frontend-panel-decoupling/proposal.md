## Why

`window.py` 中的 `_build_life_game_panel()` 和 `_build_health_inputs()` 是内联实现的人生游戏面板和健康指标录入面板，与 `ui_left.py`/`ui_right.py` 中独立封装的 `LeftTipPanel`/`RightHealthPanel` 类造成**代码重复**。更关键的是，内联实现导致面板逻辑与窗口逻辑强耦合，难以独立测试、复用和演进。

## What Changes

- 将 `window.py` 中的 `_fill_life_game()` 和 `_build_health_inputs()` 提取为调用 `LeftTipPanel` / `RightHealthPanel`
- 为 `LeftTipPanel` 新增构造参数以支持休息界面场景（无滚动、无晨间徽章）
- 为 `RightHealthPanel` 新增 `expect_input` 参数以区分休息录入与手动录入场景
- 重构 `_save_health_data()` 改为从 `RightHealthPanel` 实例获取数据，而非直接读 DOM
- 保留 `ui_left.py`/`ui_right.py` 作为独立面板类，可被其他窗口复用

## Capabilities

### New Capabilities

- `life-game-panel`: 人生游戏展示面板，支持休息界面（简化版）和完整版（可滚动）的双模式渲染
- `health-input-panel`: 健康指标录入面板，支持预填充历史数据、脏标记追踪，以及 expect_input 场景下的直出回答模式
- `panel-integration`: ReminderWindow 与面板组件的集成契约，定义 props 接口和回调机制

### Modified Capabilities

（无 — 本次为纯重构，不改变任何已有功能的行为或外部接口）

## Impact

- **受影响代码**: `window.py`、`ui_left.py`、`ui_right.py`、`ARCHITECTURE.md`
- **不受影响**: `monitor.py`、`config_manager.py`、`video_player.py` 等业务逻辑层
- **风险**: 低 — 重构不改变任何 UI 外观和用户交互，仅调整内部模块边界
