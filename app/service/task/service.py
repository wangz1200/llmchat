from __future__ import annotations

from app.state import State
from .base import *
from .helper import *


class TaskService:

    def __init__(
            self,
            state: State | None = None,
    ):
        self.state: State | None = None
        self.store: TaskStore | None = None
        self.add_task: AddTask | None = None
        self.reset_task: ResetTask | None = None
        if state is not None:
            self.init(
                state=state,
            )

    def init(
            self,
            state: State,
    ) -> None:
        self.state = state
        self.store = TaskStore(
            state=self.state,
        )
        self.add_task = AddTask(
            state=self.state,
        )
        self.reset_task = ResetTask(
            state=self.state,
        )

    def run(
            self,
            task_id: str | int,
            authorization: str = "",
    ) -> dict | None:
        tasks = self.store.query_task_from_dao(
            task_id=task_id,
        )
        if not tasks:
            raise ValueError(f"任务不存在: {task_id}")
        task_type = str(tasks[0].get("task_type") or "").strip().lower()
        task = Task.create(
            name=task_type,
            state=self.state,
        )
        if task is None:
            raise ValueError(f"不支持的任务类型: {tasks[0].get('task_type')}")
        return task.run(
            task_id=task_id,
            authorization=authorization,
        )
