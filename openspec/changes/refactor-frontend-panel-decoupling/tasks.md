# Tasks: refactor-frontend-panel-decoupling

## Task List

- [ ] **[ui_left.py]** `LeftTipPanel` 新增 `rest_mode` 参数
  - 在 `__init__` 中添加 `rest_mode=False` 形参
  - 在 `refresh_ui()` 中添加分支：`rest_mode=True` 时直接在 `content_area` 渲染 4 个核心项（愿景/反愿景/1年目标/1月项目）+ 金句，无滚动容器
  - `rest_mode=True` 时**不显示**晨间冲刺徽章
  - 样式（颜色/字体/padding）需与 `window.py` 的 `_fill_life_game()` 对齐

- [ ] **[ui_right.py]** `RightHealthPanel` 新增 `expect_input` 参数
  - 在 `__init__` 中添加 `expect_input=False` 形参
  - 底部提示文字根据参数分支：`expect_input=True` → "请在休息前填写今日指标"，`False` → 保持现有提示

- [ ] **[window.py]** 重构 `_build_life_game_panel()`
  - 删除所有内联代码（`_fill_life_game()` 调用点之前的辉光边框/容器/标题代码）
  - 改为实例化 `LeftTipPanel(parent, mode_name=self.mode_name, rest_mode=True)`
  - `self.life_game_panel = LeftTipPanel(...)` 保存引用
  - `self.life_game_panel.wrapper.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=8)` 布局

- [ ] **[window.py]** 重构 `_build_health_panel()`
  - 删除所有内联代码（`_build_health_inputs()` 调用点之前的辉光边框/容器/标题代码）
  - 改为实例化 `RightHealthPanel(parent, expect_input=self.expect_input)`
  - `self.health_panel = RightHealthPanel(...)` 保存引用
  - `self.health_panel.wrapper.grid(row=0, column=2, sticky="nsew", padx=(8, 0), pady=8)` 布局

- [ ] **[window.py]** 删除内联实现函数
  - 删除 `_fill_life_game(self, parent)` 函数
  - 删除 `_build_health_inputs(self, parent)` 函数

- [ ] **[window.py]** 验证 `_save_health_data()` 调用链
  - 确认 `self.health_panel.get_real_values()` 仍然工作（接口不变）

- [ ] **[ARCHITECTURE.md]** 更新组件职责
  - `ReminderWindow` 描述改为：委托 `LeftTipPanel` / `RightHealthPanel` 渲染人生游戏和健康指标面板
  - `LeftTipPanel` 新增 `rest_mode` 参数说明
  - `RightHealthPanel` 新增 `expect_input` 参数说明

- [ ] **[测试]** 对比验收
  - 运行 `--test` 模式触发休息界面
  - 截图对比：重构前后的左面板（人生游戏）和右面板（健康指标）外观是否一致
  - 晨间模式（`--mock-hour 6`）验证不显示晨间徽章
