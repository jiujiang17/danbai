# 第三天：完整组装与测试

运行完整学习版：

```powershell
.\.venv\Scripts\python.exe -m gui_course.day3_complete.app
```

运行无界面测试：

```powershell
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\python.exe -m unittest gui_course.tests.test_complete_gui -v
```

## 从入口开始阅读

按下面的顺序读，不要一开始就钻进所有细节：

1. `app.py`：程序如何启动。
2. `main_window.py`：页面和数据源如何连接。
3. `pages/monitor_page.py`：监控页怎样组织三个画面和十张卡片。
4. `pages/settings_page.py`：用户输入怎样变成信号。
5. `services/fake_runtime.py`：模拟帧和状态从哪里产生。
6. `widgets/`：具体控件怎样绘制和更新。

## 数据流

```text
FakeRuntime
  ├─ frame_ready ─────────────> MonitorPage.set_frame()
  └─ tubes_updated ───────────> MonitorPage.set_tube_states()

SettingsPage
  ├─ interval_changed ────────> FakeRuntime.set_interval()
  └─ threshold_changed ───────> FakeRuntime.set_low_threshold()

MonitorPage.pause_requested ──> FakeRuntime.set_paused()
```

`MainWindow` 只负责把这些信号连接起来。它不生成图像，也不绘制试管卡片。

## 响应式行为

- 宽度大于等于 1000：主画面在左，两个辅助画面在右；试管为 5 列。
- 宽度小于 1000：主画面在上，两个辅助画面并排在下；试管为 2 列。
- 改变布局时复用现有控件，所以液位、按钮状态和信号连接不会丢失。

## 真实工程中需要替换什么

只替换 `FakeRuntime`，让真实后台发出相同含义的数据即可。真实采集应在后台线程运行，
通过 Qt signal、队列或项目已有回调把结果送回主线程；后台线程不要直接修改 QWidget。

本课程刻意没有导入 `arm_part.py`、`camera_picker.py` 或生产配置文件。

## 今日练习

1. 在设置页增加“显示单位”选项，并传给监控页。
2. 给状态卡增加最近更新时间。
3. 添加第三个“关于课程”页面。
4. 修改测试，验证新增页面可以切换。
5. 关闭窗口后检查定时器是否已经停止。

完成标准：能不看本课程代码，从空文件写出 `QMainWindow + 侧栏 + QStackedWidget`，
并能说明为什么设备访问、业务状态和 QWidget 应分开。

