"""状态管理模块
"""


from .config import Config
from .state import State

# 全局状态实例
state: State = State()

__all__ = (
    "Config",
    "State",
    "state",
)
