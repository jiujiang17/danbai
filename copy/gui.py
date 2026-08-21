"""Step 1: minimal Qt window shell for rebuilding the GUI.

本模块是蛋白纯化实验 GUI 的第一步：搭建一个最简的 Qt 窗口骨架。
后续步骤会在此基础上逐步添加页面内容、数据绑定和交互逻辑。
"""

import sys  # sys 模块用于获取命令行参数，QApplication 需要用 sys.argv 初始化

# PySide6 是 Qt for Python 的官方绑定库，Qt 是目前最流行的跨平台 GUI 框架之一。
# QtWidgets 模块包含了所有可视化的 UI 控件（按钮、标签、布局等）。
from PySide6.QtWidgets import (
    QApplication,     # 应用程序类：管理整个 GUI 应用的生命周期、事件循环和全局状态
    QGroupBox,        # 分组框：带标题的容器控件，自动绘制一个带标题的边框，
                      #   用于将语义相关的控件归为一组（如"摄像头区域""任务区域"），
                      #   视觉上让用户一眼看出控件的归属关系
    QHBoxLayout,      # 水平布局：将子控件从左到右依次排列
    QLabel,           # 标签控件：用于显示静态文本或图片
    QMainWindow,      # 主窗口类：自带菜单栏、工具栏、状态栏的标准应用窗口框架
    QPushButton,      # 按钮控件：用户点击触发操作的控件
    QStackedWidget,   # 堆叠窗口：像一叠扑克牌，可以放入多个 QWidget 页面，
                      #   但同一时刻只显示其中一页，通过 setCurrentIndex(n) 切换，
                      #   非常适合实现"多页面切换"效果（如导航栏切换不同功能页）
    QVBoxLayout,      # 垂直布局：将子控件从上到下依次排列
    QWidget,          # 基础控件类：所有可视化控件的基类，也可作为容器使用
)

def main() -> None:
    """GUI 应用的主入口函数。

    该函数按顺序完成以下工作：
    1. 创建 QApplication 实例（每个 Qt 应用有且仅有一个）
    2. 创建主窗口并设置基本属性
    3. 构建窗口内的控件树（中央控件 → 布局 → 子控件）
    4. 显示窗口并启动事件循环
    """
    # ============================================================
    # 第一步：创建 QApplication 实例
    # ============================================================
    # QApplication 是每个 Qt GUI 应用的"大脑"，它负责：
    #   - 管理所有窗口的生命周期
    #   - 分发鼠标、键盘等用户事件给对应的控件
    #   - 维护全局状态（如剪贴板、调色板、字体等）
    # sys.argv 是 Python 的命令行参数列表，Qt 可以从中解析一些内置选项
    # （如 --style=fusion 来指定界面风格），所以必须传入。
    # 一个进程中只能创建一个 QApplication，否则会崩溃。
    app = QApplication(sys.argv)

    # ============================================================
    # 第二步：创建主窗口并设置基本属性
    # ============================================================
    # QMainWindow 是 Qt 提供的"标准主窗口"框架，它自带：
    #   - menuBar()     菜单栏（顶部，如"文件""编辑""帮助"）
    #   - toolBar()     工具栏（菜单栏下方，放快捷操作按钮）
    #   - statusBar()   状态栏（底部，显示提示信息）
    #   - centralWidget 中央区域（放核心业务内容，也就是我们真正要布局的地方）
    # 如果不需要这些"框架功能"，也可以用普通的 QWidget 作为顶层窗口。
    window = QMainWindow()

    # setWindowTitle()：设置窗口标题栏上显示的文字。
    # 这个标题会出现在任务栏、窗口标题栏以及 Alt+Tab 切换列表中。
    window.setWindowTitle("蛋白纯化实验运行中")

    # resize()：设置窗口的初始大小（宽度, 高度），单位是像素。
    # 1280×720 是常见的 16:9 比例，适合大多数显示器。
    # 注意：这只是初始大小，用户可以通过拖拽窗口边缘来改变它。
    window.resize(1280, 720)

    # setMinimumSize()：设置窗口的最小尺寸（宽度, 高度），单位是像素。
    # 960×600 确保窗口即使被用户缩小，也不会小到让界面布局错乱。
    # 与 resize() 的区别：
    #   - resize()         控制的是"一开始有多大"
    #   - setMinimumSize() 控制的是"最小能缩到多小"
    # 两者配合，既给了用户合理的初始体验，又防止了极端缩小导致的显示问题。
    window.setMinimumSize(960, 600)

    # ============================================================
    # 第三步：构建中央控件树
    # ============================================================
    # QMainWindow 不能直接在上面放布局（layout），必须通过一个"中央控件"来承载。
    # 理解这个层级关系：
    #   QMainWindow（画框）
    #     └── centralWidget / QWidget（画布）—— 必须存在
    #           └── QVBoxLayout（垂直布局管理器）—— 决定画布上内容的排列方式
    #                 ├── QHBoxLayout（水平布局，放导航按钮）
    #                 │     ├── QPushButton("工作信息")
    #                 │     └── QPushButton("坐标点位设置")
    #                 └── QStackedWidget（堆叠页面容器，随导航按钮切换内容）
    #                       ├── 页面0: work_page（工作信息页）
    #                       └── 页面1: coordinate_page（坐标点位设置页）
    central = QWidget()                      # 创建一个空的 QWidget 作为"画布"
    window.setCentralWidget(central)         # 将画布安装到主窗口的中央区域
    layout = QVBoxLayout(central)            # 在画布上安装垂直布局管理器

    # ============================================================
    # 第四步：添加导航按钮行（水平布局）
    # ============================================================
    # QHBoxLayout 是水平布局，子控件从左到右依次排列。
    # 这里创建一个水平布局来放置两个页面切换按钮。
    navigation = QHBoxLayout()

    # addWidget()：将控件添加到布局中，布局会自动管理控件的位置和大小。
    # 当窗口大小改变时，布局会自动调整子控件的位置和尺寸，无需手动计算。
    # 将按钮保存为变量，后续需要给它们连接信号（点击时切换页面）。
    work_button = QPushButton("工作信息")                # 导航按钮：切换到工作信息页
    coordinate_button = QPushButton("坐标点位设置")      # 导航按钮：切换到坐标点位设置页
    navigation.addWidget(work_button)
    navigation.addWidget(coordinate_button)

    # addStretch()：在布局中添加一个"弹性空间"。
    # 这个空间会吸收所有多余的空白区域，把前面的按钮"挤"到左边。
    # 没有 stretch 时，按钮会被拉伸填满整行；
    # 有 stretch 时，按钮保持自身合适大小，右侧留白。
    navigation.addStretch()

    # addLayout()：将一个子布局添加到父布局中。
    # 这里把水平导航行嵌入到垂直布局的顶部位置。
    layout.addLayout(navigation)

    # ============================================================
    # 第五步：创建堆叠页面容器（QStackedWidget）
    # ============================================================
    # QStackedWidget 像一个"页面栈"：它可以容纳多个 QWidget 子页面，
    # 但同一时刻只显示其中一个。通过 setCurrentIndex(索引) 来切换。
    # 索引从 0 开始计数，与 Python 列表索引一致。
    # 这里用它实现"点击导航按钮 → 切换显示不同功能页面"的效果。
    pages = QStackedWidget()

    # --- 页面 0：工作信息页 ---
    # 该页面使用水平布局，分为左右两个等宽区域：
    #   左侧：摄像头实时画面（QGroupBox 带标题边框）
    #   右侧：当前任务状态（QGroupBox 带标题边框）
    work_page = QWidget()
    work_layout = QHBoxLayout(work_page)

    # QGroupBox 是一个带标题的容器控件，它会自动绘制一个矩形边框，
    # 并在边框的左上角显示标题文字，适合把相关控件"圈"在一起。
    # 左侧：摄像头实时画面区域
    camera_box = QGroupBox("摄像头实时画面")
    camera_layout = QVBoxLayout(camera_box)  # 在分组框内部使用垂直布局
    camera_layout.addWidget(QLabel("第 3 步：这里显示摄像头画面。"))
    # addWidget(box, 1)：第二个参数 1 是 stretch factor（拉伸因子），
    # 表示该控件在水平方向上占据 1 份空间。左右两个分组框各占 1 份，
    # 意味着它们等分水平空间（1:1 比例）。
    work_layout.addWidget(camera_box, 1)

    # 右侧：当前任务状态区域
    task_box = QGroupBox("当前任务")
    task_layout = QVBoxLayout(task_box)  # 在分组框内部使用垂直布局
    task_layout.addWidget(QLabel("第 3 步：这里显示液位检测和机械臂任务状态。"))
    work_layout.addWidget(task_box, 1)  # stretch=1，与左侧等宽

    pages.addWidget(work_page)  # 将工作信息页添加到堆叠容器中，索引为 0

    # --- 页面 1：坐标点位设置页 ---
    # 该页面使用垂直布局，顶部放置标题，下方留空（后续加入输入框和表格）。
    coordinate_page = QWidget()
    coordinate_layout = QVBoxLayout(coordinate_page)

    # 页面标题，使用 setStyleSheet 设置字体大小和加粗
    # setStyleSheet 接受一段 CSS 风格的字符串，Qt 使用类似的语法来美化控件外观
    coordinate_title = QLabel("点位坐标设置")
    coordinate_title.setStyleSheet("font-size: 24px; font-weight: bold;")
    coordinate_layout.addWidget(coordinate_title)

    coordinate_layout.addWidget(QLabel("第 4 步：这里将加入固定点位和坐标输入框。"))
    # addStretch()：在标题和占位标签下方添加弹性空间，
    # 把上方内容"推"到顶部，避免内容在垂直方向上被拉伸散开
    coordinate_layout.addStretch()

    pages.addWidget(coordinate_page)  # 将坐标点位设置页添加到堆叠容器中，索引为 1

    # ============================================================
    # 第五步（续）：连接导航按钮信号，实现页面切换
    # ============================================================
    # Qt 使用"信号与槽"（Signal & Slot）机制实现控件间的通信：
    #   - 信号（Signal）：控件在特定事件发生时发出的通知（如按钮被点击）
    #   - 槽（Slot）：接收信号并执行相应操作的函数
    #   - connect()：将信号和槽绑定在一起
    #
    # clicked 是 QPushButton 的"被点击"信号，当用户点击按钮时自动发出。
    # lambda 是一个匿名函数，这里用它来调用 pages.setCurrentIndex(n)，
    # 因为 connect 不能直接写成 connect(pages.setCurrentIndex)（参数不匹配）。
    #
    # setCurrentIndex(0)：切换到堆叠容器的第 0 页（工作信息页）
    work_button.clicked.connect(lambda: pages.setCurrentIndex(0))
    # setCurrentIndex(1)：切换到堆叠容器的第 1 页（坐标点位设置页）
    coordinate_button.clicked.connect(lambda: pages.setCurrentIndex(1))

    # 将堆叠页面容器添加到主布局中，stretch=1 表示它占据剩余的全部垂直空间
    layout.addWidget(pages, 1)

    # ============================================================
    # 第六步：显示窗口并启动事件循环
    # ============================================================
    # show()：将窗口显示在屏幕上。
    # 默认情况下，Qt 窗口创建后是隐藏的，必须显式调用 show() 才能看到。
    # 调用 show() 后，窗口会出现在屏幕上，但程序不会阻塞在这里。
    window.show()

    # exec()：启动 Qt 的"事件循环"（event loop）。
    # 这是整个 GUI 程序的核心机制：
    #   1. Qt 不断从操作系统获取用户事件（鼠标点击、键盘输入、窗口重绘等）
    #   2. 把事件分发给对应的控件（如按钮被点击 → 触发 clicked 信号）
    #   3. 控件处理完事件后，继续等待下一个事件
    #   4. 这个循环一直运行，直到用户关闭最后一个窗口（或调用 app.quit()）
    # 如果 exec() 返回了，说明用户关闭了所有窗口，程序即将退出。
    # exec() 的返回值（退出码）会传给 sys.exit()，但这里没有显式调用。
    app.exec()

# ============================================================
# Python 模块入口保护
# ============================================================
# `if __name__ == "__main__":` 是 Python 的标准写法：
#   - 当直接运行本文件时（python gui.py），__name__ 变量的值为 "__main__"，
#     条件成立，执行 main() 启动 GUI。
#   - 当本文件被其他模块 import 时，__name__ 的值为模块名 "gui"，
#     条件不成立，main() 不会执行，避免意外启动窗口。
if __name__ == "__main__":
    main()