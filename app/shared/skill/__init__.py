from .base import Skill
from .manager import SkillManager
from .util import build_message


__all__ = (
    "Skill",
    "SkillAgent",
    "SkillManager",
    "build_message",
)


def __getattr__(name: str):
    if name == "SkillAgent":
        from .agent import SkillAgent
        return SkillAgent
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
