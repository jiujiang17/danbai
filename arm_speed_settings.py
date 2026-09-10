"""Read and save arm speed settings without loading robot hardware."""

import os
from pathlib import Path
import tempfile


ENV_PATH = Path(__file__).resolve().with_name(".env")
ARM_SPEED_DEFAULTS = {
    "LEFT_ARM_L_SPEED": 20,
    "LEFT_ARM_J_SPEED": 20,
    "RIGHT_ARM_L_SPEED": 30,
    "RIGHT_ARM_J_SPEED": 20,
}


def read_arm_speeds():
    values = dict(ARM_SPEED_DEFAULTS)
    if not ENV_PATH.exists():
        return values
    for line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
        key, separator, value = line.partition("=")
        key = key.strip()
        if separator and key in values:
            try:
                speed = int(value.strip())
            except ValueError as error:
                raise ValueError(f"{key} 必须是 1～100 的整数") from error
            if not 1 <= speed <= 100:
                raise ValueError(f"{key} 必须是 1～100 的整数")
            values[key] = speed
    return values


def save_arm_speeds(values):
    if set(values) != set(ARM_SPEED_DEFAULTS):
        raise ValueError("必须同时设置四个机械臂速度")
    for key, value in values.items():
        if type(value) is not int or not 1 <= value <= 100:
            raise ValueError(f"{key} 必须是 1～100 的整数")
    data = ENV_PATH.read_bytes() if ENV_PATH.exists() else b""
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    remaining = dict(values)
    lines = []
    for line in data.splitlines(keepends=True):
        key = line.split(b"=", 1)[0].strip().decode("utf-8-sig")
        if b"=" in line and key in values:
            if key in remaining:
                lines.append(f"{key}={remaining.pop(key)}".encode() + newline)
        else:
            lines.append(line)
    result = b"".join(lines)
    if remaining and result and not result.endswith((b"\r", b"\n")):
        result += newline
    result += b"".join(f"{key}={value}".encode() + newline for key, value in remaining.items())
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=ENV_PATH.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(result)
        os.replace(temporary, ENV_PATH)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
