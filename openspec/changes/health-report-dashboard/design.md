## Context

健康数据已存储在 `health_data.json`（按日期索引，每条含 weight/bp_high/bp_low/heart_rate），数据层无需改动。

report.py 是**独立脚本**，主程序不集成 matplotlib，仅依赖已生成的静态图片。

## Architecture

```
点击"记录今日指标"
  → show_health_dashboard()
      ├─ 左侧：今日录入表单（4个输入框 + 保存按钮）
      └─ 右侧/下方：health_report.png（PhotoImage 展示）
                      ↑ 静态图片，保存后刷新

点击"保存今日指标"
  → save_health_data()          # 写入 health_data.json
  → 运行 scripts/report.py      # 子进程，生成 health_report.png
  → dashboard 重新加载图片       # 实时反馈
```

## scripts/report.py

**输入**: `src/health_data.json`
**输出**: `assets/health_report.png`

### 图表设计

```
图表区域（800 × 500 px）：
  - X 轴：日期（近30天，不足则取全部）
  - Y 轴：双 Y 轴
      左 Y：体重 (kg)，范围自动
      右 Y：血压 (mmHg)，0-200
      右 Y（叠加）：心率 (BPM)，0-150（次坐标轴）
  - 四条线：
      体重：橙色实线，线宽2，● 标记
      收缩压：红色实线，线宽1.5，■ 标记
      舒张压：蓝色实线，线宽1.5，□ 标记
      心率：绿色虚线，线宽1.5，▲ 标记

图例区：
  - 位于图表右下方或右侧，与线一一对应

统计摘要（图表下方文字）：
  - 体重：均值、最小值、最大值
  - 血压：均值（收缩/舒张）
  - 心率：均值
  - 统计范围：近30天或全部数据（取短）

样式：
  - 背景深色（#0d1117），与主程序赛博朋克风格一致
  - 字体白色，网格线 #21262d
  - 输出格式 PNG，dpi=100
```

### 依赖

```
matplotlib
pandas  （用于数据聚合，非必须，可用纯 Python 列表）
```

安装：`pip install matplotlib pandas`（在 work_health env 内）

## src/health_dashboard.py

**窗口**：固定 900 × 750，非全屏，居中显示

```
┌─ 标题行 ─────────────────────────────────────────────────────────┐
│  📊 健康管理                                          [刷新报表] │
├────────────────────────────────────────────────────────────────┤
│  今日录入                                                        │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  ⚖️ 体重 (kg)   [________94.7________]                     │   │
│  │  🩸 收缩压       [________113________] mmHg               │   │
│  │  🩸 舒张压       [________80_________] mmHg               │   │
│  │  💓 心率         [________73_________] BPM                │   │
│  │                                                                │   │
│  │              [  保存今日指标  ] ✓                            │   │
│  └──────────────────────────────────────────────────────────┘   │
│                                                                  │
│  趋势报表                                                        │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  (health_report.png)                                      │   │
│  │  若图片不存在：显示"暂无报表，点击上方刷新按钮生成"           │   │
│  └──────────────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────┘
```

### 行为

- **加载**：读取今日已有记录，预填表单；读取 `health_report.png` 展示
- **保存**：写入 `health_data.json` → 启动 `scripts/report.py` 子进程 → 刷新图片
- **刷新**：手动点"刷新报表"时重新运行 `report.py` 并刷新图片
- **关闭**：清理窗口，无其他副作用

### report.py 启动方式

```python
import subprocess, sys, os

script_path = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts", "report.py"
)
subprocess.Popen([sys.executable, script_path], 
                 creationflags=subprocess.DETACHED_PROCESS)
```

`DETACHED_PROCESS` 分离子进程，主程序不等结果。

## src/view.py 改动

```python
def show_health_dashboard():
    """打开健康管理窗口（录入 + 趋势图）。"""
    from health_dashboard import HealthDashboard
    HealthDashboard(tk_root).show()
```

## src/main.py 改动

```python
def record_health_data_threaded(icon, item):
    """打开健康管理窗口。"""
    gui_queue.put(show_health_dashboard)
```

## 首次启动逻辑（main.py）

```python
report_img = os.path.join(ASSETS_DIR, "health_report.png")
if not os.path.exists(report_img):
    subprocess.Popen([sys.executable, 
                      os.path.join(BASE_DIR, "scripts", "report.py")],
                     creationflags=subprocess.DETACHED_PROCESS)
```

## Files Changed

| 文件 | 变更 |
|------|------|
| `scripts/report.py` | 新增，依赖 matplotlib/pandas |
| `src/health_dashboard.py` | 新增，健康管理窗口 |
| `src/view.py` | 新增 `show_health_dashboard()` |
| `src/main.py` | 托盘入口改为 dashboard；首次启动检查图片 |
| `config.json` | 无需改动 |
| `ARCHITECTURE.md` | 新增 scripts/ 目录说明，更新目录树 |
