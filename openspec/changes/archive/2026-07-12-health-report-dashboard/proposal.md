## Why

当前"记录今日指标"触发的是 `ReminderWindow`，展示的是**反思文本输入框**（`expect_input=True`），而非生理参数录入界面，与功能预期严重不符。用户真正需要的是：

1. **轻量录入**：快速记录体重、血压、心率
2. **趋势可视化**：看到历史数据的变化

## What Changes

- 新增 `scripts/report.py`：读取 `health_data.json`，绘制 4 线趋势图，输出 `assets/health_report.png`
- 新增 `src/health_dashboard.py`：健康管理窗口（今日录入表单 + 趋势图展示 + 刷新按钮）
- 改造 `src/view.py`：添加 `show_health_dashboard()` 入口
- 改造 `src/main.py`：托盘"记录今日指标"指向 dashboard；保存数据时启动 `report.py` 生成图表
- 首次启动时若 `health_report.png` 不存在，自动生成

## Capabilities

### New Capabilities

- `health-dashboard`: 健康管理窗口，支持每日录入（体重/收缩压/舒张压/心率）和趋势图展示
- `health-report-generator`: 独立脚本，读取历史数据生成静态趋势图 PNG，录入数据时触发

### Modified Capabilities

- `tray-menu`: "记录今日指标" 从触发反思窗口改为打开健康仪表盘

## Impact

- **受影响代码**: `main.py`、`view.py`、新增 `health_dashboard.py`、`scripts/report.py`、新增 `assets/` 目录
- **不受影响**: `monitor.py`、`window.py`、`config_manager.py` 等核心业务逻辑
- **风险**: 低 — 新增独立模块，不改动现有番茄钟/提醒/自省流程
