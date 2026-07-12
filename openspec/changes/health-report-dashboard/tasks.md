# Tasks: health-report-dashboard

## Task List

- [x] **[安装依赖]** 在 work_health conda 环境中安装 matplotlib 和 pandas

  ```bash
  conda activate work_health
  pip install matplotlib pandas
  ```

- [x] **[scripts/report.py]** 创建独立报告生成脚本

  - 读取 `src/health_data.json`
  - 提取近30天数据（或全部，取较短）
  - 绘制4条线图表（体重/收缩压/舒张压/心率）
  - 输出到 `assets/health_report.png`
  - 深色主题背景（#0d1117），白色字体
  - 双 Y 轴：左 Y 体重，右 Y 血压+心率
  - 图表下方显示统计摘要
  - 创建 scripts/ 目录（若不存在）

- [x] **[src/health_dashboard.py]** 创建健康管理窗口

  - 窗口 900×750，居中，非全屏
  - 上方：今日录入表单（体重/收缩压/舒张压/心率）
  - 表单预填今日已有数据（若有）
  - 保存按钮：写入 health_data.json → 触发 report.py → 刷新图片
  - 下方：趋势图展示（PhotoImage 加载 health_report.png）
  - 若图片不存在，显示提示文字
  - 右上角：刷新报表按钮
  - 关闭按钮（×），清理窗口

- [x] **[src/view.py]** 添加入口函数

  - 新增 `show_health_dashboard()` 函数
  - 导入并实例化 `HealthDashboard`
  - 使用现有的窗口单例模式（防止重复打开）

- [x] **[src/main.py]** 改造托盘菜单和首次启动逻辑

  - `record_health_data_threaded` 改为调用 `show_health_dashboard()`
  - 添加首次启动检查：若 `health_report.png` 不存在，自动生成
  - 清理已废弃的 `is_autostart_enabled()` 和 `toggle_autostart()` 函数

- [ ] **[测试验收]** 功能验证

  - 托盘菜单点击"记录今日指标" → 健康管理窗口正常打开
  - 填写表单并保存 → health_data.json 更新
  - 保存后 → 趋势图刷新显示最新数据
  - 手动点击"刷新报表" → 图片重新生成
  - 程序首次启动（无 health_report.png）→ 自动生成图片
