# Danbai 工程地图

## 入口与依赖

- `main.py`：四路/十路试管液位运行入口，连接 GUI、相机、视觉稳定器、动作队列和结果 JSON。默认 `--gui --arm-mode real`，因此自动化验证必须显式传 `--arm-mode virtual`。
- `gui.py`：PySide6 运行界面、ROI/坐标/试剂/检测设置、三路相机画面和手动点位交互。直接运行只查看和编辑界面，不会自行加载 `arm_part.py`。
- `vision_functions.py`：液面检测、ROI 与背光板坐标换算、稳定/显示校准、动作调度器、绘制和 JSON 输出。
- `arm_part.py`：真实设备动作。模块导入阶段读取已应用坐标与 `.env`，实例化 SDK 并连接左右机械臂；线路内部还会访问串口设备。
- `camera_backend.py`：Windows/Linux 的 OpenCV 后端选择及曝光值转换。
- `camera_picker.py`：相机扫描、缩略图、实时预览、切换和重连。
- `arm_speed_settings.py`：不加载硬件即可读取/原子保存四项机械臂速度。
- `detection_settings.py`：不加载 GUI 或硬件即可读取二次吸液量。
- `vision_part.py`：较早的单路视觉命令行入口；修改前先确认请求是否针对当前 `main.py` 流程。

依赖由 `pyproject.toml`/`uv.lock` 管理，Python 要求 3.12 及以上，核心依赖为 NumPy、OpenCV、PySerial、PySide6 和睿尔曼机械臂 SDK。

## 数据与配置

- `.env`：左右臂 IP/端口、Modbus 串口/波特率、动作等待时间、L/J 速度。速度限定为 1–100 的整数，并在每条线路开始时取得快照。
- `.env.example`：可提交的字段说明和安全模板，不含现场私密值。
- `vision_json/detection_settings.json`：液位阈值、低液位持续时间、层切换时间、左臂队列延迟和二次吸液量。
- `vision_json/tube_rois.json`：版本化的命名 ROI 记录；包含活动记录 ID、1–10 号试管、上下层、绝对 ROI、背光板归一化 ROI、帧尺寸及截图文件名。
- `vision_json/reagents.json`：试剂盘位置与显示名称。
- `points_json/coordinate_points.json`：GUI 坐标记录和已应用记录；`arm_part.py` 要求九个命名基准点完整存在。
- `points_json/coordinate_history.json` 与 `points_json/archives/`：坐标变更历史及归档。
- `output/four_tube_line_control.json`：供上位机读取和追溯的运行状态输出。
- `log/reagent_addition_history.json`、`app.log`、`log/app.log`：运行历史和日志；通常不应作为功能实现输入。

注意路径风格不完全一致：部分模块使用 `Path(__file__)` 锚定工程目录，`vision_functions.TUBE_ROI_CONFIG_PATH` 等仍使用相对路径。测试或运行时应把工作目录设为仓库根目录。

## 核心运行关系

1. 相机帧识别中央背光板，并将保存的归一化 ROI 映射到当前画面。
2. 每根试管用 `LiquidLevelStabilizer` 抑制单帧异常、确认真实跳变，并短暂保留丢失检测前的稳定值。
3. 稳定液位持续低于阈值后，`LineActionWorker` 排队对应右臂加液线路；同一试管不会重复排队。
4. 右臂线路完成后记录试剂添加，并排队 `N + 10` 的左臂搬运线路。左臂任务优先执行。
5. 左臂承载相机，移动到上下层照明位或执行搬运时，检测和层切换必须与动作状态协调。
6. `LiquidLevelDisplayCalibration` 在触发时记录显示 0%，整条右臂线路完成后才采样显示 100%；调度阈值始终使用未显示重映射的稳定比例。

## 测试路由

- `tests/vision/test_liquid_level_stabilizer.py`：稳定器、跳变确认、缺失保持、阈值回滞、补液显示校准。
- `tests/camera/test_camera_picker.py`：跨平台后端、资源释放、切换竞态、重连、曝光、无相机启动和虚拟模式整合。
- `tests/gui/test_responsive_tube_layout.py`：响应式布局、三相机视图、固定相机 ROI 和试剂名转义。
- `tests/gui/test_layer_tube_info_retention.py`：上下层切换时非活动层信息保留。
- `tests/hardware/test_arm_speeds.py`、`tests/hardware/test_arm_speed_settings.py`：速度解析、原子保存及动作速度传递；使用假 SDK，不能改成真实连接测试。
- `tests/hardware/test_secondary_aspiration_settings.py`：1–10 ml 校验、GUI 持久化及分批吸液动作。

新增行为时把测试放到最接近的现有文件；只有形成新的独立子系统时才新建测试模块。
