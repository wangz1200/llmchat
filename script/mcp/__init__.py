"""MCP 服务模块
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .server import create_mcp_server

__all__ = ["create_mcp_server"]


def __getattr__(name: str):
    if name == "create_mcp_server":
        from .server import create_mcp_server as _fn
        return _fn
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
