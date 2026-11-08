"""应用服务启动入口。"""

import argparse
import os
from contextlib import asynccontextmanager
from pathlib import Path
import multiprocessing

# 配置 pandoc 环境变量（必须在导入 pypandoc 之前设置）
if os.name == "nt":
    os.environ.setdefault(
        "PYPANDOC_PANDOC",
        str(Path(__file__).resolve().parent / "script/pandoc/windows/pandoc.exe")
    )
else:
    os.environ.setdefault(
        "PYPANDOC_PANDOC",
        str(Path(__file__).resolve().parent / "script/pandoc/linux/pandoc")
    )

import uvicorn
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app import service, shared
from app.state import Config, state
from app.store import init as init_vector

from app.api import auth as auth_api
from app.api import chat as chat_api
from app.api import file as file_api
from app.api import model as model_api
from app.api import report as report_api
from app.api import task as task_api
from app.api import user as user_api

from app.service.auth import auth as auth_service
from app.service.chat import chat as chat_service
from app.service.file import file as file_service
from app.service.report import report as report_service
from app.service.task import task as task_service
from app.service.user import user as user_service


def positive_int(value: str) -> int:
    value = int(value)
    if value <= 0:
        raise argparse.ArgumentTypeError("workers 必须大于 0")
    return value


def port_number(value: str) -> int:
    value = int(value)
    if not 1 <= value <= 65535:
        raise argparse.ArgumentTypeError("port 必须在 1 到 65535 之间")
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="启动 llmchat 服务",
    )
    parser.add_argument(
        "-c",
        "--config",
        default=os.getenv("CONFIG_PATH", "./config/config.oversea.yaml"),
        help="配置文件路径，默认读取 CONFIG_PATH 或 ./config/config.oversea.yaml",
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=positive_int,
        default=1,
        help="Uvicorn Worker 数量，默认 1",
    )
    parser.add_argument(
        "-d",
        "--debug",
        action="store_true",
        default=False,
        help="调试模式：开启代码热重载与 DEBUG 日志",
    )
    parser.add_argument(
        "-p", "--port",
        type=port_number,
        help="服务端口，默认使用配置文件中的 server.port",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    os.environ["CONFIG_PATH"] = str(
        Path(args.config).expanduser().resolve()
    )
    if args.port is not None:
        os.environ["LLMCHAT_SERVER_PORT"] = str(args.port)


# 加载配置
CONFIG_FILE = os.getenv("CONFIG_PATH", "./config/config.oversea.yaml")
CONFIG = Config.load_from_yaml(file_path=CONFIG_FILE)
CONFIG.root.path = str(Path(__file__).parent.absolute())


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理器

    启动: 初始化数据库状态、服务与路由
    关闭: 清理所有服务资源
    """
    print("[startup] init state from config ...", flush=True)
    state.init_from_config(config=CONFIG)
    shared.auth.configure(
        secret_key=state.config.server.token_key,
    )
    print("[startup] init vector collections ...", flush=True)
    collections = init_vector(state=state)
    for name, created in collections.items():
        action = "created" if created else "loaded"
        print(f"[startup] vector collection {name}: {action}", flush=True)
    print("[startup] init store tables ...", flush=True)
    service.init(
        state=state,
    )
    app.state.state = state
    print("[startup] init services ...", flush=True)
    services = [
        auth_service,
        user_service,
        chat_service,
        file_service,
        task_service,
        report_service,
    ]
    for s in services:
        s.init(state)
    print("[startup] init routes ...", flush=True)
    auth_api.init(app)
    user_api.init(app)
    chat_api.init(app)
    file_api.init(app)
    model_api.init(app)
    task_api.init(app)
    report_api.init(app)
    print("[startup] done", flush=True)
    yield


def create_app() -> FastAPI:
    """创建并配置 FastAPI 应用"""
    app = FastAPI(
        lifespan=lifespan,
        debug=os.getenv("APP_DEBUG") == "1",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(
        SessionMiddleware,
        secret_key=(
            os.getenv("SESSION_SECRET_KEY")
            or CONFIG.server.secret_key
            or "secret_key"
        ),
    )

    return app


def main(
        workers: int = 1,
        debug: bool = False,
):
    """主入口函数"""
    if debug:
        os.environ["APP_DEBUG"] = "1"
    uvicorn.run(
        app="run_app:app",
        host="0.0.0.0",
        port=CONFIG.server.port,
        workers=1 if debug else workers,
        reload=debug,
        log_level="debug" if debug else "info",
        timeout_worker_healthcheck=60,
    )


app = create_app()


if __name__ == "__main__":
    multiprocessing.set_start_method(
        method="spawn",
        force=True,
    )
    main(
        workers=args.workers,
        debug=args.debug,
    )
