"""应用入口
"""

import argparse
import os
from contextlib import asynccontextmanager
from pathlib import Path
import multiprocessing

# 配置 pandoc 环境变量（必须在导入 pypandoc 之前设置）
if os.name == "nt":
    os.environ.setdefault(
        "PYPANDOC_PANDOC",
        str(Path("./script/pandoc/windows/pandoc.exe").absolute())
    )
else:
    os.environ.setdefault(
        "PYPANDOC_PANDOC",
        str(Path("./script/pandoc/linux/pandoc").absolute())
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
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    os.environ["CONFIG_PATH"] = str(
        Path(args.config).expanduser().resolve()
    )


# 加载配置
CONFIG_FILE = os.getenv("CONFIG_PATH", "./config/config.oversea.yaml")
CONFIG = Config.load_from_yaml(file_path=CONFIG_FILE)
CONFIG.root.path = str(Path(__file__).parent.absolute())

# 关闭 MCP 相关能力：不初始化 Skill 服务、不注册 Skill 路由。
# 由 run_without_mcp.py 设置 LLMCHAT_DISABLE_MCP=1。
DISABLE_MCP = os.getenv("LLMCHAT_DISABLE_MCP") == "1"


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
    if DISABLE_MCP:
        print("[startup] mcp disabled: skip skill service", flush=True)
    else:
        from app.service.skill import skill as skill_service
        services.append(skill_service)
    for s in services:
        s.init(state)
    print("[startup] init routes ...", flush=True)
    auth_api.init(app)
    user_api.init(app)
    chat_api.init(app)
    file_api.init(app)
    task_api.init(app)
    report_api.init(app)
    if not DISABLE_MCP:
        from app.api import skill as skill_api
        skill_api.init(app)
    else:
        print("[startup] mcp disabled: skip skill routes", flush=True)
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


def start_task_worker(
        config: str | Path,
        owner_pid: int = 0,
):
    from app.service.task import TaskWorker
    worker = TaskWorker(
        config=config,
    )
    worker.run(
        owner_pid=owner_pid,
    )


def process_is_running(pid: int) -> bool:
    """判断进程是否真实存活，排除 Linux zombie。"""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(
            process_query_limited_information,
            False,
            pid,
        )
        if not handle:
            return False
        try:
            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(
                    handle,
                    ctypes.byref(exit_code),
            ):
                return False
            return exit_code.value == still_active
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists():
        try:
            tail = stat.read_text(
                encoding="utf-8",
                errors="ignore",
            ).rsplit(")", 1)[-1]
            parts = tail.strip().split()
            return not parts or parts[0] not in {"Z", "X", "x"}
        except OSError:
            return False
    else:
        return True


def start_task_worker_process(
        config: str | Path,
) -> multiprocessing.Process:
    """启动由当前主进程直接管理的任务工作进程。"""
    owner_pid = os.getpid()
    process = multiprocessing.Process(
        target=start_task_worker,
        args=(config, owner_pid),
        name="task-worker",
    )
    process.start()
    return process


def stop_process(
        process: multiprocessing.Process | None,
):
    """关闭当前主进程启动的子进程。"""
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


def stop_task_worker_process(
        process: multiprocessing.Process | None,
):
    """关闭当前主进程启动的任务工作进程。"""
    stop_process(
        process=process,
    )


def main(
        workers: int = 1,
        debug: bool = False,
):
    """主入口函数"""
    if debug:
        os.environ["APP_DEBUG"] = "1"
    task_worker = start_task_worker_process(config=CONFIG_FILE)
    try:
        uvicorn.run(
            app="run:app",
            host="0.0.0.0",
            port=CONFIG.server.port,
            workers=1 if debug else workers,
            reload=debug,
            log_level="debug" if debug else "info",
            timeout_worker_healthcheck=60,
        )
    finally:
        stop_task_worker_process(task_worker)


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
