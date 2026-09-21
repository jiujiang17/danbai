# 第一天：窗口、布局、信号与槽

今天先不追求漂亮，也不接触业务逻辑。目标是理解 Qt 程序的骨架。

## 1. 第一个窗口

运行：

```powershell
.\.venv\Scripts\python.exe gui_course\day1_basic\01_first_window.py
```

重点观察：

- 一个进程只需要一个 `QApplication`。
- `QMainWindow` 是窗口外壳，真正内容放在 central widget 中。
- `app.exec()` 启动事件循环；没有它，窗口会一闪而过。

## 2. 使用布局

运行 `02_layouts.py`，拖动窗口边缘。布局会替你计算控件的位置和大小。
GUI 中应优先使用 `QHBoxLayout`、`QVBoxLayout`、`QGridLayout`，而不是手写坐标。

## 3. 信号、槽和页面切换

运行 `03_navigation_and_signals.py`：

- 按钮的 `clicked` 是信号。
- `show_monitor_page` 等函数是槽，也就是信号发生后执行的函数。
- `QStackedWidget` 同时保存多个页面，但每次只展示其中一个。
- `QTimer` 周期性发出 `timeout` 信号，适合短小的界面刷新。

## 今日练习

按顺序完成，遇到困难再看 `solution.py`。

1. 给窗口加一个“帮助”按钮。
2. 增加第三个“历史记录”页面。
3. 点击“暂停”后让计数器停止，再次点击继续。
4. 把窗口缩小，确认按钮和状态文字没有重叠。

完成标准：不看答案，能解释 `QApplication`、布局、信号与槽、
`QStackedWidget`、`QTimer` 各自解决了什么问题。

