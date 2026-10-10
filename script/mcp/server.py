from __future__ import annotations

import argparse
from contextlib import AsyncExitStack, asynccontextmanager
import os
from pathlib import Path
import uvicorn

from app.state import Config, State
from script.mcp.auth import reset_authorization, set_authorization
from script.mcp.tool import Tool


TIMEOUT_WORKER_HEALTHCHECK = 30


def run_uvicorn_workers(
    app: str,
    host: str,
    port: int,
    workers: int,
) -> None:
    """启动 Uvicorn 多进程服务。"""
    if os.name != "nt":
        uvicorn.run(
            app,
            factory=True,
            host=host,
            port=port,
            workers=workers,
            timeout_worker_healthcheck=TIMEOUT_WORKER_HEALTHCHECK,
        )
        return
    from uvicorn.supervisors import Multiprocess
    config = uvicorn.Config(
        app,
        factory=True,
        host=host,
        port=port,
        workers=workers,
        timeout_worker_healthcheck=TIMEOUT_WORKER_HEALTHCHECK,
    )
    server = uvicorn.Server(config=config)
    socket = config.bind_socket()
    # 避免多个 Windows Worker 同时对共享套接字执行 listen。
    socket.listen(config.backlog)
    try:
        Multiprocess(
            config,
            target=server.run,
            sockets=[socket],
        ).run()
    except KeyboardInterrupt:
        pass
    finally:
        socket.close()


def create_fastmcp(
    state: State,
    name: str = "MCP",
):
    """创建 FastMCP 实例。"""
    from fastmcp import FastMCP
    from fastmcp.tools import Tool as T  # noqa: N817
    mcp = FastMCP(name=name)
    for cls_ in Tool.get_tools().values():
        t = cls_(state=state)
        mcp.add_tool(
            T.from_function(
                fn=t.run,
                name=t.name,
                description=t.description,
            )
        )
    return mcp


class AuthorizationContextMiddleware:
    
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        headers = dict(scope.get("headers") or [])
        authorization = headers.get(b"authorization", b"").decode("latin-1")
        token = set_authorization(authorization)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_authorization(token)


class MCPServer:
    """MCP HTTP 服务包装器。"""

    def __init__(
        self,
        server: object,
        path: str = "/mcp",
    ):
        self.server = server
        self.path = path

    def asgi_app(
        self,
        transport: str = "http",
        **kwargs,
    ):
        if transport not in ("http", "streamable-http"):
            raise ValueError("MCPServer 仅支持 http/streamable-http transport")
        from starlette.applications import Starlette
        stateless_http = kwargs.get("stateless_http")
        if stateless_http is None:
            stateless_http = kwargs.get("stateless")
        mcp_app = self.server.http_app(
            path=self.path,
            transport=transport,
            json_response=kwargs.get("json_response"),
            stateless_http=stateless_http,
        )

        @asynccontextmanager
        async def lifespan(app):
            async with AsyncExitStack() as stack:
                await stack.enter_async_context(
                    mcp_app.router.lifespan_context(mcp_app)
                )
                yield
        app = Starlette(
            routes=mcp_app.routes,
            lifespan=lifespan,
        )
        return AuthorizationContextMiddleware(app)

    def run(
        self,
        transport: str = "http",
        host: str | None = None,
        port: int | None = None,
        uvicorn_config: dict | None = None,
        **kwargs,
    ) -> None:
        import uvicorn
        app = self.asgi_app(
            transport=transport,
            **kwargs,
        )
        config = {
            "host": host,
            "port": int(port) if port is not None else None,
        }
        config.update(uvicorn_config or {})
        uvicorn.run(
            app,
            **config,
        )


def create_mcp_server(
    yaml_path: str | Path,
):
    state = State.load_from_config_file(
        file_path=yaml_path
    )
    return create_mcp_server_from_state(
        state=state,
    )


def create_mcp_server_from_config(
    config: Config,
):
    state = State()
    state.init_from_config(
        config=config,
    )
    return create_mcp_server_from_state(
        state=state,
    )


def create_mcp_server_from_state(
    state: State,
):
    config = state.config
    mcp = MCPServer(
        server=create_fastmcp(
            state=state,
            name="MCP",
        ),
        path="/mcp",
    )
    host = config.mcp.host if config.mcp else "127.0.0.1"
    port = config.mcp.port if config.mcp else 21001
    return mcp, host, port


def create_app():
    """uvicorn 多进程模式使用的 ASGI app factory。"""
    config_path = Path(os.getenv("MCP_CONFIG_PATH", "./config/config.yaml"))
    if not config_path.exists():
        raise FileNotFoundError(f"配置文件不存在: {config_path}")
    stateless_http = os.getenv("MCP_STATELESS_HTTP", "").lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    mcp, _, _ = create_mcp_server(
        yaml_path=config_path,
    )
    return mcp.asgi_app(
        transport="http",
        stateless_http=stateless_http,
    )


def main():
    """MCP 服务入口函数

    独立运行 MCP 服务。
    """
    parser = argparse.ArgumentParser(
        description="MCP 服务",
    )
    parser.add_argument(
        "--config",
        type=str,
        default="./config/config.yaml",
        help="配置文件路径",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="uvicorn worker 进程数",
    )
    args = parser.parse_args()

    # 加载配置
    config_path = Path(args.config)
    if not config_path.exists():
        raise FileNotFoundError(f"配置文件不存在: {config_path}")
    os.environ["MCP_CONFIG_PATH"] = str(config_path)
    config = Config.load_from_yaml(
        file_path=config_path,
    )
    host = config.mcp.host if config.mcp else "127.0.0.1"
    port = config.mcp.port if config.mcp else 15101
    workers = args.workers
    if workers is None:
        workers = config.mcp.workers if config.mcp else 1
    workers = max(int(workers or 1), 1)
    print(f"MCP 服务启动: {host}:{port} workers={workers}")
    if workers > 1:
        os.environ["MCP_STATELESS_HTTP"] = "true"
        run_uvicorn_workers(
            app="script.mcp.server:create_app",
            host=host,
            port=port,
            workers=workers,
        )
    else:
        mcp, host, port = create_mcp_server(
            yaml_path=config_path
        )
        mcp.run(
            transport="http",
            host=host,
            port=port,
        )


if __name__ == "__main__":
    main()
