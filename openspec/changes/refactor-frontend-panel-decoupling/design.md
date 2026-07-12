# Design: refactor-frontend-panel-decoupling

## Context

`ReminderWindow`（`window.py`）内部使用内联函数 `_build_life_game_panel()` / `_fill_life_game()` 和 `_build_health_inputs()` 构建两个面板，与独立封装的 `LeftTipPanel`（`ui_left.py`）和 `RightHealthPanel`（`ui_right.py`）**代码重复且逻辑不统一**。

`LeftTipPanel` 和 `RightHealthPanel` 虽然已在 `window.py` 顶部 import（第 22-23 行），但**从未实例化**：

```python
# window.py 第 22-23 行（已导入但未使用）
from ui_left import LeftTipPanel
from ui_right import RightHealthPanel
```

### 两套实现的差异

| 维度 | 内联实现 (`window.py`) | 独立面板类 (`ui_*.py`) |
|------|------------------------|------------------------|
| 人生游戏 | 仅显示 4 个核心项，无滚动 | 显示全部 SYNTHESIS_QUESTIONS，有滚动 |
| 晨间徽章 | **无** | **有**（mode_name=="morning_routine"） |
| 健康输入 | 仅 4 个字段，无图标/单位标签 | 完整布局（图标+标签+单位），有历史占位符 |
| 数据获取 | 直接读 Entry DOM | `get_real_values()` 返回 dict + dirty 标记 |
| 适用场景 | 仅休息界面 | 通用（侧栏/录入等多种场景） |

## Solution

**不合并为一套，而是让 `ReminderWindow` 调用独立面板类**，通过构造参数区分场景。

### 变更 1：`LeftTipPanel` 新增 rest 模式参数

```python
class LeftTipPanel:
    def __init__(self, parent, mode_name="default", rest_mode=False):
```

- `rest_mode=True` 时：
  - **不创建滚动容器**（`canvas` / `scrollbar`），直接在 `content_area` 渲染 4 个核心项
  - **不显示晨间冲刺徽章**（该徽章仅在侧栏场景有意义）
  - 显示核心项（愿景/反愿景/1年目标/1月项目）+ 金句，与 `window.py` 的 `_fill_life_game()` 行为对齐

- `rest_mode=False`（默认）：保持现有行为不变

### 变更 2：`RightHealthPanel` 新增 expect_input 参数

```python
class RightHealthPanel:
    def __init__(self, parent, expect_input=False):
```

- `expect_input=True` 时：底部提示改为"请在休息前填写今日指标"
- `expect_input=False`（默认）：保持现有提示不变
- `get_real_values()` 已存在，直接复用

### 变更 3：`ReminderWindow._build_life_game_panel()` 改用 `LeftTipPanel`

```python
def _build_life_game_panel(self, parent):
    # 删除所有内联代码
    self.life_game_panel = LeftTipPanel(parent, mode_name=self.mode_name, rest_mode=True)
    self.life_game_panel.wrapper.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=8)
```

- 移除 `_fill_life_game()` 函数（所有逻辑迁移到 `LeftTipPanel.rest_mode=True` 分支）
- `wrapper.grid(...)` 替代原来的 `panel_outer.grid(...)` 布局

### 变更 4：`ReminderWindow._build_health_panel()` 改用 `RightHealthPanel`

```python
def _build_health_panel(self, parent):
    # 删除所有内联代码
    self.health_panel = RightHealthPanel(parent, expect_input=self.expect_input)
    self.health_panel.wrapper.grid(row=0, column=2, sticky="nsew", padx=(8, 0), pady=8)
```

- 移除 `_build_health_inputs()` 函数
- `health_panel.get_real_values()` 已在 `_save_health_data()` 中使用，无需修改调用方
- `wrapper.grid(...)` 替代原来的 `panel_outer.grid(...)` 布局

### 变更 5：删除内联实现函数

```python
# 删除（代码移至 LeftTipPanel / RightHealthPanel）
def _fill_life_game(self, parent): ...
def _build_health_inputs(self, parent): ...
```

## Data Flow

```
ReminderWindow.__init__(expect_input=...)
    ↓
ReminderWindow.show()
    ↓
ReminderWindow._build_life_game_panel()
    → LeftTipPanel(parent, mode_name, rest_mode=True)
    → self.life_game_panel.wrapper.grid()

ReminderWindow._build_health_panel()
    → RightHealthPanel(parent, expect_input)
    → self.health_panel.wrapper.grid()

ReminderWindow._save_health_data()
    → self.health_panel.get_real_values()   # 已有接口
```

## Files Changed

| 文件 | 变更 |
|------|------|
| `src/ui_left.py` | `LeftTipPanel.__init__` 新增 `rest_mode=False` 参数；`refresh_ui()` 分支渲染 |
| `src/ui_right.py` | `RightHealthPanel.__init__` 新增 `expect_input=False` 参数；底部提示分支 |
| `src/window.py` | 删除 `_fill_life_game`、`_build_health_inputs`；`_build_life_game_panel`/`_build_health_panel` 改为调用面板类 |
| `ARCHITECTURE.md` | 更新组件职责描述，注明 `ReminderWindow` 委托面板组件 |

## Backward Compatibility

- `LeftTipPanel` 和 `RightHealthPanel` 的默认参数保持现有行为不变
- `ReminderWindow` 的外部接口（`show()` 参数）不变
- 现有 `monitor.py` / `view.py` 无需修改

## Risks

- **低风险**：仅调整模块边界，不改变 UI 外观和交互行为
- `window.py` 原有内联样式（颜色/字体/padding）与独立面板类的样式需在 `rest_mode=True` 分支中**严格对齐**，否则视觉会跳变。验收时需对比截图。
