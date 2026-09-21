"""界面使用的数据模型；这里不依赖任何 QWidget。"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TubeState:
    number: int
    level: int
    reagent: str
    status: str

