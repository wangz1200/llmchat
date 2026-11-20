from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from app import shared
from app.shared.task import TASK_TYPES, task_queue
from app.state import State
from app.store import TaskTable
from app.service.task.base import TaskStore
from ..handler import ReportTask, SyncFileTask
from .runtime import LIMIT_TABLE


logger = logging.getLogger(__name__)


class CapacityReached(Exception):
    pass


class TaskWorker:

    def __init__(
            self,
            state: State,
            task_type: str = "file.sync",
            concurrency: int = 1,
            queue: str = "",
            poll_timeout: int = 5,
            retry_delay: float = 3,
    ) -> None:
        self.state = state
        if task_type not in TASK_TYPES:
            raise ValueError(f"不支持的任务类型: {task_type}")
        if concurrency <= 0 or poll_timeout <= 0 or retry_delay <= 0:
            raise ValueError("并发上限、轮询超时和重试间隔必须大于 0")
        self.task_type = task_type
        self.concurrency = concurrency
        self.base_queue = str(queue or state.config.redis.name).strip()
        if not self.base_queue:
            raise ValueError("任务队列名称不能为空")
        self.queue = task_queue(self.base_queue, task_type)
        self.poll_timeout = poll_timeout
        self.retry_delay = retry_delay
        self.store = TaskStore(state=state)
        self.handler = SyncFileTask if task_type == "file.sync" else ReportTask
        self.stop_event = threading.Event()

    def _add_log(self, task_id: int, user_id: int, status: str, remark: str) -> None:
        self.store.add_task_log_to_dao(data={
            "id": shared.sid.new(), "task_id": task_id,
            "status": status, "remark": remark,
            "created_by": user_id, "created_at": shared.util.date.now(),
        })

    def _limit(self, tx):
        table = self.state.dao.table.get(LIMIT_TABLE)
        tx.execute(self.state.dao.insert(table, update=False).values(
            id=self.task_type, concurrency=self.concurrency, active=0,
            created_by=0, created_at=shared.util.date.now(),
        ))
        return tx.execute(self.state.dao.select(table).where(
            table.c.id == self.task_type,
        ).with_for_update()).one()._mapping

    def configure_limit(self) -> None:
        with self.state.dao.begin() as tx:
            row = self._limit(tx)
            if row["concurrency"] != self.concurrency:
                if row["active"]:
                    raise ValueError(
                        f"{self.task_type} 全局上限已为 {row['concurrency']}，尚有任务执行；"
                        "同类进程必须使用相同的 --concurrency"
                    )
                table = self.state.dao.table.get(LIMIT_TABLE)
                tx.execute(self.state.dao.update(table).where(
                    table.c.id == self.task_type,
                ).values(concurrency=self.concurrency))

    def _claim(self, task_id: int) -> bool:
        table = self.state.dao.table.get(TaskTable.TABLE_NAME)
        limit_table = self.state.dao.table.get(LIMIT_TABLE)
        with self.state.dao.begin() as tx:
            row = self._limit(tx)
            if row["active"] >= row["concurrency"]:
                raise CapacityReached(self.task_type)
            result = tx.execute(self.state.dao.update(table).where(
                table.c.id == task_id, table.c.type == self.task_type,
                table.c.status == "waitting",
            ).values(status="running", remark="任务执行中"))
            if result.rowcount != 1:
                return False
            tx.execute(self.state.dao.update(limit_table).where(
                limit_table.c.id == self.task_type,
            ).values(active=limit_table.c.active + 1))
            return True

    def _release(self) -> None:
        table = self.state.dao.table.get(LIMIT_TABLE)
        with self.state.dao.begin() as tx:
            tx.execute(self.state.dao.update(table).where(
                table.c.id == self.task_type, table.c.active > 0,
            ).values(active=table.c.active - 1))

    def process(self, data: dict[str, Any]) -> dict | None:
        if not isinstance(data, dict):
            raise ValueError("队列任务必须是 JSON 对象")
        task_id = int(data.get("id") or data.get("task_id") or 0)
        if task_id <= 0:
            raise ValueError("队列任务缺少有效的 task_id")
        rows = self.store.query_task_from_dao(task_id=task_id)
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
            self._add_log(task_id, user_id, "running", "任务开始执行")
            result = self.handler(state=self.state).run(task_id=task_id)
            self.store.update_task_to_dao(data={
                "id": task_id, "status": "finished",
                "remark": json.dumps(result, ensure_ascii=False, default=str),
            })
            self._add_log(task_id, user_id, "finished", f"任务执行完成，耗时 {time.monotonic() - started:.2f} 秒")
            return result
        except Exception as ex:
            self.store.update_task_to_dao(data={"id": task_id, "status": "error", "remark": str(ex)})
            self._add_log(task_id, user_id, "error", f"任务执行失败：{ex}")
            raise
        finally:
            self._release()

    def run_once(self) -> bool:
        item = self.state.redis.pop(names=self.queue, timeout=self.poll_timeout)
        if not item:
            return False
        data = None
        try:
            data = json.loads(item[1])
            self.process(data)
        except CapacityReached:
            self.state.redis.push(data=data, name=self.queue)
            self.stop_event.wait(self.retry_delay)
        except Exception:
            logger.exception("任务处理失败")
        return True

    def run(self) -> None:
        self.configure_limit()
        logger.info("监听 %s，全局并发上限 %s", self.queue, self.concurrency)
        while not self.stop_event.is_set():
            try:
                self.run_once()
            except Exception:
                logger.exception("读取任务队列失败，等待重试")
                self.stop_event.wait(self.retry_delay)

    def stop(self) -> None:
        self.stop_event.set()

    def close(self) -> None:
        self.state.redis.client.close()
        self.state.vector.client.close()
        self.state.dao.client.dispose()
