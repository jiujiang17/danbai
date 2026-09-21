from Robotic_Arm.rm_robot_interface import *
import json
import logging
import os
import serial
import threading
import time
from pathlib import Path
from arm_speed_settings import read_arm_speeds
from detection_settings import read_secondary_aspiration_ml

logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)


def configure_logging() -> None:
    """为当前 logger 配置终端和文件两个输出位置。"""
    if logger.handlers:
        return
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    for handler in (
        logging.StreamHandler(),
        logging.FileHandler(Path(__file__).with_name("app.log"), encoding="utf-8"),
    ):
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.propagate = False


configure_logging()

COORDINATE_JSON_PATH = Path(__file__).resolve().parent / "points_json" / "coordinate_points.json"
UI_POINT_NAMES = (
    "枪头盘",
    "试剂瓶盘",
    "双层试管架（左臂）",
    "双层试管架（右臂）",
    "垃圾桶",
    "试管盘1号",
    "试管盘2号",
    "试管盘3号",
    "试管盘4号",
)
RIGHT_ARM_UI_POINT_NAMES = frozenset(("枪头盘", "试剂瓶盘", "双层试管架（右臂）", "垃圾桶"))
COORDINATE_FIELDS = ("x", "y", "z", "rx", "ry", "rz")


def load_applied_ui_coordinates() -> dict[str, list[float]]:
    """Load the complete coordinate group explicitly applied in the UI."""
    try:
        payload = json.loads(COORDINATE_JSON_PATH.read_text(encoding="utf-8"))
        applied_record_id = str(payload["applied_record_id"])
        records = payload["records"]
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise RuntimeError("无法读取 UI 已应用的坐标记录。") from error
    record = next(
        (candidate for candidate in records if isinstance(candidate, dict) and str(candidate.get("id")) == applied_record_id),
        None,
    )
    if record is None:
        raise RuntimeError("UI 已应用的坐标记录不存在，请在坐标点位设置中重新应用。")
    points = {str(point.get("name")): point for point in record.get("points", []) if isinstance(point, dict)}
    coordinates: dict[str, list[float]] = {}
    try:
        for point_name in UI_POINT_NAMES:
            point = points[point_name]
            coordinates[point_name] = [float(point[field]) for field in COORDINATE_FIELDS]
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError("UI 已应用的坐标记录不完整，机械臂不会使用该记录。") from error
    return coordinates


def refresh_applied_ui_coordinates() -> None:
    """Refresh base-point globals before a new arm task begins."""
    global qingtou_base_coordinate, bottle_base_coordinate
    global tubejia_left_base_coordinate, tubejia_right_base_coordinate
    global lijitong_base_coordinate
    global tubepan_1_base_coordinate, tubepan_2_base_coordinate
    global tubepan_3_base_coordinate, tubepan_4_base_coordinate
    coordinates = load_applied_ui_coordinates()
    qingtou_base_coordinate = coordinates["枪头盘"]
    bottle_base_coordinate = coordinates["试剂瓶盘"]
    tubejia_left_base_coordinate = coordinates["双层试管架（左臂）"]
    tubejia_right_base_coordinate = coordinates["双层试管架（右臂）"]
    lijitong_base_coordinate = coordinates["垃圾桶"]
    tubepan_1_base_coordinate = coordinates["试管盘1号"]
    tubepan_2_base_coordinate = coordinates["试管盘2号"]
    tubepan_3_base_coordinate = coordinates["试管盘3号"]
    tubepan_4_base_coordinate = coordinates["试管盘4号"]


refresh_applied_ui_coordinates()


# The GUI start/pause control closes this gate immediately.  Every motion and
# Modbus command waits here, preventing an in-progress line from sending its
# next instruction while paused.
_robot_command_allowed = threading.Event()
_robot_command_allowed.set()


def set_robot_command_paused(paused: bool) -> None:
    if paused:
        _robot_command_allowed.clear()
    else:
        _robot_command_allowed.set()


def _wait_for_robot_command() -> None:
    _robot_command_allowed.wait()


class _PausableRobotArm:
    """Forward an SDK arm while gating every motion command."""

    _GATED_METHODS = {"rm_movej", "rm_movel", "rm_movel_offset", "rm_movej_p"}

    def __init__(self, controller) -> None:
        self._controller = controller

    def __getattr__(self, name: str):
        method = getattr(self._controller, name)
        if name not in self._GATED_METHODS or not callable(method):
            return method

        def gated_command(*args, **kwargs):
            _wait_for_robot_command()
            return method(*args, **kwargs)

        return gated_command

def load_env_file(path: str = ".env") -> None:
    """Load simple KEY=VALUE settings without adding a third-party dependency."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as env_file:
        for raw_line in env_file:
            line = raw_line.strip()#strip() 用来去掉字符串开头和结尾的空白字符。空白字符包括空格、换行符 \n、制表符 \t 等
            if not line or line.startswith("#") or "=" not in line:#startswith() 用来判断字符串是否以某段文字开头
                continue
            key, value = line.split("=", 1)#按等号 = 分割字符串，但最多只分割一次。
            os.environ.setdefault(key.strip(), value.strip())


load_env_file(str(Path(__file__).resolve().with_name(".env")))
# 连接设备前验证速度配置；各线路开始时再读取一份独立快照。
read_arm_speeds()
RIGHT_ARM_HOST = os.getenv("RIGHT_ARM_HOST", "192.168.1.19")
RIGHT_ARM_PORT = int(os.getenv("RIGHT_ARM_PORT", "8080"))
LEFT_ARM_HOST = os.getenv("LEFT_ARM_HOST", "192.168.1.18")
LEFT_ARM_PORT = int(os.getenv("LEFT_ARM_PORT", "8080"))
# 实例化RoboticArm类
_right_arm_controller = RoboticArm(rm_thread_mode_e.RM_TRIPLE_MODE_E)
# 创建机械臂连接，打印连接id
handle = _right_arm_controller.rm_create_robot_arm(RIGHT_ARM_HOST, RIGHT_ARM_PORT)
_left_arm_controller = RoboticArm(rm_thread_mode_e.RM_TRIPLE_MODE_E)
# 创建到机械臂控制器的网络连接。请根据实际控制器配置修改 IP 地址和端口。
# handle.id 用于确认 SDK 成功建立连接。
handle_left = _left_arm_controller.rm_create_robot_arm(LEFT_ARM_HOST, LEFT_ARM_PORT)
arm_right = _PausableRobotArm(_right_arm_controller)
arm_left = _PausableRobotArm(_left_arm_controller)
logger.info(handle_left.id)


def move_camera_to_tube_layer(layer_offset: int) -> None:
    """Move the camera-carrying left arm to an upper or lower tube lighting pose."""
    poses = {
        0: [0.052897,-0.392336,-0.016153,1.528,1.439,-0.049],
        5: [0.045399,-0.35408,-0.27014,1.918,1.457,0.374],
    }
    try:
        pose = poses[layer_offset]
    except KeyError as error:
        raise ValueError("layer_offset must be 0 (T1-T5) or 5 (T6-T10)") from error
    logger.info(arm_left.rm_movel(pose, 20, 0, 0, 1))


def run_ui_coordinate_point(point_name: str, pose: list[float]) -> int:
    """Run one coordinate-table pose on its assigned arm for manual calibration."""
    if point_name not in UI_POINT_NAMES:
        raise ValueError(f"未知 UI 点位：{point_name}")
    if len(pose) != 6:
        raise ValueError("位姿必须包含 X、Y、Z、RX、RY、RZ 六个值")
    try:
        target_pose = [float(value) for value in pose]
    except (TypeError, ValueError) as error:
        raise ValueError("位姿必须全部为数字") from error
    arm_name = "右臂" if point_name in RIGHT_ARM_UI_POINT_NAMES else "左臂"
    # This is a deliberate manual-calibration command.  It bypasses the
    # automatic task gate; GUI/main.py permit it only after the scheduler is
    # paused and no paired tube task remains active.
    arm = arm_right if point_name in RIGHT_ARM_UI_POINT_NAMES else arm_left
    result = arm._controller.rm_movel(target_pose, 20, 0, 0, 1)
    logger.info("手动点位运行：%s -> %s，返回码：%s", arm_name, point_name, result)
    if isinstance(result, int) and result != 0:
        raise RuntimeError(f"{arm_name}移动到“{point_name}”失败，SDK 返回码 {result}")
    return result


def run_ui_joint_point(point_name: str, joints: list[float]) -> int:
    """Run one joint-table row on its assigned arm for manual calibration."""
    if point_name not in UI_POINT_NAMES:
        raise ValueError(f"未知 UI 点位：{point_name}")
    if len(joints) != 6:
        raise ValueError("关节数据必须包含 J1 至 J6 六个值")
    try:
        target_joints = [float(value) for value in joints]
    except (TypeError, ValueError) as error:
        raise ValueError("关节数据必须全部为数字") from error
    arm_name = "右臂" if point_name in RIGHT_ARM_UI_POINT_NAMES else "左臂"
    arm = arm_right if point_name in RIGHT_ARM_UI_POINT_NAMES else arm_left
    result = arm._controller.rm_movej(target_joints, 20, 0, 0, 1)
    logger.info("手动关节点位运行：%s -> %s，返回码：%s", arm_name, point_name, result)
    if isinstance(result, int) and result != 0:
        raise RuntimeError(f"{arm_name}运行关节点位“{point_name}”失败，SDK 返回码 {result}")
    return result

gun_command = {
    "电机复位": "3E 30 31 47 36 31 35 38",
    "首次吸液":"3E 30 31 4D 36 36 44 38",
    "二次吸液1ml":"3E 30 31 6E 30 33 45 38 33 35 44 33",
    "吐尽液体":"3E 30 31 70 30 30 30 30 36 31 41 43 0A",
    "退枪头"  : "3E 30 31 51 41 46 44 39",

    "夹爪初始化":"02 06 01 00 00 01 49 C5",
    "夹取":"02 06 01 05 00 5D 59 FD",
    "松开":"02 06 01 05 00 00 98 04"
}
def send_modbus_rtu_data(
    port: str = os.getenv("MODBUS_PORT", "COM7"),
    baudrate: int = int(os.getenv("MODBUS_BAUDRATE", "115200")),
    data_hex: str = "3E 30 31 47 36 31 35 38",
):
    _wait_for_robot_command()
    try:
        # 将十六进制字符串转换为字节数组
        data_bytes = bytes.fromhex(data_hex)
        # 打开串口
        ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            bytesize=serial.EIGHTBITS,
            timeout=1
        )
        if ser.is_open:
            logger.info(f"串口 {port} 已打开")
            logger.info(f"准备发送数据: {data_hex}")
            # 发送数据
            ser.write(data_bytes)
            logger.info(f"成功发送 {len(data_bytes)} 字节数据")
            # 可选：读取响应
            response = ser.read(100)
            if response:
                logger.info(f"收到响应: {response.hex().upper()}")
            # 关闭串口
            ser.close()
            logger.info(f"串口 {port} 已关闭")
    except serial.SerialException as e:
        logger.info(f"串口错误: {e}")
    except Exception as e:
        logger.info(f"发送失败: {e}")

def board_to_real_qingtou(i: int, j: int, location: str) -> list[float]:
    # 限制在 9 × 9 个交汇点内，防止生成超出棋盘和机械臂安全范围的坐标。
    if not (0 <= i <= 8 and 0 <= j <= 8):
        raise ValueError("棋盘坐标必须在 0~8 范围内")
    origin_x, origin_y, z_middle, vertical_rx, vertical_ry, vertical_rz = qingtou_base_coordinate
    step_width = 0.017
    z_min = z_middle - 0.027744
    z_max = z_middle + 0.124474
    if location == "top":
        z = z_max
    elif location == "middle":
        z = z_middle
    elif location == "bottom":
        z = z_min
    else:
        raise ValueError("location must be 'top' or 'bottom'")
    return [
        origin_x + i * step_width,
        origin_y + j * step_width,
        z,
        vertical_rx,
        vertical_ry,
        vertical_rz,
    ]
def board_to_real_tubejia_right(tube_number: int) -> list[float]:
    """以 1 号试管的实际坐标为基点，计算右侧试管架编号 1~10 的坐标。"""
    if type(tube_number) is not int or not 1 <= tube_number <= 10:
        raise ValueError("试管编号范围为 1~10")
    origin_x, origin_y, origin_z, rx, ry, rz = tubejia_right_base_coordinate
    step_width = 0.05
    z_width = 0.262
    column = (tube_number - 1) % 5
    # 1~5 是二层，6~10 是一层；基准坐标为一层坐标。
    if tube_number <= 5:
        y_offset = 0.0
        z_offset = 0.0
    else:
        y_offset = step_width
        z_offset = z_width
    return [
        origin_x + column * step_width,
        origin_y - y_offset,
        origin_z - z_offset,
        rx,
        ry,
        rz,
    ]
def board_to_real_tubepan(i: int, j: int,location: str,numble:int=1) -> list[float]:
    origin_x_1, origin_y_1, origin_z_1, rx_1, ry_1, rz_1 = tubepan_1_base_coordinate
    origin_x_2, origin_y_2, origin_z_2, rx_2, ry_2, rz_2 = tubepan_2_base_coordinate
    origin_x_3, origin_y_3, origin_z_3, rx_3, ry_3, rz_3 = tubepan_3_base_coordinate
    origin_x_4, origin_y_4, origin_z_4, rx_4, ry_4, rz_4 = tubepan_4_base_coordinate
    x_step = -0.042  # 横向：从左到右
    y_step = -0.038  # 纵向：从下到上
    z_step=0.0658
    if not (0 <= i <= 4 and 0 <= j <= 6):
        raise ValueError("棋盘坐标范围：i 为 0~4，j 为 0~6")
    if numble==1:
        x = origin_x_1 - i * x_step
        y = origin_y_1 + j * y_step
        if location == "top":
            return [x, y, origin_z_1, rx_1, ry_1, rz_1]
        elif location == "bottom":
            return [x, y, origin_z_1 - z_step, rx_1, ry_1, rz_1]
        else:
            raise ValueError("location must be 'top' or 'bottom'")
    if numble==2:
        x = origin_x_2 - i * x_step
        y = origin_y_2 + j * y_step
        if location == "top":
            return [x, y, origin_z_2, rx_2, ry_2, rz_2]
        elif location == "bottom":
            return [x, y, origin_z_2 - z_step, rx_2, ry_2, rz_2]
        else:
            raise ValueError("location must be 'top' or 'bottom'")
    if numble==3:
        x = origin_x_3 - i * x_step
        y = origin_y_3 - j * y_step
        if location == "top":
            return [x, y, origin_z_3, rx_3, ry_3, rz_3]
        elif location == "bottom":
            return [x, y, origin_z_3 - z_step-0.0205, rx_3, ry_3, rz_3]
        else:
            raise ValueError("location must be 'top' or 'bottom'")
    if numble==4:
        x = origin_x_4 - i * x_step
        y = origin_y_4 - j * y_step
        if location == "top":
            return [x, y, origin_z_4, rx_4, ry_4, rz_4]
        elif location == "bottom":
            return [x, y, origin_z_4 - z_step-0.0205, rx_4, ry_4, rz_4]
        else:
            raise ValueError("location must be 'top' or 'bottom'")
def board_to_real_bottle(i: int, j: int, location: str) -> list[float]:
    """2 x 4 托盘：i 是列 0~1，j 是行 0~3。"""
    if not (0 <= i < 2 and 0 <= j < 4):
        raise ValueError("坐标范围：i 为 0~1，j 为 0~3")

    origin_x, origin_y, top_z, rx, ry, rz = bottle_base_coordinate
    bottom_z = top_z - 0.143719
    step = 0.078

    x = origin_x + i * step
    y = origin_y + j * step

    if location == "top":
        z = top_z
    elif location == "bottom":
        z = bottom_z
    else:
        raise ValueError("location must be 'top' or 'bottom'")
    return [x, y, z, rx, ry, rz]
def board_to_real_tubejia_left(index: int, location: str) -> list[float]:
    if not 1 <= index <= 10:
        raise ValueError("试管编号必须在 1~10 范围内")

    x_origin, y_origin, z_origin, rx_origin, ry_origin, rz_origin = tubejia_left_base_coordinate
    x_step,y_step,z_step=0.0505,0.045,0.26387
    y_inner=0.055
    z_down=0.027

    column = (index - 1) % 5
    row = (index - 1) // 5

    x = x_origin - x_step * column
    y = y_origin + y_step * row
    z = z_origin - z_step * row

    if location == "front":
        pass
    elif location == "inner_up":
        y -= y_inner
    elif location == "inner":
        y -= y_inner
        z -= z_down
    else:
        raise ValueError(
            "location 必须是 'front'、'inner_up' 或 'inner'"
        )

    return [x, y, z+0.002, rx_origin, ry_origin, rz_origin]


# line_1 每次被队列调用时，都取一个 9 x 9 棋盘坐标。
# 顺序为：(0, 0) -> (0, 1) -> ... -> (0, 8) -> (1, 0) -> ... -> (8, 8) -> (0, 0)。
_qiangtou_board_x = 0
_qiangtou_board_y = 0

def next_qiangtou_position() -> tuple[int, int]:
    global _qiangtou_board_x, _qiangtou_board_y

    position = (_qiangtou_board_x, _qiangtou_board_y)
    _qiangtou_board_y += 1
    if _qiangtou_board_y > 8:
        _qiangtou_board_y = 0
        _qiangtou_board_x = (_qiangtou_board_x + 1) % 9
    return position

# 每个 line 独立保存瓶子坐标进度，互不影响。
# 瓶位 (0, 3) 不参与取液循环。
_bottle_position_cycle = (
    (0, 0), (0, 1), (0, 2),
    (1, 0), (1, 1), (1, 2), (1, 3),
)
_bottle_positions = {line_number: 0 for line_number in range(1, 11)}
_bottle_position_lock = threading.Lock()
_bottle_reagents = {
    position: f"{index}号试剂"
    for index, position in enumerate(_bottle_position_cycle, start=1)
}

def next_bottle_reagent(line_number: int) -> str:
    """返回指定线路下一次将使用的试剂名称，但不推进瓶位。"""
    if line_number not in _bottle_positions:
        raise ValueError("line_number 必须在 1~5 范围内")
    with _bottle_position_lock:
        position = _bottle_position_cycle[_bottle_positions[line_number]]
    return _bottle_reagents[position]

def next_bottle_position(line_number: int) -> tuple[int, int]:
    """返回指定 line 的当前瓶子坐标，并推进到下一个有效瓶位。"""
    if line_number not in _bottle_positions:
        raise ValueError("line_number 必须在 1~5 范围内")
    with _bottle_position_lock:
        position_index = _bottle_positions[line_number]
        result = _bottle_position_cycle[position_index]
        _bottle_positions[line_number] = (position_index + 1) % len(_bottle_position_cycle)
    return result

# line_11~line_15 分别固定对应试管盘第 1~5 列（i=0~4），
# 每条 line 独立沿该列按 j=6~0 循环放置。
_tubepan_rows = {line_number: 6 for line_number in range(11, 21)}
'''
_tubepan_rows = {
    11: 6,
    12: 6,
    13: 6,
    14: 6,
    15: 6,
    ...
}
'''
def next_tubepan_position(line_number: int) -> tuple[int, int]:
    """返回 line 对应的固定列和当前行，并将该 line 的行进度推进一格。"""
    if line_number not in _tubepan_rows:
        raise ValueError("line_number 必须在 11~21 范围内")
    if line_number <16:
        column = line_number - 11
        row = _tubepan_rows[line_number]
        _tubepan_rows[line_number] = 6 if row == 0 else row - 1
        return column, row
    if line_number >=16:
        column = line_number - 16
        row = _tubepan_rows[line_number]
        _tubepan_rows[line_number] = 6 if row == 0 else row - 1
        return column, row


def _run_right_line_1_5(line_number: int) -> None:
    """执行指定的右臂线路。"""
    speeds = read_arm_speeds()
    RIGHT_ARM_L_SPEED = speeds["RIGHT_ARM_L_SPEED"]
    RIGHT_ARM_J_SPEED = speeds["RIGHT_ARM_J_SPEED"]
    target_liquid_ml = read_secondary_aspiration_ml()
    refresh_applied_ui_coordinates()
    send_modbus_rtu_data(data_hex=gun_command["电机复位"])
    logger.info(arm_right.rm_movej([67.946,11.432,-102.089,19.168,-55.321,90.293],RIGHT_ARM_J_SPEED,0,0,1))
    qiangtou_board_x, qiangtou_board_y = next_qiangtou_position()
    target_pose = board_to_real_qingtou(qiangtou_board_x, qiangtou_board_y, "middle")
    logger.info(arm_right.rm_movel(target_pose,RIGHT_ARM_L_SPEED,0,0,1))
    target_pose = board_to_real_qingtou(qiangtou_board_x, qiangtou_board_y, "bottom")
    logger.info(arm_right.rm_movel(target_pose,RIGHT_ARM_L_SPEED,0,0,1))
    target_pose = board_to_real_qingtou(qiangtou_board_x, qiangtou_board_y, "top")
    logger.info(arm_right.rm_movel(target_pose,RIGHT_ARM_L_SPEED,0,0,1))   
    logger.info(arm_right.rm_movej([95.658,6.539,-99.615,22.372,-57.823,94.277],RIGHT_ARM_J_SPEED,0,0,1)) #过渡
    logger.info(arm_right.rm_movej([126.103,-19.533,-107.048,-9.853,-31.507,154.345],RIGHT_ARM_J_SPEED,0,0,1))#瓶口上方
    # send_modbus_rtu_data(data_hex=gun_command["首次吸液"])
    bottle_board_x, bottle_board_y = next_bottle_position(line_number)
    remaining_liquid_ml = target_liquid_ml
    while remaining_liquid_ml > 0:
        batch_liquid_ml = min(remaining_liquid_ml, 4)
        logger.info(
            "右臂线路 %s：目标加液 %s ml，本轮从同一瓶位吸液 %s ml",
            line_number,
            target_liquid_ml,
            batch_liquid_ml,
        )
        logger.info(arm_right.rm_movel(board_to_real_bottle(bottle_board_x, bottle_board_y,"top"),RIGHT_ARM_L_SPEED,0,0,1))
        logger.info(arm_right.rm_movel(board_to_real_bottle(bottle_board_x, bottle_board_y,"bottom"),RIGHT_ARM_L_SPEED,0,0,1))
        for _ in range(batch_liquid_ml):
            send_modbus_rtu_data(data_hex=gun_command["二次吸液1ml"])
            time.sleep(1.5)  # 每次从瓶内吸取 1 ml 液体
        logger.info(arm_right.rm_movel(board_to_real_bottle(bottle_board_x, bottle_board_y,"top"),RIGHT_ARM_L_SPEED,0,0,1))
        send_modbus_rtu_data(data_hex=gun_command["二次吸液1ml"])  # 抬离液面后吸入空气，不计入加液量
        logger.info(arm_right.rm_movej([126.103,-19.533,-107.048,-9.853,-31.507,154.345],RIGHT_ARM_J_SPEED,0,0,1))
        logger.info(arm_right.rm_movej([118.63,-19.441,-132.183,-36.886,-0.657,142.539],RIGHT_ARM_J_SPEED,0,0,1))
        logger.info(arm_right.rm_movej([80.663,-61.96,-131.187,-51.065,61.404,124.961],RIGHT_ARM_J_SPEED,0,0,1)) #tubeji_right一层前面
        logger.info(arm_right.rm_movel([0.057387,0.283218,0.357271,0.304,0.884,2.794],RIGHT_ARM_L_SPEED,0,0,1))  #tubeji_right二层前面
        tube_target = board_to_real_tubejia_right(line_number)
        logger.info(arm_right.rm_movel(tube_target,RIGHT_ARM_L_SPEED,0,0,1))
        send_modbus_rtu_data(data_hex=gun_command["吐尽液体"])
        time.sleep(1)
        remaining_liquid_ml -= batch_liquid_ml
        logger.info(
            "右臂线路 %s：本轮已加液 %s ml，剩余 %s ml",
            line_number,
            batch_liquid_ml,
            remaining_liquid_ml,
        )
        logger.info(arm_right.rm_movel([tube_target[0],tube_target[1],tube_target[2],-1.014,0.638,1.746],RIGHT_ARM_L_SPEED,0,0,1))
        logger.info(arm_right.rm_movel([0.149719,0.359834,0.285105,-1.014,0.638,1.746],RIGHT_ARM_L_SPEED,0,0,1))
        logger.info(arm_right.rm_movel([0.16691,0.367901,0.352317,0.303,0.883,2.793],RIGHT_ARM_L_SPEED,0,0,1)) #过渡
        logger.info(arm_right.rm_movej([91.516,-23.486,-64.197,4.089,-56.631,115.356],RIGHT_ARM_J_SPEED,0,0,1)) #垃圾桶上方
        logger.info(arm_right.rm_movel(lijitong_base_coordinate,RIGHT_ARM_L_SPEED,0,0,1)) #垃圾桶上方
        if remaining_liquid_ml > 0:
            logger.info("右臂线路 %s：目标量未完成，从垃圾桶上方返回原瓶位继续吸液", line_number)
            logger.info(arm_right.rm_movej([95.658,6.539,-99.615,22.372,-57.823,94.277],RIGHT_ARM_J_SPEED,0,0,1)) #过渡
            logger.info(arm_right.rm_movej([126.103,-19.533,-107.048,-9.853,-31.507,154.345],RIGHT_ARM_J_SPEED,0,0,1))#瓶口上方
    send_modbus_rtu_data(data_hex=gun_command["退枪头"]) 
    time.sleep(1.5)
    logger.info(arm_right.rm_movej([67.946,11.432,-102.089,19.168,-55.321,90.293],RIGHT_ARM_J_SPEED,0,0,1)) #过渡
    # 实现右臂线路的逻辑
def line_1():
    _run_right_line_1_5(1)
def line_2():
    _run_right_line_1_5(2)
def line_3():
    _run_right_line_1_5(3)
def line_4():
    _run_right_line_1_5(4)
def line_5():
    _run_right_line_1_5(5)
def _run_right_line_6_10(line_number: int) -> None:
    """执行指定的右臂线路。"""
    speeds = read_arm_speeds()
    RIGHT_ARM_L_SPEED = speeds["RIGHT_ARM_L_SPEED"]
    RIGHT_ARM_J_SPEED = speeds["RIGHT_ARM_J_SPEED"]
    target_liquid_ml = read_secondary_aspiration_ml()
    refresh_applied_ui_coordinates()
    send_modbus_rtu_data(data_hex=gun_command["电机复位"])
    logger.info(arm_right.rm_movej([67.946,11.432,-102.089,19.168,-55.321,90.293],RIGHT_ARM_J_SPEED,0,0,1))
    qiangtou_board_x, qiangtou_board_y = next_qiangtou_position()
    target_pose = board_to_real_qingtou(qiangtou_board_x, qiangtou_board_y, "middle")
    logger.info(arm_right.rm_movel(target_pose,RIGHT_ARM_L_SPEED,0,0,1))
    target_pose = board_to_real_qingtou(qiangtou_board_x, qiangtou_board_y, "bottom")
    logger.info(arm_right.rm_movel(target_pose,RIGHT_ARM_L_SPEED,0,0,1))
    target_pose = board_to_real_qingtou(qiangtou_board_x, qiangtou_board_y, "top")
    logger.info(arm_right.rm_movel(target_pose,RIGHT_ARM_L_SPEED,0,0,1))   
    logger.info(arm_right.rm_movej([95.658,6.539,-99.615,22.372,-57.823,94.277],RIGHT_ARM_J_SPEED,0,0,1)) #过渡
    logger.info(arm_right.rm_movej([126.103,-19.533,-107.048,-9.853,-31.507,154.345],RIGHT_ARM_J_SPEED,0,0,1))#瓶口上方
    # send_modbus_rtu_data(data_hex=gun_command["首次吸液"])
    bottle_board_x, bottle_board_y = next_bottle_position(line_number)
    remaining_liquid_ml = target_liquid_ml
    while remaining_liquid_ml > 0:
        batch_liquid_ml = min(remaining_liquid_ml, 4)
        logger.info(
            "右臂线路 %s：目标加液 %s ml，本轮从同一瓶位吸液 %s ml",
            line_number,
            target_liquid_ml,
            batch_liquid_ml,
        )
        logger.info(arm_right.rm_movel(board_to_real_bottle(bottle_board_x, bottle_board_y,"top"),RIGHT_ARM_L_SPEED,0,0,1))
        logger.info(arm_right.rm_movel(board_to_real_bottle(bottle_board_x, bottle_board_y,"bottom"),RIGHT_ARM_L_SPEED,0,0,1))
        for _ in range(batch_liquid_ml):
            send_modbus_rtu_data(data_hex=gun_command["二次吸液1ml"])
            time.sleep(1.5)  # 每次从瓶内吸取 1 ml 液体
        logger.info(arm_right.rm_movel(board_to_real_bottle(bottle_board_x, bottle_board_y,"top"),RIGHT_ARM_L_SPEED,0,0,1))
        send_modbus_rtu_data(data_hex=gun_command["二次吸液1ml"])  # 抬离液面后吸入空气，不计入加液量
        logger.info(arm_right.rm_movej([126.103,-19.533,-107.048,-9.853,-31.507,154.345],RIGHT_ARM_J_SPEED,0,0,1))
        logger.info(arm_right.rm_movej([118.63,-19.441,-132.183,-36.886,-0.657,142.539],RIGHT_ARM_J_SPEED,0,0,1))
        logger.info(arm_right.rm_movej([80.663,-61.96,-131.187,-51.065,61.404,124.961],RIGHT_ARM_J_SPEED,0,0,1)) #tubeji_right一层前面
        logger.info(arm_right.rm_movel(board_to_real_tubejia_right(line_number),RIGHT_ARM_L_SPEED,0,0,1))
        send_modbus_rtu_data(data_hex=gun_command["吐尽液体"])
        time.sleep(1)
        remaining_liquid_ml -= batch_liquid_ml
        logger.info(
            "右臂线路 %s：本轮已加液 %s ml，剩余 %s ml",
            line_number,
            batch_liquid_ml,
            remaining_liquid_ml,
        )
        logger.info(arm_right.rm_movel([0.047496,0.274008,0.082305,0.304,0.884,2.793],RIGHT_ARM_L_SPEED,0,0,1)) #过渡
        logger.info(arm_right.rm_movel([0.203009,0.319274,0.053163,-0.205,0.912,2.615],RIGHT_ARM_L_SPEED,0,0,1)) #过渡
        logger.info(arm_right.rm_movej([102.194,-28.593,-54.911,-4.472,-61.629,130.532],RIGHT_ARM_J_SPEED,0,0,1)) #垃圾桶上方
        logger.info(arm_right.rm_movel(lijitong_base_coordinate,RIGHT_ARM_L_SPEED,0,0,1)) #垃圾桶上方
        if remaining_liquid_ml > 0:
            logger.info("右臂线路 %s：目标量未完成，从垃圾桶上方返回原瓶位继续吸液", line_number)
            logger.info(arm_right.rm_movej([95.658,6.539,-99.615,22.372,-57.823,94.277],RIGHT_ARM_J_SPEED,0,0,1)) #过渡
            logger.info(arm_right.rm_movej([126.103,-19.533,-107.048,-9.853,-31.507,154.345],RIGHT_ARM_J_SPEED,0,0,1))#瓶口上方
    send_modbus_rtu_data(data_hex=gun_command["退枪头"]) 
    time.sleep(1.5)
    logger.info(arm_right.rm_movej([67.946,11.432,-102.089,19.168,-55.321,90.293],RIGHT_ARM_J_SPEED,0,0,1)) #过渡
    # 实现右臂线路的逻辑
def line_6():
    _run_right_line_6_10(6)
def line_7():
    _run_right_line_6_10(7)
def line_8():
    _run_right_line_6_10(8)
def line_9():
    _run_right_line_6_10(9)
def line_10():
    _run_right_line_6_10(10)
def _run_left_line_1_5(line_number: int) -> None:
    """夹取试管并放入 line_11~line_15 对应的试管盘列。"""
    speeds = read_arm_speeds()
    LEFT_ARM_L_SPEED = speeds["LEFT_ARM_L_SPEED"]
    LEFT_ARM_J_SPEED = speeds["LEFT_ARM_J_SPEED"]
    logger.info(f"到达摄像位{arm_left.rm_movel( [0.052897,-0.382336,0.000153,1.528,1.439,-0.049], LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    refresh_applied_ui_coordinates()
    tubepan_column, tubepan_row = next_tubepan_position(line_number)
    tubejia_position = line_number - 10
    send_modbus_rtu_data(data_hex=gun_command["夹爪初始化"])
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner"), LEFT_ARM_L_SPEED, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["夹取"])
    time.sleep(1)
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel([0.041575,-0.361304,0.08175,2.204,1.532,0.661], LEFT_ARM_L_SPEED, 0, 0, 1))#过渡
    logger.info(arm_left.rm_movel([0.143427,-0.295551,-0.296106+0.05,-2.006,1.535,2.754], LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel([0.154335,-0.121335,-0.238573+0.04,-3.042,1.505,1.734], LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movej([22.093,-51.043,-105.334,107.462,89.247,-115.136], LEFT_ARM_J_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movej([24.621,-21.742,-120.282,105.227,109.166,-126.772], LEFT_ARM_J_SPEED, 0, 0, 1))#front
    logger.info(arm_left.rm_movel([board_to_real_tubepan(tubepan_column, 0, "top", 2)[0], board_to_real_tubepan(tubepan_column, 0, "top", 2)[1]+0.03, 
                                   board_to_real_tubepan(tubepan_column, 0, "top", 2)[2], board_to_real_tubepan(tubepan_column, 0, "top", 2)[3], board_to_real_tubepan(tubepan_column, 0, "top", 2)[4], board_to_real_tubepan(tubepan_column, 0, "top", 2)[5]], LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubepan(tubepan_column, tubepan_row, "top", 2), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubepan(tubepan_column, tubepan_row, "bottom", 2), LEFT_ARM_L_SPEED, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["松开"])
    time.sleep(1)
    logger.info(arm_left.rm_movel(board_to_real_tubepan(tubepan_column, tubepan_row, "top", 2), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel([board_to_real_tubepan(tubepan_column, 0, "top", 2)[0], board_to_real_tubepan(tubepan_column, 0, "top", 2)[1]+0.03, 
                                       board_to_real_tubepan(tubepan_column, 0, "top", 2)[2], board_to_real_tubepan(tubepan_column, 0, "top", 2)[3], board_to_real_tubepan(tubepan_column, 0, "top", 2)[4], board_to_real_tubepan(tubepan_column, 0, "top", 2)[5]], LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movej([24.621,-21.742,-120.282,105.227,109.166,-126.772], LEFT_ARM_J_SPEED, 0, 0, 1))#front
    logger.info(arm_left.rm_movej([1.027,32.735,-131.745,89.353,6.828,-88.864], LEFT_ARM_J_SPEED, 0, 0, 1))#竖直过渡
    logger.info(arm_left.rm_movej([-34.6,-6.785,-121.143,69.384,-114.174,-40.068], LEFT_ARM_J_SPEED, 0, 0, 1))#front2
    logger.info(arm_left.rm_movel([board_to_real_tubepan(tubepan_column,0, "top", 4)[0], board_to_real_tubepan(tubepan_column,0, "top", 4)[1]-0.03,
                                    board_to_real_tubepan(tubepan_column,0, "top", 4)[2],board_to_real_tubepan(tubepan_column,0, "top", 4)[3],board_to_real_tubepan(tubepan_column,0, "top", 4)[4],board_to_real_tubepan(tubepan_column,0, "top", 4)[5]],  LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubepan(tubepan_column,6- tubepan_row, "top", 4), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubepan(tubepan_column,6- tubepan_row, "bottom", 4), LEFT_ARM_L_SPEED, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["夹取"])
    time.sleep(1)
    logger.info(arm_left.rm_movel(board_to_real_tubepan(tubepan_column,6- tubepan_row, "top", 4), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubepan(tubepan_column,0, "top", 4), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel([board_to_real_tubepan(tubepan_column,0, "top", 4)[0], board_to_real_tubepan(tubepan_column,0, "top", 4)[1]-0.03,
                                        board_to_real_tubepan(tubepan_column,0, "top", 4)[2],board_to_real_tubepan(tubepan_column,0, "top", 4)[3],board_to_real_tubepan(tubepan_column,0, "top", 4)[4],board_to_real_tubepan(tubepan_column,0, "top", 4)[5]],  LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movej([-34.6,-6.785,-121.143,69.384,-114.174,-40.068], LEFT_ARM_J_SPEED, 0, 0, 1))#front2
    logger.info(arm_left.rm_movej([1.027,32.735,-131.745,89.353,6.828,-88.864], LEFT_ARM_J_SPEED, 0, 0, 1))#竖直过渡
    logger.info(arm_left.rm_movej([24.621,-21.742,-120.282,105.227,109.166,-126.772], LEFT_ARM_J_SPEED, 0, 0, 1))#front
    logger.info(arm_left.rm_movej([22.093,-51.043,-105.334,107.462,89.247,-115.136], LEFT_ARM_J_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel([0.154335,-0.121335,-0.238573,-3.042,1.505,1.734], LEFT_ARM_L_SPEED, 0, 0, 1))    
    logger.info(arm_left.rm_movej([-95.791,-85.058,-102.036,-5.45,96.48,-84.07], LEFT_ARM_J_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel([0.059938,-0.37466,0.077475,0.674,1.546,-0.884], LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner"), LEFT_ARM_L_SPEED, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["松开"])
    time.sleep(1)    
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel([0.059938,-0.37466,0.077475,0.674,1.546,-0.884], LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(arm_left.rm_movel([0.052897,-0.392336,-0.016153,1.528,1.439,-0.049], LEFT_ARM_L_SPEED, 0, 0, 1))
def line_11():
    _run_left_line_1_5(11)
def line_12():
    _run_left_line_1_5(12)
def line_13():
    _run_left_line_1_5(13)
def line_14():
    _run_left_line_1_5(14)
def line_15():
    _run_left_line_1_5(15)  
def _run_left_line_6_10(line_number: int) -> None:
    """夹取试管并放入 line_16~line_20 对应的试管盘列。"""
    speeds = read_arm_speeds()
    LEFT_ARM_L_SPEED = speeds["LEFT_ARM_L_SPEED"]
    LEFT_ARM_J_SPEED = speeds["LEFT_ARM_J_SPEED"]
    logger.info(f"到达摄像位{arm_left.rm_movel([0.045399,-0.35408,-0.27014,1.918,1.457,0.374], LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    refresh_applied_ui_coordinates()
    tubepan_column, tubepan_row = next_tubepan_position(line_number)
    tubejia_position = line_number - 10
    send_modbus_rtu_data(data_hex=gun_command["夹爪初始化"])
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), LEFT_ARM_L_SPEED, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), LEFT_ARM_L_SPEED, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner"), LEFT_ARM_L_SPEED, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["夹取"])
    time.sleep(1)
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), LEFT_ARM_L_SPEED, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), LEFT_ARM_L_SPEED, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(6,"front"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(f"到达试管盘区域入口{arm_left.rm_movej([18.988,-62.038,-117.375,107.236,90.135,-89.457], LEFT_ARM_J_SPEED, 0, 0, 1)}")
    logger.info(f"到达试管盘入口{arm_left.rm_movej([43.838,18.212,-94.177,81.176,123.857,-195.841], LEFT_ARM_J_SPEED, 0, 0, 1)}" )
    logger.info(f"{arm_left.rm_movel([board_to_real_tubepan(tubepan_column, 0, "top", 1)[0], board_to_real_tubepan(tubepan_column, 0, "top", 1)[1]+0.032,
                                       board_to_real_tubepan(tubepan_column, 0, "top", 1)[2],3.052,1.43,1.489], LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"到达试管盘第一排{arm_left.rm_movel(board_to_real_tubepan(tubepan_column, 0, "top", 1), LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"到达试管放置位入口{arm_left.rm_movel(board_to_real_tubepan(tubepan_column, tubepan_row, "top", 1), LEFT_ARM_L_SPEED, 0, 0, 1)}")
    logger.info(f"放入试管{arm_left.rm_movel(board_to_real_tubepan(tubepan_column, tubepan_row, "bottom", 1), LEFT_ARM_L_SPEED, 0, 0, 1)}")
    send_modbus_rtu_data(data_hex=gun_command["松开"])
    time.sleep(1)
    logger.info(f"到达试管放置位出口{arm_left.rm_movel(board_to_real_tubepan(tubepan_column, tubepan_row, "top", 1), LEFT_ARM_L_SPEED, 0, 0, 1)}")
    logger.info(f"到达试管盘第一排出口{arm_left.rm_movel(board_to_real_tubepan(tubepan_column, 0, "top", 1), LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"{arm_left.rm_movel([board_to_real_tubepan(tubepan_column, 0, "top", 1)[0], board_to_real_tubepan(tubepan_column, 0, "top", 1)[1]+0.032,
                                           board_to_real_tubepan(tubepan_column, 0, "top", 1)[2],3.052,1.43,1.489], LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"到达试管盘出口{arm_left.rm_movej([43.838,18.212,-94.177,81.176,123.857,-195.841], LEFT_ARM_J_SPEED, 0, 0, 1)}" )
    logger.info(f"到达竖直过渡位{arm_left.rm_movej([99.24,-8.625,10.078,77.791,112.972,-186.484], LEFT_ARM_J_SPEED, 0, 0, 1)}" )
    logger.info(f"到达取试管入口{arm_left.rm_movej([-69.113,23.429,-100.645,103.495,-118.852,21.402], LEFT_ARM_J_SPEED, 0, 0, 1)}" )
    logger.info(f"{arm_left.rm_movel([board_to_real_tubepan(tubepan_column, 0, "top", 3)[0], board_to_real_tubepan(tubepan_column, 0, "top", 3)[1]-0.032,
                                       board_to_real_tubepan(tubepan_column, 0, "top", 3)[2],-3.102,1.345,-1.554], LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"到达取试管区第一排{arm_left.rm_movel(board_to_real_tubepan(tubepan_column,0, "top", 3), LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"到达取试管位{arm_left.rm_movel(board_to_real_tubepan(tubepan_column,6- tubepan_row, "top", 3), LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"到达取试管位{arm_left.rm_movel(board_to_real_tubepan(tubepan_column,6- tubepan_row, "bottom", 3), LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    send_modbus_rtu_data(data_hex=gun_command["夹取"])
    time.sleep(1)
    logger.info(f"到达取试管位{arm_left.rm_movel(board_to_real_tubepan(tubepan_column,6- tubepan_row, "top", 3), LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"到达取试管区出口第一排{arm_left.rm_movel(board_to_real_tubepan(tubepan_column,0, "top", 3), LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"{arm_left.rm_movel([board_to_real_tubepan(tubepan_column, 0, "top", 3)[0], board_to_real_tubepan(tubepan_column, 0, "top", 3)[1]-0.032,
                                           board_to_real_tubepan(tubepan_column, 0, "top", 3)[2],-3.102,1.345,-1.554], LEFT_ARM_L_SPEED, 0, 0, 1)}" )
    logger.info(f"到达取试管出口{arm_left.rm_movej([-69.113,23.429,-100.645,103.495,-118.852,21.402], LEFT_ARM_J_SPEED, 0, 0, 1)}" )
    logger.info(f"到达竖直过渡位{arm_left.rm_movej([99.24,-8.625,10.078,77.791,112.972,-186.484], LEFT_ARM_J_SPEED, 0, 0, 1)}" )
    logger.info(f"到达试管盘出口{arm_left.rm_movej([43.838,18.212,-94.177,81.176,123.857,-195.841], LEFT_ARM_J_SPEED, 0, 0, 1)}" )
    logger.info(f"到达试管盘区域出口{arm_left.rm_movej([18.988,-62.038,-117.375,107.236,90.135,-89.457], LEFT_ARM_J_SPEED, 0, 0, 1)}")
    logger.info(f"摄像过渡位{arm_left.rm_movej([-53.227,-64.068,-97.108,36.672,76.349,-99.407], LEFT_ARM_J_SPEED, 0, 0, 1)}" )
    logger.info(f"到达摄像位{arm_left.rm_movej([-35.411,-90.236,-70.996,53.438,80.271,-98.911], LEFT_ARM_J_SPEED, 0, 0, 1)}" )      
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), LEFT_ARM_L_SPEED, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), LEFT_ARM_L_SPEED, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner"), LEFT_ARM_L_SPEED, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["松开"])
    time.sleep(1)    
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), LEFT_ARM_L_SPEED, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), LEFT_ARM_L_SPEED, 0, 0, 1))
    logger.info(f"到达摄像位{arm_left.rm_movej([-35.411,-90.236,-70.996,53.438,80.271,-98.911], LEFT_ARM_J_SPEED, 0, 0, 1)}" )
def line_16():
    _run_left_line_6_10(16)
def line_17():
    _run_left_line_6_10(17)
def line_18():
    _run_left_line_6_10(18)
def line_19():
    _run_left_line_6_10(19)
def line_20():
    _run_left_line_6_10(20)

if __name__ == "__main__":
    try:
        # line_number=16
        # refresh_applied_ui_coordinates()
        # tubepan_column, tubepan_row = next_tubepan_position(line_number)
        # # line_6()
        # logger.info(f"到达竖直过渡位{arm_left.rm_movej([99.24,-8.625,10.078,77.791,112.972,-186.484], 20, 0, 0, 1)}" )
        # logger.info(f"到达取试管入口{arm_left.rm_movej([134.324,-19.217,93.518,97.961,123.523,-166.53], 20, 0, 0, 1)}" )
        # logger.info(f"{arm_left.rm_movel([board_to_real_tubepan(tubepan_column, 0, "top", 3)[0], board_to_real_tubepan(tubepan_column, 0, "top", 3)[1]-0.032,
        #                                        board_to_real_tubepan(tubepan_column, 0, "top", 3)[2],3.052,1.43,1.489], 20, 0, 0, 1)}" )
        # logger.info(arm_right.rm_movel(board_to_real_qingtou(0,8,"middle"), 20, 0, 0, 1))
        # logger.info(arm_right.rm_movel(board_to_real_bottle(0,0,"top"), 20, 0, 0, 1))
        line_15()
        # logger.info(f"到达试管放置位出口{arm_left.rm_movel(board_to_real_tubepan(0,0, "bottom", 4), 20, 0, 0, 1)}")
        # send_modbus_rtu_data(data_hex=gun_command["夹爪初始化"])
        # time.sleep(1)
        # send_modbus_rtu_data(data_hex=gun_command["夹取"])
        # time.sleep(1)
        # send_modbus_rtu_data(data_hex=gun_command["电机复位"])
        # arm_left.rm_movel(board_to_real_tubejia_left(10,"front"),20,0,0,1)
        # arm_left.rm_movel(board_to_real_tubejia_left(10,"inner_up"),20,0,0,1)
        # send_modbus_rtu_data(data_hex=gun_command["夹取"])
        # time.sleep(1)
        x,y=0,0
        # send_modbus_rtu_data(data_hex=gun_command["松开"])
        # # time.sleep(1)
        # logger.info(f"到达取试管入口{arm_left.rm_movej([-69.113,23.429,-100.645,103.495,-118.852,21.402], 20, 0, 0, 1)}" )
        # logger.info(arm_left.rm_movel([board_to_real_tubepan(x,y, "top", 3)[0], board_to_real_tubepan(x,y, "top", 3)[1]-0.03,
        #                                 board_to_real_tubepan(x,y, "top", 3)[2],board_to_real_tubepan(x,y, "top", 3)[3],board_to_real_tubepan(x,y, "top", 3)[4],board_to_real_tubepan(x,y, "top", 3)[5]],  20, 0, 0, 1))
        # logger.info(arm_left.rm_movel(board_to_real_tubepan(x,y, "top", 3), 20, 0, 0, 1))
        # logger.info(arm_left.rm_movel(board_to_real_tubepan(x,y, "bottom", 3), 20, 0, 0, 1))
        # send_modbus_rtu_data(data_hex=gun_command["夹取"])
        # time.sleep(1)
        # logger.info(arm_left.rm_movel(board_to_real_tubepan(x,y, "top", 3), 20, 0, 0, 1))
        # logger.info(arm_left.rm_movel(board_to_real_tubepan(x,y, "top", 3), 20, 0, 0, 1))
        # logger.info(arm_left.rm_movel([board_to_real_tubepan(x,y, "top", 3)[0], board_to_real_tubepan(x,y, "top", 3)[1]-0.03,
        #                                 board_to_real_tubepan(x,y, "top", 3)[2],board_to_real_tubepan(x,y, "top", 3)[3],board_to_real_tubepan(x,y, "top", 3)[4],board_to_real_tubepan(x,y, "top", 3)[5]],  20, 0, 0, 1))        
    finally:
        arm_right.rm_delete_robot_arm()
