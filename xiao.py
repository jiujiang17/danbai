from Robotic_Arm.rm_robot_interface import *
import json
import os
import serial
import threading
import time
from pathlib import Path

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


load_env_file()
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
print(handle_left.id)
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
            print(f"串口 {port} 已打开")
            print(f"准备发送数据: {data_hex}")
            # 发送数据
            ser.write(data_bytes)
            print(f"成功发送 {len(data_bytes)} 字节数据")
            # 可选：读取响应
            response = ser.read(100)
            if response:
                print(f"收到响应: {response.hex().upper()}")
            # 关闭串口
            ser.close()
            print(f"串口 {port} 已关闭")
    except serial.SerialException as e:
        print(f"串口错误: {e}")
    except Exception as e:
        print(f"发送失败: {e}")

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
    z_width = 0.27
    column = (tube_number - 1) % 5
    # 1~5 使用原第二层坐标，6~10 使用原第一层坐标。
    layer = 1 - (tube_number - 1) // 5
    return [
        origin_x + column * step_width,
        origin_y + layer * step_width,
        origin_z + layer * z_width,
        rx,
        ry,
        rz,
    ]
def board_to_real_tubepan(i: int, j: int,location: str,numble:int=1) -> list[float]:
    origin_x_1, origin_y_1, origin_z_1, rx_1, ry_1, rz_1 = tubepan_1_base_coordinate
    origin_x_2, origin_y_2, origin_z_2, rx_2, ry_2, rz_2 = tubepan_2_base_coordinate
    origin_x_3, origin_y_3, origin_z_3, rx_3, ry_3, rz_3 = tubepan_3_base_coordinate
    origin_x_4, origin_y_4, origin_z_4, rx_4, ry_4, rz_4 = tubepan_4_base_coordinate
    x_step = -0.0415  # 横向：从左到右
    y_step = -0.0380  # 纵向：从下到上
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
            return [x, y, origin_z_3 - z_step, rx_3, ry_3, rz_3]
        else:
            raise ValueError("location must be 'top' or 'bottom'")
    if numble==4:
        x = origin_x_4 - i * x_step
        y = origin_y_4 - j * y_step
        if location == "top":
            return [x, y, origin_z_4, rx_4, ry_4, rz_4]
        elif location == "bottom":
            return [x, y, origin_z_4 - z_step, rx_4, ry_4, rz_4]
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
    x_step,y_step,z_step=0.05,0.05,0.26387
    y_inner=0.053
    z_down=0.026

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

    return [x, y, z, rx_origin, ry_origin, rz_origin]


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
_bottle_positions = {line_number: 0 for line_number in range(1, 6)}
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
_tubepan_rows = {line_number: 6 for line_number in range(11, 16)}
'''
_tubepan_rows = {
    11: 6,
    12: 6,
    13: 6,
    14: 6,
    15: 6,
}
'''
def next_tubepan_position(line_number: int) -> tuple[int, int]:
    """返回 line 对应的固定列和当前行，并将该 line 的行进度推进一格。"""
    if line_number not in _tubepan_rows:
        raise ValueError("line_number 必须在 11~15 范围内")
    column = line_number - 11
    row = _tubepan_rows[line_number]
    _tubepan_rows[line_number] = 6 if row == 0 else row - 1
    return column, row


def _run_right_line(line_number: int) -> None:
    """执行指定的右臂线路。"""
    refresh_applied_ui_coordinates()
    send_modbus_rtu_data(data_hex=gun_command["电机复位"])
    print(arm_right.rm_movej([49.559,11.432,-116.746,25.644,-54.809,68.63],5,0,0,1))
    qiangtou_board_x, qiangtou_board_y = next_qiangtou_position()
    target_pose = board_to_real_qingtou(qiangtou_board_x, qiangtou_board_y, "middle")
    print(arm_right.rm_movel(target_pose,30,0,0,1))
    target_pose = board_to_real_qingtou(qiangtou_board_x, qiangtou_board_y, "bottom")
    print(arm_right.rm_movel(target_pose,30,0,0,1))
    target_pose = board_to_real_qingtou(qiangtou_board_x, qiangtou_board_y, "top")
    print(arm_right.rm_movel(target_pose,30,0,0,1))   
    print(arm_right.rm_movej([95.658,6.539,-99.615,22.372,-57.823,94.277],15,0,0,1)) #过渡
    print(arm_right.rm_movej([126.103,-19.533,-107.048,-9.853,-31.507,154.345],15,0,0,1))#瓶口上方
    send_modbus_rtu_data(data_hex=gun_command["首次吸液"])
    bottle_board_x, bottle_board_y = next_bottle_position(line_number)
    print(arm_right.rm_movel(board_to_real_bottle(bottle_board_x, bottle_board_y,"top"),30,0,0,1))
    print(arm_right.rm_movel(board_to_real_bottle(bottle_board_x, bottle_board_y,"bottom"),30,0,0,1))
    for _ in range(3):
        send_modbus_rtu_data(data_hex=gun_command["二次吸液1ml"])
        time.sleep(1.5)  # 等待本次吸液完成
    print(arm_right.rm_movel(board_to_real_bottle(bottle_board_x, bottle_board_y,"top"),30,0,0,1))
    send_modbus_rtu_data(data_hex=gun_command["二次吸液1ml"])
    print(arm_right.rm_movej([126.103,-19.533,-107.048,-9.853,-31.507,154.345],15,0,0,1))
    print(arm_right.rm_movej([118.63,-19.441,-132.183,-36.886,-0.657,142.539],15,0,0,1))  
    print(arm_right.rm_movej([80.663,-61.96,-131.187,-51.065,61.404,124.961],15,0,0,1)) #tubeji_right一层前面
    print(arm_right.rm_movel([0.057387,0.283218,0.357271,0.304,0.884,2.794],15,0,0,1))  #tubeji_right二层前面
    print(arm_right.rm_movel(board_to_real_tubejia_right(line_number),30,0,0,1))
    send_modbus_rtu_data(data_hex=gun_command["吐尽液体"])
    time.sleep(1)
    print(arm_right.rm_movel([0.16691,0.367901,0.352317,0.303,0.883,2.793],30,0,0,1)) #过渡
    print(arm_right.rm_movej([92.908,-18.66,-85.205,-10.35,-22.149,132.854],15,0,0,1)) #垃圾桶上方
    print(arm_right.rm_movel(lijitong_base_coordinate,15,0,0,1)) #垃圾桶上方
    send_modbus_rtu_data(data_hex=gun_command["退枪头"]) 
    time.sleep(1.5)
    print(arm_right.rm_movej([49.559,11.432,-116.746,25.644,-54.809,68.63],15,0,0,1)) #过渡
    # 实现右臂线路的逻辑
def line_1():
    _run_right_line(1)

def line_2():
    _run_right_line(2)

def line_3():
    _run_right_line(3)

def line_4():
    _run_right_line(4)

def line_5():
    _run_right_line(5)

def line_6():
    raise NotImplementedError("line_6 的右臂动作轨迹尚未配置")
def line_7():
    raise NotImplementedError("line_7 的右臂动作轨迹尚未配置")
def line_8():
    raise NotImplementedError("line_8 的右臂动作轨迹尚未配置")
def line_9():
    raise NotImplementedError("line_9 的右臂动作轨迹尚未配置")
def line_10():
    raise NotImplementedError("line_10 的右臂动作轨迹尚未配置")
def _run_left_line(line_number: int) -> None:
    """夹取试管并放入 line_11~line_15 对应的试管盘列。"""
    refresh_applied_ui_coordinates()
    tubepan_column, tubepan_row = next_tubepan_position(line_number)
    tubejia_position = line_number - 10
    send_modbus_rtu_data(data_hex=gun_command["夹爪初始化"])
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner"), 20, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["夹取"])
    time.sleep(1)
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), 20, 0, 0, 1))
    print(arm_left.rm_movel([0.041575,-0.361304,0.08175,2.204,1.532,0.661], 20, 0, 0, 1))#过渡
    print(arm_left.rm_movel([0.143427,-0.295551,-0.296106+0.05,-2.006,1.535,2.754], 20, 0, 0, 1))
    print(arm_left.rm_movel([0.154335,-0.121335,-0.238573+0.04,-3.042,1.505,1.734], 20, 0, 0, 1))
    print(arm_left.rm_movej([22.093,-51.043,-105.334,107.462,89.247,-115.136], 20, 0, 0, 1))
    print(arm_left.rm_movej([24.621,-21.742,-120.282,105.227,109.166,-126.772], 20, 0, 0, 1))#front
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column, 0, "top", 2), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column, tubepan_row, "top", 2), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column, tubepan_row, "bottom", 2), 20, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["松开"])
    time.sleep(1)
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column, tubepan_row, "top", 2), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column, 0, "top", 2), 20, 0, 0, 1))
    print(arm_left.rm_movej([24.621,-21.742,-120.282,105.227,109.166,-126.772], 20, 0, 0, 1))#front
    print(arm_left.rm_movej([1.027,32.735,-131.745,89.353,6.828,-88.864], 20, 0, 0, 1))#竖直过渡
    print(arm_left.rm_movej([-34.6,-6.785,-121.143,69.384,-114.174,-40.068], 20, 0, 0, 1))#front2
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column,0, "top", 4), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column,6- tubepan_row, "top", 4), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column,6- tubepan_row, "bottom", 4), 20, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["夹取"])
    time.sleep(1)
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column,6- tubepan_row, "top", 4), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubepan(tubepan_column,0, "top", 4), 20, 0, 0, 1))
    print(arm_left.rm_movej([-34.6,-6.785,-121.143,69.384,-114.174,-40.068], 20, 0, 0, 1))#front2
    print(arm_left.rm_movej([1.027,32.735,-131.745,89.353,6.828,-88.864], 20, 0, 0, 1))#竖直过渡
    print(arm_left.rm_movej([24.621,-21.742,-120.282,105.227,109.166,-126.772], 20, 0, 0, 1))#front
    print(arm_left.rm_movej([22.093,-51.043,-105.334,107.462,89.247,-115.136], 20, 0, 0, 1))
    print(arm_left.rm_movel([0.154335,-0.121335,-0.238573,-3.042,1.505,1.734], 20, 0, 0, 1))
    print(arm_left.rm_movej([-95.773,-85.05,-102.041,-5.365,100.428,-90.39], 5, 0, 0, 1))
    print(arm_left.rm_movel([0.059938,-0.37466,0.077475,0.674,1.546,-0.884], 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner"), 20, 0, 0, 1))
    send_modbus_rtu_data(data_hex=gun_command["松开"])
    time.sleep(1)    
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"inner_up"), 20, 0, 0, 1))
    print(arm_left.rm_movel(board_to_real_tubejia_left(tubejia_position,"front"), 20, 0, 0, 1))
    print(arm_left.rm_movel([0.059938,-0.37466,0.077475,0.674,1.546,-0.884], 20, 0, 0, 1))
    print(arm_left.rm_movej([-95.773,-85.05,-102.041,-5.365,100.428,-90.39], 5, 0, 0, 1))
def line_11():
    _run_left_line(11)
def line_12():
    _run_left_line(12)
def line_13():
    _run_left_line(13)
def line_14():
    _run_left_line(14)
def line_15():
    _run_left_line(15)
def line_16():
    raise NotImplementedError("line_16 的左臂动作轨迹尚未配置")
def line_17():
    raise NotImplementedError("line_17 的左臂动作轨迹尚未配置")
def line_18():
    raise NotImplementedError("line_18 的左臂动作轨迹尚未配置")
def line_19():
    raise NotImplementedError("line_19 的左臂动作轨迹尚未配置")
def line_20():
    raise NotImplementedError("line_20 的左臂动作轨迹尚未配置")

if __name__ == "__main__":
    try:
        # for _ in range(2):
        #     line_2()
        # line_15()
        # print(arm_left.rm_movej([-89.872,-85.053,-107.922,1.242,103.657,-88.847], 5, 0, 0, 1))
        # print(arm_left.rm_movel(board_to_real_tubejia_left(5,"front"), 20, 0, 0, 1))
        # print(arm_right.rm_movej([56.1,5.582,-111.99,23.454,-51.194,75.227],5,0,0,1))
        # print(arm_right.rm_movel(board_to_real_qingtou(0, 0, "middle"), 20, 0, 0, 1))
        # print(arm_right.rm_movel(board_to_real_tubejia_right(6),10,0,0,1))
        # print(arm_left.rm_movel(board_to_real_tubejia_left(1,"front"),10,0,0,1))
        # print(arm_left.rm_movel(board_to_real_tubejia_left(1,"inner_up"),10,0,0,1))
        # print(arm_right.rm_movel(board_to_real_bottle(1,0, "top"), 20, 0, 0, 1))
        # line_1()
        print(arm_right.rm_movej([92.908,-18.66,-85.205,-10.35,-22.149,132.854],15,0,0,1))
        pass
    finally:
        arm_right.rm_delete_robot_arm()
