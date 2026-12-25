from __future__ import annotations

import argparse
import json
import logging
import multiprocessing
import signal
import time
from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager
from multiprocessing.context import SpawnProcess
from multiprocessing.synchronize import Event
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa

from app.task import ROOT

if TYPE_CHECKING:
    from app.state import State


LIMIT_TABLE = "task_concurrency"
_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
TaskTarget = Callable[[argparse.Namespace, Event, Event], None]
logger = logging.getLogger(__name__)


class _CapacityReached(Exception):

    """同类任务的活动数量已达到全局并发上限。"""


def concurrency_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.VARCHAR(128), primary_key=True),
        sa.Column("concurrency", sa.Integer, nullable=False),
        sa.Column("active", sa.Integer, nullable=False, default=0),
        sa.Column("created_by", sa.BIGINT, nullable=False, default=0),
        sa.Column("created_at", sa.BIGINT, nullable=False, default=0),
    ]


def initialize_tables(
        state: State,
) -> None:
    from app import service
    service.init(state=state)
    state.dao.table.create(
        name=LIMIT_TABLE,
        columns=concurrency_columns(),
        checkfirst=True,
    )


def create_state(
        config_path: str | Path,
) -> State:
    from app.state import Config, State
    from app.store import init as init_vector
    config = Config.load_from_yaml(Path(config_path).expanduser().resolve())
    config.root.path = str(ROOT)
    state = State()
    state.init_from_config(config)
    initialize_tables(state)
    init_vector(state=state)
    return state


class TaskProcess(SpawnProcess):

    """在子进程中消费任务队列，控制并发并记录任务执行结果。"""

    def __init__(
            self,
            args: argparse.Namespace,
            stop_event: Event,
            name: str | None = None,
            target: TaskTarget | None = None,
    ) -> None:
        super().__init__(name=name)
        self.args = args
        self.stop_event = stop_event
        self.ready_event = multiprocessing.get_context("spawn").Event()
        self.target = target

    def _stop(
            self,
            signum: int,
            frame: FrameType | None,
    ) -> None:
        self.stop_event.set()

    def _initialize(
            self,
            state: State,
    ) -> None:
        from app.service.task.base import TaskStore
        from app.shared.task import normalize_task_type, task_queue
        from .worker import SyncFileTask
        if (
            self.args.concurrency <= 0 or
            self.args.poll_timeout <= 0 or
            self.args.retry_delay <= 0
        ):
            raise ValueError("并发上限、轮询超时和重试间隔必须大于 0")
        self.task_type = normalize_task_type(self.args.task_type)
        base_queue = str(self.args.queue or state.config.redis.name).strip()
        if not base_queue:
            raise ValueError("任务队列名称不能为空")
        self.state = state
        self.queue = task_queue(base_queue, self.task_type)
        self.store = TaskStore(state=state)
        self.handler = SyncFileTask

    def _add_log(
            self,
            task_id: int,
            user_id: int,
            status: str,
            remark: str,
    ) -> None:
        from app import shared
        self.store.add_task_log_to_dao(
            data={
                "id": shared.sid.new(),
                "task_id": task_id,
                "status": status,
                "remark": remark,
                "created_by": user_id,
                "created_at": shared.util.date.now(),
            },
        )

    @contextmanager
    def _locked_limit(
            self,
            table: sa.Table,
    ) -> Generator[tuple[sa.Connection, sa.RowMapping], None, None]:
        from app import shared
        dao = self.state.dao
        insert_stmt = dao.insert(
            table,
            update=False,
        ).values(
            id=self.task_type,
            concurrency=self.args.concurrency,
            active=0,
            created_by=0,
            created_at=shared.util.date.now(),
        )
        select_stmt = dao.select(
            table,
        ).where(
            table.c.id == self.task_type,
        ).with_for_update()
        with dao.begin() as tx:
            tx.execute(insert_stmt)
            row = tx.execute(select_stmt).mappings().one()
            yield tx, row

    def configure_limit(self) -> None:
        dao = self.state.dao
        table = dao.table.get(LIMIT_TABLE)
        stmt = dao.update(
            table,
        ).where(
            table.c.id == self.task_type,
        ).values(
            concurrency=self.args.concurrency,
        )
        with self._locked_limit(table) as (tx, row):
            if row["concurrency"] == self.args.concurrency:
                return
            if row["active"]:
                raise ValueError(
                    f"{self.task_type} 全局上限已为 {row['concurrency']}，尚有任务执行；"
                    "同类进程必须使用相同的 --concurrency"
                )
            tx.execute(stmt)

    def _claim(
            self,
            task_id: int,
    ) -> bool:
        from app.store import TaskTable
        dao = self.state.dao
        table = dao.table.get(TaskTable.TABLE_NAME)
        limit_table = dao.table.get(LIMIT_TABLE)
        claim_stmt = dao.update(
            table,
        ).where(
            table.c.id == task_id,
            table.c.type == self.task_type,
            table.c.status == "waitting",
        ).values(
            status="running",
            remark="任务执行中",
        )
        increment_stmt = dao.update(
            limit_table,
        ).where(
            limit_table.c.id == self.task_type,
        ).values(
            active=limit_table.c.active + 1,
        )
        with self._locked_limit(limit_table) as (tx, row):
            if row["active"] >= row["concurrency"]:
                raise _CapacityReached(self.task_type)
            result = tx.execute(claim_stmt)
            if result.rowcount != 1:
                return False
            tx.execute(increment_stmt)
            return True

    def _release(self) -> None:
        dao = self.state.dao
        table = dao.table.get(LIMIT_TABLE)
        stmt = dao.update(
            table,
        ).where(
            table.c.id == self.task_type,
            table.c.active > 0,
        ).values(
            active=table.c.active - 1,
        )
        with dao.begin() as tx:
            tx.execute(stmt)

    def process(
            self,
            data: dict[str, Any],
    ) -> dict | None:
        if not isinstance(data, dict):
            raise TypeError("队列任务必须是 JSON 对象")
        task_id = int(data.get("id") or data.get("task_id") or 0)
        if task_id <= 0:
            raise ValueError("队列任务缺少有效的 task_id")
        rows = self.store.query_task_from_dao(
            task_id=task_id,
        )
        if not rows:
            raise ValueError(f"任务不存在: {task_id}")
        task = rows[0]
        if task.get("task_type") != self.task_type:
            raise ValueError(f"此进程只执行 {self.task_type}")
        if task.get("task_status") != "waitting":
            logger.info("跳过非排队状态的任务 %s", task_id)
            return None
        if not self._claim(task_id):
            return None
        user_id = int(task.get("user_id") or 0)
        started = time.monotonic()
        try:
            self._add_log(
                task_id=task_id,
                user_id=user_id,
                status="running",
                remark="任务开始执行",
            )
            result = self.handler(state=self.state).run(task_id=task_id)
            self.store.update_task_to_dao(
                data={
                    "id": task_id,
                    "status": "finished",
                    "remark": json.dumps(result, ensure_ascii=False, default=str),
                },
            )
            self._add_log(
                task_id=task_id,
                user_id=user_id,
                status="finished",
                remark=f"任务执行完成，耗时 {time.monotonic() - started:.2f} 秒",
            )
            return result
        except Exception as ex:
            self.store.update_task_to_dao(
                data={
                    "id": task_id,
                    "status": "error",
                    "remark": str(ex),
                },
            )
            self._add_log(
                task_id=task_id,
                user_id=user_id,
                status="error",
                remark=f"任务执行失败：{ex}",
            )
            raise
        finally:
            self._release()

    def run_once(self) -> bool:
        item = self.state.redis.pop(
            names=self.queue,
            timeout=self.args.poll_timeout,
        )
        if not item:
            return False
        data = None
        try:
            data = json.loads(item[1])
            self.process(data)
        except _CapacityReached:
            self.state.redis.push(
                data=data,
                name=self.queue,
            )
            self.stop_event.wait(self.args.retry_delay)
        except Exception:
            logger.exception("任务处理失败")
        return True

    def run(self) -> None:
        if self.target is not None:
            self.target(
                self.args,
                self.stop_event,
                self.ready_event,
            )
            return
        logging.basicConfig(
            level=self.args.log_level,
            format=_LOG_FORMAT,
        )
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, self._stop)
        state = create_state(self.args.config)
        with ExitStack() as resources:
            resources.callback(state.dao.client.dispose)
            resources.callback(state.vector.client.close)
            resources.callback(state.redis.client.close)
            self._initialize(state)
            self.configure_limit()
            self.ready_event.set()
            logger.info(
                "监听 %s，全局并发上限 %s",
                self.queue,
                self.args.concurrency,
            )
            while not self.stop_event.is_set():
                try:
                    self.run_once()
                except Exception:
                    logger.exception("读取任务队列失败，等待重试")
                    self.stop_event.wait(self.args.retry_delay)


def parse_args(
        argv: list[str] | None = None,
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="启动文件同步任务进程")
    parser.add_argument(
        "-c",
        "--config",
        required=True,
        help="主服务使用的 YAML 配置文件",
    )
    parser.add_argument(
        "--type",
        dest="task_type",
        choices=["all", "file.sync"],
        default="file.sync",
        help="仅支持文件同步，all 等同于 file.sync",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=1,
        help="同类任务跨进程的全局并发上限，默认 1",
    )
    parser.add_argument(
        "--sync-concurrency",
        type=int,
        help="文件同步并发上限，覆盖 --concurrency",
    )
    parser.add_argument(
        "--startup-timeout",
        type=float,
        default=120,
        help="子进程初始化超时秒数，默认 120",
    )
    parser.add_argument(
        "--queue",
        default="",
        help="Redis 队列前缀，默认 redis.name，自动追加任务类型",
    )
    parser.add_argument(
        "--poll-timeout",
        type=int,
        default=5,
        help="阻塞取任务超时秒数，默认 5",
    )
    parser.add_argument(
        "--retry-delay",
        type=float,
        default=3,
        help="队列连接失败后的重试间隔秒数",
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default="INFO",
    )
    args = parser.parse_args(argv)
    values = (
        args.concurrency,
        args.sync_concurrency,
        args.poll_timeout,
        args.retry_delay,
        args.startup_timeout,
    )
    if any(
        value <= 0
        for value in values
        if value is not None
    ):
        parser.error("并发上限、轮询超时、重试间隔和初始化超时必须大于 0")
    return args


def worker_arguments(
        args: argparse.Namespace,
) -> list[argparse.Namespace]:
    limit = args.sync_concurrency or args.concurrency
    options = {
        **vars(args),
        "task_type": "file.sync",
        "concurrency": limit,
    }
    return [
        argparse.Namespace(**options)
        for _ in range(limit)
    ]


def supervise(
        args: argparse.Namespace,
        target: TaskTarget | None = None,
) -> int:
    stop_event = multiprocessing.get_context("spawn").Event()
    children: list[TaskProcess] = []
    previous = {}
    signal_count = 0
    def _stop(
            signum: int,
            frame: FrameType | None,
    ) -> None:
        nonlocal signal_count
        signal_count += 1
        if signal_count > 1:
            logger.warning("再次收到退出信号，强制终止任务子进程")
            for process in children:
                if process.is_alive():
                    process.terminate()
        else:
            logger.info("收到退出信号，当前任务完成后停止全部任务进程")
            stop_event.set()
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, _stop)
        for index, worker_args in enumerate(worker_arguments(args), 1):
            if stop_event.is_set():
                break
            process = TaskProcess(
                args=worker_args,
                stop_event=stop_event,
                name=f"task-{worker_args.task_type}-{index}",
                target=target,
            )
            process.start()
            children.append(process)
            deadline = time.monotonic() + args.startup_timeout
            while not process.ready_event.wait(0.1):
                if not process.is_alive():
                    raise RuntimeError(f"{process.name} 初始化失败，退出码 {process.exitcode}")
                for other in children[:-1]:
                    if (
                        other.exitcode is not None and
                        not stop_event.is_set()
                    ):
                        raise RuntimeError(f"{other.name} 意外退出，退出码 {other.exitcode}")
                if stop_event.is_set():
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"{process.name} 初始化超时")
            logger.info(
                "已启动 %s，PID %s",
                process.name,
                process.pid,
            )
        while not stop_event.is_set():
            for process in children:
                process.join(timeout=0.1)
                if (
                    process.exitcode is not None and
                    not stop_event.is_set()
                ):
                    raise RuntimeError(f"{process.name} 意外退出，退出码 {process.exitcode}")
        return 0
    except Exception:
        logger.exception("任务进程启动或运行失败，停止其他子进程")
        return 1
    finally:
        stop_event.set()
        for process in children:
            if (
                not process.ready_event.is_set() and
                process.is_alive()
            ):
                process.terminate()
            process.join()
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        for process in children:
            process.close()


def main(
        argv: list[str] | None = None,
) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level,
        format=_LOG_FORMAT,
    )
    return supervise(args)


if __name__ == "__main__":
    raise SystemExit(main())
