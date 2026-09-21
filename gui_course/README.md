# 用三天学会编写 Danbai 风格的 PySide6 GUI

这是一套独立的学习代码。它不会导入 `arm_part.py`，也不会打开真实相机，
因此可以放心运行和修改。现有生产界面 `gui.py` 没有被改动。

## 三天后的目标

你将能够独立写出一个包含以下内容的桌面界面：

- 主窗口、侧边导航和多页面切换
- 主摄像头与辅助摄像头预览区域
- 十个试管状态卡片及响应式排列
- 参数设置页面
- 信号与槽、定时刷新和状态更新
- 按 `pages / widgets / services` 拆分代码

这里的“完成 GUI”指完成可交互的学习版界面。真实摄像头、ROI 编辑、
机械臂控制和生产数据持久化属于后续集成内容。

## 环境与运行

所有命令都从项目根目录执行：

```powershell
.\.venv\Scripts\python.exe gui_course\day1_basic\01_first_window.py
.\.venv\Scripts\python.exe gui_course\day1_basic\02_layouts.py
.\.venv\Scripts\python.exe gui_course\day1_basic\03_navigation_and_signals.py

.\.venv\Scripts\python.exe -m gui_course.day2_widgets.app
.\.venv\Scripts\python.exe -m gui_course.day3_complete.app
```

如果系统找不到 PySide6，先在项目根目录执行：

```powershell
uv sync
```

## 推荐节奏

### 第一天：先把窗口搭出来（约 2 小时）

1. 运行 `day1_basic/01_first_window.py`，认识 `QApplication`、`QMainWindow`。
2. 运行 `02_layouts.py`，观察布局怎样随窗口变化。
3. 运行 `03_navigation_and_signals.py`，理解信号、槽和页面切换。
4. 完成当天 README 末尾的练习。

### 第二天：把重复界面封装成组件（约 2～3 小时）

1. 阅读 `CameraPanel`：图像如何保持比例。
2. 阅读 `TubeCard`：一个类如何表示十个相似控件。
3. 阅读 `MonitorDemo`：怎样用定时器刷新模拟数据。
4. 改变窗口宽度，观察试管卡片自动改变列数。

### 第三天：组装模块化完整界面（约 3 小时）

1. 从 `app.py` 开始，沿导入顺序阅读代码。
2. 画出 `FakeRuntime -> MainWindow -> MonitorPage` 的数据流。
3. 修改设置页参数，观察监控页状态变化。
4. 运行无界面测试，理解“界面可测试”意味着什么。

## 建议的阅读方法

不要从第一行一直读到最后一行。每个文件只回答三个问题：

1. 这个类负责什么？
2. 它接收什么输入，发出什么信号？
3. 它不应该负责什么？

遇到不理解的 Qt 类，先打印或改变一个属性观察结果，再继续阅读。

## 课程与生产代码的对应关系

| 学习版 | 当前 `gui.py` 中的概念 |
| --- | --- |
| `CameraPanel` | 相机标题、画面缩放和状态展示 |
| `TubeCard` | `RunningTubeCard` / 液位展示 |
| `MonitorPage` | `_build_monitor_page` 及响应式试管布局 |
| `SettingsPage` | 检测参数设置页面 |
| `FakeRuntime` | 生产程序传给 GUI 的帧与运行状态 |
| `MainWindow` | `RuntimeGui` 的界面组织部分 |

完成课程后，再拆生产版 `gui.py` 时，就可以沿着这些职责逐步迁移，
而不是一次改动三千多行代码。

