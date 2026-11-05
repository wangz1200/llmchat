from __future__ import annotations

import argparse
import logging
import multiprocessing
import os
import signal
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.task.core.worker import TaskWorker


from app.task import ROOT


def parse_args(
        argv: list[str] | None = None,
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="启动独立 Redis 任务进程")
    parser.add_argument("-c", "--config", required=True, help="主服务使用的 YAML 配置文件")
    parser.add_argument("--type", dest="task_type", choices=["all", "file.sync", "report.generate"], default="all", help="默认同时启动文件同步和报告生成")
    parser.add_argument("--concurrency", type=int, default=1, help="同类任务跨进程的全局并发上限，默认 1")
    parser.add_argument("--sync-concurrency", type=int, help="文件同步并发上限，覆盖 --concurrency")
    parser.add_argument("--report-concurrency", type=int, help="报告生成并发上限，覆盖 --concurrency")
    parser.add_argument("--startup-timeout", type=float, default=120, help="子进程初始化超时秒数，默认 120")
    parser.add_argument("--queue", default="", help="Redis 队列前缀，默认 redis.name，自动追加任务类型")
    parser.add_argument("--poll-timeout", type=int, default=5, help="阻塞取任务超时秒数，默认 5")
    parser.add_argument("--retry-delay", type=float, default=3, help="队列连接失败后的重试间隔秒数")
    parser.add_argument("--log-level", choices=["DEBUG", "INFO", "WARNING", "ERROR"], default="INFO")
    args = parser.parse_args(argv)
    values = (args.concurrency, args.sync_concurrency, args.report_concurrency, args.poll_timeout, args.retry_delay, args.startup_timeout)
    if any(value is not None and value <= 0 for value in values):
        parser.error("并发上限、轮询超时、重试间隔和初始化超时必须大于 0")
    return args


def create_worker(args: argparse.Namespace) -> TaskWorker:
    pandoc = ROOT / "script" / "pandoc"
    pandoc = pandoc / ("windows/pandoc.exe" if os.name == "nt" else "linux/pandoc")
    os.environ.setdefault("PYPANDOC_PANDOC", str(pandoc))

    from app.task.core.runtime import create_state
    from app.task.core.worker import TaskWorker

    state = create_state(args.config)
    return TaskWorker(
        state=state,
        task_type=args.task_type,
        concurrency=args.concurrency,
        queue=args.queue,
        poll_timeout=args.poll_timeout,
        retry_delay=args.retry_delay,
    )


def run_worker(args: argparse.Namespace, stop_event, ready_event) -> None:
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    worker = None

    def stop(signum, frame):
        stop_event.set()

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, stop)
    try:
        worker = create_worker(args)
        worker.stop_event = stop_event
        worker.configure_limit()
        ready_event.set()
        worker.run()
    finally:
        if worker is not None:
            worker.close()


def worker_arguments(args: argparse.Namespace) -> list[argparse.Namespace]:
    types = ("file.sync", "report.generate") if args.task_type == "all" else (args.task_type,)
    workers = []
    for task_type in types:
        override = args.sync_concurrency if task_type == "file.sync" else args.report_concurrency
        limit = override if override is not None else args.concurrency
        for _ in range(limit):
            workers.append(argparse.Namespace(**{
                **vars(args), "task_type": task_type, "concurrency": limit,
            }))
    return workers


def supervise(args: argparse.Namespace, target=run_worker) -> int:
    context = multiprocessing.get_context("spawn")
    stop_event = context.Event()
    children = []
    logger = logging.getLogger(__name__)
    previous = {}
    signal_count = 0

    def stop(signum, frame):
        nonlocal signal_count
        signal_count += 1
        if signal_count > 1:
            logger.warning("再次收到退出信号，强制终止任务子进程")
            for process, ready in children:
                if process.is_alive():
                    process.terminate()
        else:
            logger.info("收到退出信号，当前任务完成后停止全部任务进程")
            stop_event.set()

    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, stop)
        for index, worker_args in enumerate(worker_arguments(args), 1):
            if stop_event.is_set():
                break
            ready = context.Event()
            process = context.Process(
                target=target,
                args=(worker_args, stop_event, ready),
                name=f"task-{worker_args.task_type}-{index}",
            )
            process.start()
            children.append((process, ready))
            deadline = time.monotonic() + args.startup_timeout
            while not ready.wait(0.1):
                if not process.is_alive():
                    raise RuntimeError(f"{process.name} 初始化失败，退出码 {process.exitcode}")
                for other, other_ready in children[:-1]:
                    if other.exitcode is not None and not stop_event.is_set():
                        raise RuntimeError(f"{other.name} 意外退出，退出码 {other.exitcode}")
                if stop_event.is_set():
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"{process.name} 初始化超时")
            logger.info("已启动 %s，PID %s", process.name, process.pid)
        while not stop_event.is_set():
            for process, ready in children:
                process.join(timeout=0.1)
                if process.exitcode is not None and not stop_event.is_set():
                    raise RuntimeError(f"{process.name} 意外退出，退出码 {process.exitcode}")
        return 0
    except Exception:
        logger.exception("任务进程启动或运行失败，停止其他子进程")
        return 1
    finally:
        stop_event.set()
        for process, ready in children:
            if not ready.is_set() and process.is_alive():
                process.terminate()
            process.join()
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        for process, ready in children:
            process.close()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return supervise(args)
