from __future__ import annotations

from typing import Annotated, ClassVar
from pydantic import Field
import httpx
import sqlalchemy as sa

from app import shared
from app.state import State


class Tool:

    __tools__: dict[str, type[Tool]] = {}

    name: str = ""
    group: str = "common"
    description: str = ""
    registered: bool = True

    def __init__(
        self,
        state: State,
    ):
        self.state = state

    def __init_subclass__(
        cls,
        **kwargs,
    ):
        super().__init_subclass__(**kwargs)
        if cls.registered and cls.name and cls.name not in Tool.__tools__:
            Tool.__tools__[cls.name] = cls

    def run(
        self,
        *args,
        **kwargs,
    ):
        raise NotImplementedError

    @classmethod
    def query(
        cls,
        groups: str | list[str] | tuple[str, ...] | set[str] | None = None,
    ) -> dict[str, type[Tool]]:
        if groups is None:
            return dict(cls.__tools__)
        group_set = {
            str(group).strip()
            for group in shared.util.list_(groups)
            if str(group).strip()
        }
        if not group_set:
            return {}
        return {
            name: tool
            for name, tool in cls.__tools__.items()
            if getattr(tool, "group", "common") in group_set
        }

    @classmethod
    def get_tools(
        cls,
        groups: str | list[str] | tuple[str, ...] | set[str] | None = None,
    ) -> dict[str, type[Tool]]:
        return cls.query(
            groups=groups,
        )

    @classmethod
    def get_tool(
        cls,
        name: str,
    ) -> type[Tool] | None:
        return cls.__tools__.get(name)

    @classmethod
    def create_tool(
        cls,
        name: str,
        state: State,
    ) -> Tool | None:
        tool_class = cls.get_tool(name)
        if tool_class:
            return tool_class(
                state=state
            )
        return None
