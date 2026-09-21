# danbai

## 机械臂线路速度

在 GUI 的“检测设置 → 机械臂运动速度”中修改左臂 L/J、右臂 L/J 速度，
点击“保存机械臂速度”写入项目根目录 `.env`，从下一条线路生效，无需重启。
正在执行的线路使用开始时的速度快照，途中保存不会改变该线路剩余动作的速度。

在项目根目录 `.env` 中设置四条 `_run_left/right_line_1_5/6_10` 线路的速度：

```dotenv
LEFT_ARM_L_SPEED=20
LEFT_ARM_J_SPEED=20
RIGHT_ARM_L_SPEED=30
RIGHT_ARM_J_SPEED=20
```

`L` 对应 `rm_movel`，`J` 对应 `rm_movej`。值为 SDK 的速度百分比，必须是 1～100 的整数。
同一机械臂的同类运动统一使用该值，初始值取这四条线路原有的各类最低速度。
每条线路开始前直接读取 `.env` 中的四个速度配置，避免旧的系统环境变量覆盖界面设置。
缺少配置时使用上面的默认值。
这些配置只控制上述四条线路，其他独立运动函数不受影响。

## 选择多台相机中的一台

仅查看界面、选择相机和编辑配置（不会连接机械臂）：

```powershell
.\.venv\Scripts\python.exe gui.py
```

在“工作信息”页点击“选择相机”：

1. 弹窗默认扫描编号 0～15，逐台获取缩略图；范围可以扩大到 63。
2. 点击缩略图即可停止扫描并预览这一台相机。用手遮住目标镜头确认画面。
3. 点击“使用此相机”。有已有框选时，需要确认是否保留，再到“试管框选”页检查视角。
4. “扫描 / 刷新缩略图”可以重新扫描；“取消”会尝试重新连接之前的来源。

支持输入相机编号、视频文件路径或 RTSP 地址后预览。备注名仅在本次程序运行期间保留，
不把可变的相机编号作为永久设备身份，也不自动记住编号并在下次启动时连接。
缩略图是扫描时拍摄的静态图，只有选中的相机会持续实时预览。

运行视觉检测、使用虚拟机械臂动作：

```powershell
.\.venv\Scripts\python.exe main.py --arm-mode virtual
```

`main.py` 默认先显示 GUI 和相机选择弹窗，选好相机后继续初始化。
取消选择或没有相机时，窗口仍然可以使用。`main.py` 默认的 `real` 模式
在相机选择和框选完成后仍会初始化真实机械臂；只测试界面时请使用上面的命令。

运行开始后，先暂停并 Reset，等待当前机械臂任务结束，才能切换相机。
录像启用期间不允许切换相机，避免画面尺寸改变。视频读取失败时暂停任务派发并保留窗口，
这不会撤销机械臂已经收到的运动指令。

本地相机扫描和预览使用同一后端，避免后端之间编号不一致。
默认使用 `auto`：Windows 使用 DirectShow，Linux 使用 V4L2。
Windows 需要尝试 Media Foundation 后端时运行：

```powershell
.\.venv\Scripts\python.exe main.py --arm-mode virtual --backend msmf
```

Linux 在已安装项目依赖的桌面环境中运行：

```bash
python3 gui.py
python3 main.py --arm-mode virtual
# 也可显式指定 Linux 后端
python3 main.py --arm-mode virtual --backend v4l2
```

Linux 需要系统识别相机并允许当前用户访问对应的 `/dev/video*` 设备。
输入框也支持 `/dev/video0` 等设备路径。`dshow`、`msmf` 仅适用于 Windows，
`v4l2` 仅适用于 Linux；一般保持默认 `auto` 即可。
相机选择的跨平台逻辑有模拟测试覆盖，Linux 实际画面仍需在目标机器上验证。

设备不出现时，可以扩大扫描范围、刷新列表，或关闭其他占用相机的程序。
扫描和采集在后台执行；个别驱动连接等待较久时界面仍可响应，
但后续相机操作需等当前驱动调用返回。命令行模式 `--no-gui` 仍直接使用传入的视频来源。

完整的无硬件回归测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

只运行相机测试：

```powershell
.\.venv\Scripts\python.exe -m unittest tests.camera.test_camera_picker -v
```
