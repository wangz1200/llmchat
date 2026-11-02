"""不启用 MCP 的独立启动入口。

与 ``run.py`` 的区别：不初始化 Skill 服务，不注册 ``/skill`` 路由，
其余主服务能力保持一致。

用法：
python run_without_mcp.py --config config/config.oversea.dev.yaml --workers 1 --port 21000
"""

import argparse
import multiprocessing
import os
from contextlib import asynccontextmanager
from pathlib import Path


if os.name == "nt":
    os.environ.setdefault(
        "PYPANDOC_PANDOC",
        str(Path("./script/pandoc/windows/pandoc.exe").absolute()),
    )
else:
    os.environ.setdefault(
        "PYPANDOC_PANDOC",
        str(Path("./script/pandoc/linux/pandoc").absolute()),
    )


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
        description="启动 llmchat 服务（不启用 MCP）",
    )
    parser.add_argument(
        "-c", "--config",
        required=True,
        help="配置文件路径，必须明确指定",
    )
    parser.add_argument(
        "-w", "--workers",
        type=positive_int,
        default=1,
        help="Uvicorn Worker 数量，默认 1",
    )
    parser.add_argument(
        "-p", "--port",
        type=port_number,
        default=None,
        help="服务端口，默认使用配置文件中的 server.port",
    )
    parser.add_argument(
        "-d", "--debug",
        action="store_true",
        default=False,
        help="调试模式：开启代码热重载与 DEBUG 日志",
    )
    return parser.parse_args()


if __name__ == "__main__":
    _args = parse_args()
    CONFIG_FILE = str(Path(_args.config).expanduser().resolve())
    os.environ["CONFIG_PATH"] = CONFIG_FILE
    if _args.port is not None:
        os.environ["LLMCHAT_SERVER_PORT"] = str(_args.port)
else:
    CONFIG_FILE = os.getenv("CONFIG_PATH")

os.environ["LLMCHAT_DISABLE_MCP"] = "1"

import uvicorn
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app import service, shared
from app.api import auth as auth_api
from app.api import chat as chat_api
from app.api import file as file_api
from app.api import report as report_api
from app.api import task as task_api
from app.api import user as user_api
from app.service.auth import auth as auth_service
from app.service.chat import chat as chat_service
from app.service.file import file as file_service
from app.service.report import report as report_service
from app.service.task import task as task_service
from app.service.user import user as user_service
from app.state import Config, state
from app.store import init as init_vector


if not CONFIG_FILE:
    raise RuntimeError("必须通过 --config 指定配置文件")
CONFIG = Config.load_from_yaml(file_path=CONFIG_FILE)
CONFIG.root.path = str(Path(__file__).parent.absolute())


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("[startup] init state from config ...", flush=True)
    state.init_from_config(config=CONFIG)
    shared.auth.configure(secret_key=state.config.server.token_key)
    print("[startup] init vector collections ...", flush=True)
    collections = init_vector(state=state)
    for name, created in collections.items():
        action = "created" if created else "loaded"
        print(f"[startup] vector collection {name}: {action}", flush=True)
    print("[startup] init store tables ...", flush=True)
    service.init(state=state)
    app.state.state = state
    print("[startup] init services ...", flush=True)
    for item in (
        auth_service,
        user_service,
        chat_service,
        file_service,
        task_service,
        report_service,
    ):
        item.init(state)
    print("[startup] init routes ...", flush=True)
    auth_api.init(app)
    user_api.init(app)
    chat_api.init(app)
    file_api.init(app)
    task_api.init(app)
    report_api.init(app)
    print("[startup] mcp disabled: skip skill service and routes", flush=True)
    print("[startup] done", flush=True)
    yield


def create_app() -> FastAPI:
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


app = create_app()


def start_task_worker(config: str | Path, owner_pid: int = 0):
    from app.service.task import TaskWorker
    TaskWorker(config=config).run(owner_pid=owner_pid)


def start_task_worker_process(config: str | Path) -> multiprocessing.Process:
    process = multiprocessing.Process(
        target=start_task_worker,
        args=(config, os.getpid()),
        name="task-worker",
    )
    process.start()
    return process


def stop_process(process: multiprocessing.Process | None):
    if process is None:
        return
    if process.is_alive():
        if os.name == "nt":
            import subprocess
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            process.terminate()
        process.join(timeout=5)
    if process.is_alive():
        process.kill()
        process.join(timeout=5)


def main(workers: int = 1, debug: bool = False):
    if debug:
        os.environ["APP_DEBUG"] = "1"
    task_worker = start_task_worker_process(config=CONFIG_FILE)
    try:
        uvicorn.run(
            app="run_without_mcp:app",
            host="0.0.0.0",
            port=CONFIG.server.port,
            workers=1 if debug else workers,
            reload=debug,
            log_level="debug" if debug else "info",
            timeout_worker_healthcheck=60,
        )
    finally:
        stop_process(task_worker)


if __name__ == "__main__":
    multiprocessing.set_start_method("spawn", force=True)
    main(workers=_args.workers, debug=_args.debug)
