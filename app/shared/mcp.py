from __future__ import annotations

__all__ = (
    "MCP",
    "create",
)


class MCP:

    def __init__(
            self,
            port: int | str | None = None,
            **kwargs,
    ):
        self.port = port
        from fastmcp import FastMCP
        self.client = FastMCP(
            name="FastMCP",
            port=port,
        )


def create(
        port: int | None = None,
        **kwargs,
):
    m = MCP(
        port=port,
        **kwargs,
    )
    return m

